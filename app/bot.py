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

import os
import signal
import subprocess
import sys
import threading
import time
from collections import deque

__all__ = ["BotProcess"]

# Сколько последних строк журнала храним в памяти.
LOG_LIMIT = 1000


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

    # ------------------------------------------------------------------ #
    #  Состояние
    # ------------------------------------------------------------------ #

    @property
    def running(self) -> bool:
        with self._lock:
            return self._proc is not None and self._proc.poll() is None

    @property
    def pid(self) -> int | None:
        with self._lock:
            return self._proc.pid if self._proc and self._proc.poll() is None else None

    @property
    def uptime(self) -> float:
        with self._lock:
            if not self._started_at or not self.running:
                return 0.0
            return max(0.0, time.time() - self._started_at)

    def status(self) -> dict:
        with self._lock:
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

    def start(self) -> dict:
        """Запускает бота. Если уже работает — просто возвращает статус."""
        with self._lock:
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
