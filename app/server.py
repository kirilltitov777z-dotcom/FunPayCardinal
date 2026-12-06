"""
HTTP-сервер приложения.

Только стандартная библиотека: на телефоне не хочется тащить за собой ещё
пяток пакетов, а нужно отдать пару файлов, принять пару JSON-запросов и
открыть один поток Server-Sent Events.
"""

from __future__ import annotations

import json
import mimetypes
import os
import re
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse, parse_qs

from .bot import BotProcess
from .config_io import ConfigStore, ConfigError
from .fp import FunPayClient

WEB_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

# Раз в сколько секунд SSE шлёт статус и журнал.
PUSH_INTERVAL = 2.0

_CHAT_ID = re.compile(r"^/api/chats/(\d+)")


class NotConfigured(RuntimeError):
    """Чату не из чего работать: файла конфига ещё нет."""


def _json(payload: Any, status: int = 200) -> tuple[int, str, bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return status, "application/json; charset=utf-8", body


class AppContext:
    """Всё общее, что живёт в одном процессе приложения."""

    def __init__(self, cwd: str, config_path: str):
        self.cwd = cwd
        self.bot = BotProcess(cwd=cwd)
        self.config = ConfigStore(config_path)
        self._fp: FunPayClient | None = None
        self._fp_lock = threading.RLock()

    # ------------------------------------------------------------------ #

    def status(self) -> dict:
        return {
            "bot": self.bot.status(),
            "configExists": self.config.exists,
            "account": self._safe(lambda: self.fp.profile(), default={}),
        }

    def _safe(self, fn, default=None):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - любой сбой не должен ронять сервер
            if default is not None:
                return default
            raise exc

    # ------------------------------------------------------------------ #
    #  FunPay-клиент: создаётся лениво, пере-создаётся при смене конфига
    # ------------------------------------------------------------------ #

    @property
    def fp(self) -> FunPayClient:
        with self._fp_lock:
            if self._fp is None:
                self._fp = self._build_fp()
            return self._fp

    def _build_fp(self) -> FunPayClient:
        from Utils import config_loader as cfg_loader

        if not self.config.exists:
            raise NotConfigured("Конфиг не создан — заполните его во вкладке «Конфиг»")
        main_cfg = cfg_loader.load_main_config(self.config.path)
        proxy = None
        if main_cfg["Proxy"].getboolean("enable") and main_cfg["Proxy"]["proxy"]:
            from Utils.cardinal_tools import validate_proxy, build_proxy
            scheme, login, password, ip, port = validate_proxy(main_cfg["Proxy"]["proxy"])
            proxy_str = build_proxy(scheme, login, password, ip, port)
            proxy = {"http": proxy_str, "https": proxy_str}

        return FunPayClient(
            golden_key=main_cfg["FunPay"]["golden_key"],
            user_agent=main_cfg["FunPay"]["user_agent"],
            proxy=proxy,
            locale=main_cfg["FunPay"]["locale"],
            client_name="CardinalApp/1.0",
        )

    def reset_fp(self) -> None:
        with self._fp_lock:
            self._fp = None


class Handler(BaseHTTPRequestHandler):
    ctx: AppContext  # подставляется при создании сервера
    server_version = "CardinalApp"
    sys_version = ""

    # -------------------------------------------------------------- #
    #  Инфраструктура
    # -------------------------------------------------------------- #

    def log_message(self, *args) -> None:  # тишина в консоли
        pass

    def _send(self, resp: tuple[int, str, bytes]) -> None:
        code, ctype, body = resp
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _body(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return {}
        raw = self.rfile.read(length)
        try:
            data = json.loads(raw.decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except (ValueError, UnicodeDecodeError):
            return {}

    # -------------------------------------------------------------- #
    #  Роутер
    # -------------------------------------------------------------- #

    @staticmethod
    def _fail(exc: Exception) -> tuple[int, str, bytes]:
        """
        Исключение -> понятный ответ.

        Тексты ошибок FPC порой состоят из кучи заголовков запроса — в UI
        такое читать нельзя, поэтому всё лишнее обрезается, а известные
        случаи получают внятную формулировку.
        """
        try:
            from FunPayAPI import exceptions as fp_exc
        except Exception:  # noqa: BLE001
            fp_exc = None

        if fp_exc is not None and isinstance(exc, fp_exc.AccountNotInitiatedError):
            return _json({"error": "Аккаунт не подключён — нажмите «Подключить»"}, 409)
        if fp_exc is not None and isinstance(exc, fp_exc.UnauthorizedError):
            return _json({"error": "FunPay не принял авторизацию — проверьте golden_key"}, 401)
        if isinstance(exc, NotConfigured):
            return _json({"error": str(exc)}, 409)

        message = str(exc).strip() or exc.__class__.__name__
        # Убираем простыню с заголовками и телом ответа, если она попалась.
        for marker in ("\nЗаголовки запроса:", "\nТело запроса:"):
            if marker in message:
                message = message.split(marker, 1)[0]
        message = " ".join(message.split())
        if len(message) > 300:
            message = message[:297] + "…"

        # Ожидаемые ошибки (авторизация, сеть) — в журнал не пишем:
        # они и так видны в ответе, а трейсбек только засоряет экран.
        traceback.print_exc()
        return _json({"error": message}, 500)

    def do_GET(self) -> None:
        url = urlparse(self.path)
        path = url.path
        try:
            if path == "/api/status":
                return self._send(_json(self.ctx.status()))
            if path == "/api/logs":
                since = int(parse_qs(url.query).get("since", ["0"])[0] or 0)
                return self._send(_json(self.ctx.bot.logs(since)))
            if path == "/api/chats":
                return self._send(_json({"chats": self.ctx.fp.chats()}))
            if path == "/api/config":
                return self._send(_json(self.ctx.config.read()))
            if path == "/api/config/raw":
                return self._send(_json({"raw": self.ctx.config.read_raw()}))
            if path == "/api/sys":
                return self._send(_json(self._sysinfo()))
            if path == "/api/tg":
                from . import tgbridge
                return self._send(_json(tgbridge.describe()))
            if path == "/api/tg/messages":
                from . import tgbridge
                since = int(parse_qs(url.query).get("since", ["0"])[0] or 0)
                bridge = tgbridge.current()
                return self._send(_json(bridge.messages(since) if bridge
                                        else {"items": [], "seq": 0}))
            if path == "/api/events":
                return self._stream()
            if _CHAT_ID.match(path) and path.endswith("/messages"):
                return self._send(_json({"error": "метод не поддерживается"}, 405))
            if _CHAT_ID.match(path):
                chat_id = int(_CHAT_ID.match(path).group(1))
                return self._send(_json(self.ctx.fp.chat(chat_id)))
            if path.startswith("/api/"):
                return self._send(_json({"error": "не найдено"}, 404))
            return self._static(path)
        except ValueError as exc:
            return self._send(_json({"error": str(exc)}, 400))
        except Exception as exc:  # noqa: BLE001
            return self._send(self._fail(exc))

    def do_POST(self) -> None:
        url = urlparse(self.path)
        path = url.path
        try:
            if path == "/api/bot/start":
                return self._send(_json(self.ctx.bot.start()))
            if path == "/api/bot/stop":
                return self._send(_json(self.ctx.bot.stop()))
            if path == "/api/bot/restart":
                return self._send(_json(self.ctx.bot.restart()))
            if path == "/api/fp/connect":
                return self._send(_json({"account": self.ctx.fp.connect()}))
            if path == "/api/config/reload":
                self.ctx.reset_fp()
                return self._send(_json({"ok": True}))
            if path == "/api/tg/send":
                from . import tgbridge
                bridge = tgbridge.current()
                if bridge is None:
                    return self._send(_json({
                        "error": "Telegram выключен в конфиге или бот не запущен"}, 409))
                payload = self._body()
                message = bridge.send(str(payload.get("text", "")))
                return self._send(_json({"ok": True, "message": message}))

            match = _CHAT_ID.match(path)
            if match and path.endswith("/messages"):
                payload = self._body()
                text = str(payload.get("text", ""))
                message = self.ctx.fp.send(int(match.group(1)), text)
                return self._send(_json({"message": message}))

            if path.startswith("/api/"):
                return self._send(_json({"error": "не найдено"}, 404))
            return self._send(_json({"error": "метод не поддерживается"}, 405))
        except ConfigError as exc:
            return self._send(_json({"error": str(exc), "errors": exc.errors}, 422))
        except ValueError as exc:
            return self._send(_json({"error": str(exc)}, 400))
        except Exception as exc:  # noqa: BLE001
            return self._send(self._fail(exc))

    def do_PUT(self) -> None:
        try:
            path = urlparse(self.path).path
            if path == "/api/config/raw":
                payload = self._body()
                result = self.ctx.config.write_raw(str(payload.get("raw", "")))
                self.ctx.reset_fp()
                return self._send(_json(result))
            if path != "/api/config":
                return self._send(_json({"error": "не найдено"}, 404))
            payload = self._body()
            result = self.ctx.config.write(payload.get("values", {}))
            self.ctx.reset_fp()          # конфиг мог смениться — пересоздаём клиента
            return self._send(_json(result))
        except ConfigError as exc:
            return self._send(_json({"error": str(exc), "errors": exc.errors}, 422))
        except ValueError as exc:
            return self._send(_json({"error": str(exc)}, 400))
        except Exception as exc:  # noqa: BLE001
            return self._send(self._fail(exc))

    # -------------------------------------------------------------- #
    #  Система
    # -------------------------------------------------------------- #

    @staticmethod
    def _sysinfo() -> dict:
        try:
            from Utils import sysinfo
        except Exception:  # noqa: BLE001
            return {}
        out: dict = {}
        try:
            mem = sysinfo.virtual_memory()
            out["memText"] = f"{mem.available // (1 << 20)} МБ / {mem.total // (1 << 20)} МБ"
        except Exception:  # noqa: BLE001
            pass
        try:
            # 0.0 означает «/proc/stat недоступен» — тогда берём load average.
            cpu = sysinfo.cpu_percent(interval=0.0)
            if isinstance(cpu, (int, float)) and cpu:
                out["cpuText"] = f"{cpu:.0f}%"
        except Exception:  # noqa: BLE001
            pass
        if "cpuText" not in out:
            try:
                one, _, _ = sysinfo.loadavg()
                out["loadText"] = f"{one:.2f}"
            except Exception:  # noqa: BLE001
                pass
        try:
            out["cores"] = sysinfo.cpu_count()
        except Exception:  # noqa: BLE001
            pass
        return out

    # -------------------------------------------------------------- #
    #  SSE
    # -------------------------------------------------------------- #

    def _stream(self) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

        def push(event: str, data: Any) -> bool:
            try:
                payload = json.dumps(data, ensure_ascii=False)
                self.wfile.write(f"event: {event}\ndata: {payload}\n\n".encode("utf-8"))
                self.wfile.flush()
                return True
            except (BrokenPipeError, ConnectionResetError, ValueError, OSError):
                return False

        seq = 0
        try:
            while True:
                if not push("status", self.ctx.bot.status()):
                    return
                logs = self.ctx.bot.logs(seq)
                if logs["items"]:
                    seq = logs["seq"]
                    if not push("logs", logs["items"]):
                        return
                if not push("tick", {"ts": int(time.time())}):
                    return
                time.sleep(PUSH_INTERVAL)
        except (BrokenPipeError, ConnectionResetError, OSError):
            return

    # -------------------------------------------------------------- #
    #  Статика
    # -------------------------------------------------------------- #

    def _static(self, path: str) -> None:
        rel = "index.html" if path in ("", "/") else path.lstrip("/")
        target = os.path.normpath(os.path.join(WEB_ROOT, rel))
        # Ниже корня статики — только так.
        if not target.startswith(os.path.normpath(WEB_ROOT) + os.sep) and target != os.path.normpath(WEB_ROOT):
            return self._send(_json({"error": "запрещено"}, 403))
        if not os.path.isfile(target):
            return self._send(_json({"error": "не найдено"}, 404))

        ctype = mimetypes.guess_type(target)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        with open(target, "rb") as fh:
            body = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass


def serve(host: str = "127.0.0.1", port: int = 8765, cwd: str | None = None,
          config_path: str | None = None, autostart_bot: bool = False) -> ThreadingHTTPServer:
    cwd = cwd or os.getcwd()
    ctx = AppContext(cwd=cwd, config_path=config_path or os.path.join(cwd, "configs", "_main.cfg"))

    handler = type("BoundHandler", (Handler,), {"ctx": ctx})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    if autostart_bot:
        # Android: флаг «бот запущен» переживает перезапуск движка.
        ctx.bot.start()
    return server
