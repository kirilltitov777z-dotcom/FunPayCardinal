"""
Жизненный цикл бота: запуск, остановка, перезапуск и журнал.

Бот живёт отдельным процессом (``python main.py``), а не потоком внутри
приложения. Причины чисто практические:

* остановка в Python-потоке невозможна — потоки не убиваются, а ``Cardinal.run()``
  крутится в бесконечном цикле без условия выхода;
* подпроцесс даёт честные ``start`` / ``stop`` / ``restart`` и изолирует падения:
  упал бот — приложение живо;
* журнал просто перехватывается из stdout/stderr, ничего не надо патчить.
"""

from __future__ import annotations

import glob
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
from collections import deque

__all__ = ["BotProcess"]

# Сколько последних строк журнала храним в памяти.
LOG_LIMIT = 1000

# Версия Кардинала (дублирует VERSION из main.py: main.py на Android
# импортировать нельзя — он при загрузке делает chdir и интерактивный сетап).
FPC_VERSION = "0.1.18"

_ANSI = re.compile(r"\x1b\[[0-9;]*m")
# Плейсхолдеры цвета вида $YELLOW / $RESET: в консоли их подменяет colorama,
# в памяти приложения они только мешают.
_COLOR_TOKEN = re.compile(r"\$(RESET|[A-Z][A-Z0-9_]*)")

# Настройки, которые применяются только при старте бота: аккаунт, прокси и
# Telegram создаются в init(), их нельзя пересобрать на лету.
_RESTART_KEYS: dict[str, tuple[str, ...] | None] = {
    "Proxy": None,                                     # вся секция
    "Telegram": ("enabled", "token", "secretKeyHash", "proxy"),
    "FunPay": ("golden_key", "user_agent", "locale", "oldMsgGetMode"),
    "Other": ("language",),
}


def _restart_sections(old, new) -> list[str]:
    """Секции/поля конфига, которые применит только перезапуск бота."""
    changed: list[str] = []
    for section, keys in _RESTART_KEYS.items():
        try:
            old_sec, new_sec = old[section], new[section]
        except (KeyError, IndexError):
            continue
        if keys is None:
            if dict(old_sec.items()) != dict(new_sec.items()):
                changed.append(section)
            continue
        for key in keys:
            if old_sec.get(key) != new_sec.get(key):
                changed.append(f"{section}.{key}")
                break
    return changed


def _clean(text: str) -> str:
    return _COLOR_TOKEN.sub("", _ANSI.sub("", text))


def _is_mobile() -> bool:
    """Android: бот живёт потоком внутри процесса приложения."""
    return os.environ.get("FPC_MOBILE") == "1"


class _BufferHandler(logging.Handler):
    """Переливает записи логгера в кольцевой буфер журнала приложения."""

    def __init__(self, bot: "BotProcess"):
        super().__init__(level=logging.INFO)
        self._bot = bot

    def emit(self, record: logging.LogRecord) -> None:  # noqa: D102
        try:
            level = "err" if record.levelno >= logging.ERROR else "out"
            self._bot._append(level, _clean(record.getMessage()))
        except Exception:  # noqa: BLE001 - журнал не должен ронять бота
            pass


class BotProcess:
    """Управляет подпроцессом бота и кольцевым буфером его журнала."""

    def __init__(self, cwd: str, python: str | None = None, entry: str = "main.py"):
        self._cwd = cwd
        self._python = python or sys.executable
        self._entry = entry
        self._proc: subprocess.Popen | None = None
        self._lock = threading.RLock()
        self._logs: deque[dict] = deque(maxlen=LOG_LIMIT)
        self._seq = 0
        self._reader: threading.Thread | None = None
        self._wanted = False          # хотим ли мы, чтобы бот работал
        self._started_at: float | None = None
        self._thread: threading.Thread | None = None   # Android: бот-поток
        self._cardinal = None                          # Android: экземпляр Cardinal
        self._log_handler: _BufferHandler | None = None
        if _is_mobile():
            self._seed_logs_from_file()

    # ------------------------------------------------------------------ #
    #  Состояние
    # ------------------------------------------------------------------ #

    @property
    def running(self) -> bool:
        with self._lock:
            if _is_mobile():
                return self._thread is not None and self._thread.is_alive()
            return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self) -> int | None:
        with self._lock:
            if _is_mobile():
                return os.getpid() if self.running else None
            return self._proc.pid if self._proc and self._proc.poll() is None else None

    @property
    def uptime(self) -> float:
        with self._lock:
            if not self._started_at or not self.running:
                return 0.0
            return max(0.0, time.time() - self._started_at)

    def status(self) -> dict:
        with self._lock:
            if _is_mobile():
                alive = self._thread is not None and self._thread.is_alive()
                return {
                    "running": alive,
                    "pid": os.getpid() if alive else None,
                    "exitCode": None,
                    "uptime": max(0.0, time.time() - self._started_at)
                    if (alive and self._started_at) else 0.0,
                    "logSeq": self._seq,
                    "wanted": self._wanted,
                }
            proc = self._proc
            code = proc.poll() if proc else None
            return {
                "running": proc is not None and code is None,
                "pid": proc.pid if proc and code is None else None,
                "exitCode": code,
                "uptime": self.uptime if (proc and code is None) else 0.0,
                "logSeq": self._seq,
                "wanted": self._wanted,
            }

    # ------------------------------------------------------------------ #
    #  Управление
    # ------------------------------------------------------------------ #

    @property
    def cardinal(self):
        """Живой Cardinal в потоке бота или None (Android; на десктопе бот — процесс)."""
        with self._lock:
            if not _is_mobile():
                return None
            if self._thread is None or not self._thread.is_alive():
                return None
            return self._cardinal

    def reload_config(self) -> dict:
        """
        Перечитывает конфиги с диска и применяет их к запущенному боту.

        На десктопе бот живёт отдельным процессом — там конфиг подхватывается
        при перезапуске. На Android Cardinal живёт в этом же процессе, поэтому
        настройки (приветствия, автоответы, автоподнятие, блок-лист…) должны
        применяться сразу, иначе переключатель в приложении ничего не делает
        до рестарта.

        :return: ``{"applied": bool, "restart": [секции, требующие перезапуска]}``
        """
        if not _is_mobile():
            return {"applied": False, "restart": [], "reason": "конфиг применится при перезапуске бота"}
        cardinal = self.cardinal
        if cardinal is None:
            return {"applied": False, "restart": [], "reason": "бот не запущен — конфиг применится при старте"}
        try:
            from Utils import config_loader as cfg_loader
            main_cfg = cfg_loader.load_main_config("configs/_main.cfg")
            ar_cfg = cfg_loader.load_auto_response_config("configs/auto_response.cfg")
            raw_ar = cfg_loader.load_raw_auto_response_config("configs/auto_response.cfg")
            ad_cfg = cfg_loader.load_auto_delivery_config("configs/auto_delivery.cfg")
        except Exception as exc:  # noqa: BLE001 - бот при этом жив, просто со старым конфигом
            self._append("err", f"Конфиг не перечитался: {exc}")
            logging.getLogger("bot").debug("TRACEBACK", exc_info=True)
            return {"applied": False, "restart": [], "reason": f"конфиг не перечитался: {exc}"}

        restart = _restart_sections(cardinal.MAIN_CFG, main_cfg)
        with self._lock:
            cardinal.MAIN_CFG = main_cfg
            cardinal.AR_CFG = ar_cfg
            cardinal.RAW_AR_CFG = raw_ar
            cardinal.AD_CFG = ad_cfg
        if restart:
            self._append("bot", "Конфиг применён; требует перезапуска бота: " + ", ".join(restart))
        else:
            self._append("bot", "Конфиг применён — изменения уже работают")
        return {"applied": True, "restart": restart}

    def start(self) -> dict:
        """Запускает бота. Если уже работает — просто возвращает статус."""
        with self._lock:
            if _is_mobile():
                return self._start_thread()
            if self._proc is not None and self._proc.poll() is None:
                return self.status()

            self._wanted = True
            env = dict(os.environ)
            # Не даём боту самому лезть в pip: зависимости уже установлены.
            env.setdefault("PYTHONUNBUFFERED", "1")
            env.setdefault("FPC_NO_AUTO_INSTALL", "1")

            self._proc = subprocess.Popen(
                [self._python, self._entry],
                cwd=self._cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                env=env,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
            )
            self._started_at = time.time()
            self._append("bot", "Бот запущен")
            self._reader = threading.Thread(target=self._pump, daemon=True)
            self._reader.start()
            return self.status()

    def stop(self, timeout: float = 10.0) -> dict:
        """Останавливает бота: SIGTERM, по необходимости — SIGKILL."""
        with self._lock:
            if _is_mobile():
                # Потоки в Python не убиваются: честную остановку на Android
                # выполняет приложение — убивает процесс движка и поднимает
                # его заново без бота (см. EngineController.recycle).
                self._wanted = False
                self._append("bot", "Остановка на Android — через приложение (перезапуск движка)")
                return self.status()
            self._wanted = False
            proc = self._proc
            if proc is None or proc.poll() is not None:
                self._append("bot", "Бот уже остановлен")
                return self.status()

            self._append("bot", "Останавливаю бота…")
            try:
                proc.send_signal(signal.SIGTERM)
            except OSError:
                pass

        deadline = time.time() + timeout
        while time.time() < deadline:
            with self._lock:
                if self._proc is None or self._proc.poll() is not None:
                    break
            time.sleep(0.1)

        with self._lock:
            if self._proc is not None and self._proc.poll() is None:
                self._append("bot", "Не завершился за отведённое время — убиваю")
                try:
                    self._proc.kill()
                except OSError:
                    pass
                self._proc.wait(timeout=5)
            self._proc = None
            self._started_at = None
            self._append("bot", "Бот остановлен")
            return self.status()

    def restart(self) -> dict:
        self.stop()
        time.sleep(0.3)
        return self.start()

    # ------------------------------------------------------------------ #
    #  Android: бот потоком внутри процесса приложения
    # ------------------------------------------------------------------ #

    def _start_thread(self) -> dict:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return self.status()
            self._wanted = True
            self._attach_log_handler()
            self._started_at = time.time()
            self._thread = threading.Thread(target=self._run_mobile, daemon=True, name="fpc-bot")
            self._append("bot", "Бот запущен")
            self._thread.start()
            return self.status()

    def _attach_log_handler(self) -> None:
        if self._log_handler is None:
            self._log_handler = _BufferHandler(self)
            logging.getLogger().addHandler(self._log_handler)

    def _seed_logs_from_file(self) -> None:
        """После перезапуска движка журнал в памяти пуст — достраиваем из файла."""
        try:
            files = [
                p for p in glob.glob(os.path.join(self._cwd, "logs", "*"))
                if os.path.isfile(p)
            ]
            files.sort(key=os.path.getmtime, reverse=True)
            for path in files:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    lines = fh.readlines()[-150:]
                lines = [l for l in (_clean(l).rstrip("\n") for l in lines) if l]
                if lines:
                    for line in lines:
                        self._append("out", line)
                    break
        except Exception:  # noqa: BLE001 - история не должна ломать запуск
            pass

    def _run_mobile(self) -> None:
        """Цикл Кардинала в отдельном потоке: конфиги -> init() -> run()."""
        try:
            self._append("bot", "Загружаю конфиги…")
            from Utils import config_loader as cfg_loader
            from cardinal import Cardinal
            from locales.localizer import Localizer

            main_cfg = cfg_loader.load_main_config("configs/_main.cfg")
            Localizer(main_cfg["Other"]["language"])
            ar_cfg = cfg_loader.load_auto_response_config("configs/auto_response.cfg")
            raw_ar = cfg_loader.load_raw_auto_response_config("configs/auto_response.cfg")
            ad_cfg = cfg_loader.load_auto_delivery_config("configs/auto_delivery.cfg")
        except Exception as exc:  # noqa: BLE001
            self._append("err", f"Конфиг не загрузился: {exc}")
            logging.getLogger("bot").debug("TRACEBACK", exc_info=True)
            return

        try:
            cardinal = Cardinal(main_cfg, ad_cfg, ar_cfg, raw_ar, FPC_VERSION).init()
            self._cardinal = cardinal
            try:
                from app import tgbridge
                tgbridge.attach(cardinal)
            except Exception:  # noqa: BLE001 - мост не должен ронять бота
                logging.getLogger("tgbridge").debug("TRACEBACK", exc_info=True)
            self._append("bot", "Кардинал запущен")
            cardinal.run()
            self._append("bot", "Бот завершился")
        except Exception as exc:  # noqa: BLE001
            self._append("err", f"Ошибка бота: {exc}")
            logging.getLogger("bot").error("Бот упал: %s", exc, exc_info=True)
        finally:
            # Живой Cardinal существует только пока крутится поток бота:
            # HTTP-слой по нему понимает, что бот остановлен.
            self._cardinal = None

    # ------------------------------------------------------------------ #
    #  Журнал
    # ------------------------------------------------------------------ #

    def logs(self, since: int = 0) -> dict:
        """Возвращает строки журнала с порядковым номером > since."""
        with self._lock:
            items = [e for e in self._logs if e["seq"] > since]
            return {"items": items, "seq": self._seq}

    def _append(self, level: str, text: str) -> None:
        text = text.rstrip("\n")
        if not text:
            return
        self._seq += 1
        self._logs.append({"seq": self._seq, "level": level, "text": text, "ts": time.time()})

    def _pump(self) -> None:
        """Читает stdout бота построчно, пока процесс жив."""
        proc = self._proc
        if proc is None or proc.stdout is None:
            return
        try:
            for line in proc.stdout:
                with self._lock:
                    self._append("out", line)
        except (ValueError, OSError):
            pass
        finally:
            with self._lock:
                code = proc.poll()
                if code is None:
                    self._append("bot", "Поток журнала закрыт")
                elif code != 0:
                    self._append("err", f"Бот завершился с кодом {code}")
                else:
                    self._append("bot", "Бот завершился")
