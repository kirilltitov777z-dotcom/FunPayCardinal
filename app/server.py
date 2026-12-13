"""
HTTP-сервер приложения.

Только стандартная библиотека: на телефоне не хочется тащить за собой ещё
пяток пакетов, а нужно отдать пару файлов, принять пару JSON-запросов и
открыть один поток Server-Sent Events.
"""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import re
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse, parse_qs

from .bot import BotProcess
from .config_io import ConfigStore, ConfigError
from .config_schema import ConfigValueError
from .fp import FunPayClient

WEB_ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")

# Раз в сколько секунд SSE шлёт статус и журнал.
PUSH_INTERVAL = 2.0

_CHAT_ID = re.compile(r"^/api/chats/(\d+)")

logger = logging.getLogger("app")


def _plugin_item(uuid: str, plugin: Any) -> dict:
    """Плагин -> JSON для приложения."""
    commands = getattr(plugin, "commands", None) or {}
    return {
        "uuid": uuid,
        "name": plugin.name,
        "version": plugin.version,
        "description": plugin.description,
        "credits": plugin.credits,
        "enabled": plugin.enabled,
        "pinned": plugin.pinned,
        "path": plugin.path,
        "settingsPage": bool(getattr(plugin, "settings_page", False)),
        "commands": [{"command": cmd, "description": desc} for cmd, desc in commands.items()],
    }


class NotConfigured(RuntimeError):
    """Чату не из чего работать: файла конфига ещё нет."""


def _json(payload: Any, status: int = 200) -> tuple[int, str, bytes]:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return status, "application/json; charset=utf-8", body


def _value_error(exc: ConfigValueError) -> tuple[int, str, bytes]:
    """Одно значение не прошло проверку — отвечаем текстом поля, а не стектрейсом."""
    error = {"section": exc.section, "field": exc.field, "message": exc.message}
    return _json({"error": exc.message, "errors": [error]}, 422)


class AppContext:
    """Всё общее, что живёт в одном процессе приложения."""

    def __init__(self, cwd: str, config_path: str):
        self.cwd = cwd
        self.bot = BotProcess(cwd=cwd)
        self.config = ConfigStore(config_path)
        self._fp: FunPayClient | None = None
        self._fp_lock = threading.RLock()
        self._repair_bundled_plugins()

    def _repair_bundled_plugins(self) -> None:
        """
        При старте перезаписываем старые копии KOSell Rent свежим кодом
        из APK: загруженный когда-то файл не должен перекрывать встроенный плагин.
        Настройки, лоты и аренды лежат в отдельных файлах и не трогаются.
        """
        import re
        import base64
        here = os.path.dirname(os.path.abspath(__file__))
        candidates = [
            os.path.join(self.cwd, "plugins", "KOSellRent.py"),
            os.path.abspath(os.path.join(here, "..", "plugins", "KOSellRent.py")),
        ]
        code = None
        # В APK(original) исходник плагина лежит в байткоде — берём его из
        # вшитого модуля. Это перебивает старый файл, загруженный вручную.
        try:
            from . import kosell_bundle
            code = base64.b64decode(kosell_bundle.SOURCE).decode("utf-8")
        except Exception:  # noqa: BLE001
            code = None
        if not code or "BIND_TO_PRE_INIT" not in code or "kosload" not in code:
            code = None
        for path in (candidates if code is None else []):
            if not os.path.isfile(path):
                continue
            try:
                text = open(path, "r", encoding="utf-8").read()
            except OSError:
                continue
            if "BIND_TO_PRE_INIT" in text and "kosload" in text:
                code = text
                break
        if code is None:
            return
        found = re.search(r'^UUID\s*=\s*["\']([^"\']+)', code, re.M)
        if not found:
            return
        try:
            self.repair_plugin(found.group(1), code)
        except Exception:  # noqa: BLE001 - пуск приложения не должен падать
            logger.debug("TRACEBACK", exc_info=True)

    # ------------------------------------------------------------------ #

    def status(self) -> dict:
        return {
            "bot": self.bot.status(),
            "configExists": self.config.exists,
            "account": self.account(),
        }

    def account(self) -> dict:
        """
        Профиль аккаунта для карточки «Аккаунт FunPay».

        Пока бот работает, аккаунт у него уже авторизован — показываем его,
        не трогая площадку вторым запросом. Иначе — свой клиент, если вы
        подключались кнопкой.
        """
        try:
            profile = self.fp.profile()
        except Exception:  # noqa: BLE001 - конфига ещё может не быть
            profile = {}
        if profile:
            return profile

        acc = self._bot_account()
        if acc is not None:
            return {"id": acc.id, "username": acc.username,
                    "banned": bool(acc.banned), "fromBot": True}
        return {}

    def _bot_account(self):
        """Авторизованный Account живого бота или None."""
        cardinal = self.bot.cardinal
        if cardinal is None:
            return None
        acc = getattr(cardinal, "account", None)
        if acc is not None and getattr(acc, "is_initiated", False):
            return acc
        return None

    def connect_account(self) -> dict:
        """
        Подключает аккаунт FunPay (кнопка «Подключить»).

        Если бот уже запущен и авторизован — берём его аккаунт сразу: это
        мгновенно и без лишнего запроса. Если бота нет — проверяем ключ
        лёгким запросом, без каталога (он на телефоне и упирался в таймаут).
        """
        acc = self._bot_account()
        if acc is not None:
            return {"id": acc.id, "username": acc.username,
                    "banned": bool(acc.banned), "fromBot": True}
        return self.fp.connect(load_catalog=False)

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

    def reload_bot_config(self) -> dict:
        """Перечитывает конфиги с диска и отдаёт их живому боту (см. BotProcess.reload_config)."""
        return self.bot.reload_config()

    def plugins(self) -> dict:
        """Список плагинов живого бота."""
        cardinal = self.bot.cardinal
        if cardinal is None:
            raise NotConfigured("Бот не запущен — плагины доступны после старта")
        items = [_plugin_item(uuid, plugin) for uuid, plugin in cardinal.plugins.items()]
        items.sort(key=lambda i: (not i["pinned"], i["name"].lower()))
        return {"plugins": items, "running": self.bot.running}

    def _plugin(self, uuid: str):
        cardinal = self.bot.cardinal
        if cardinal is None:
            raise NotConfigured("Бот не запущен — плагины доступны после старта")
        plugin = cardinal.plugins.get(uuid)
        if plugin is None:
            raise ConfigValueError("-", "uuid", "плагин не найден — обновите список")
        return plugin

    def plugin_settings(self, uuid: str) -> dict:
        """Файл настроек плагина для приложения: пары ключ-значение и текст."""
        from . import plugin_settings
        return plugin_settings.read(self.cwd, self._plugin(uuid))

    def repair_plugin(self, uuid: str, code: str) -> dict:
        """Перезаписывает все файлы плагина с данным UUID, не удаляя их."""
        import re
        if not uuid or len(code) < 10000 or "BIND_TO_PRE_INIT" not in code:
            raise ValueError("передан не код плагина")
        if f'UUID = "{uuid}"' not in code:
            raise ValueError("UUID в коде не совпадает")
        try:
            compile(code, "<plugin>", "exec")
        except SyntaxError as exc:
            raise ValueError(f"синтаксическая ошибка в коде: {exc}") from exc

        folder = os.path.join(self.cwd, "plugins")
        updated: list[str] = []
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                if not name.endswith(".py"):
                    continue
                path = os.path.join(folder, name)
                try:
                    with open(path, "r", encoding="utf-8") as fh:
                        text = fh.read()
                except OSError:
                    continue
                if re.search(r'^UUID\s*=\s*["\']' + re.escape(uuid) + r'["\']', text, re.M):
                    tmp = path + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as fh:
                        fh.write(code)
                        fh.flush()
                        os.fsync(fh.fileno())
                    os.replace(tmp, path)
                    updated.append("plugins/" + name)
        return {"ok": True, "updated": updated}

    def save_plugin_import(self, content: str) -> dict:
        """Кладёт JSON-выгрузку в storage/plugins/kosell_rent/import.json."""
        import json
        try:
            obj = json.loads(content)
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"некорректный JSON: {exc}") from exc
        if not isinstance(obj, dict) or obj.get("format") != "kosell_rent_backup":
            raise ValueError("это не выгрузка KOSell Rent")
        folder = os.path.join(self.cwd, "storage", "plugins", "kosell_rent")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "import.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
        return {"ok": True, "path": "storage/plugins/kosell_rent/import.json"}

    def save_plugin_settings(self, uuid: str, payload: dict) -> dict:
        from . import plugin_settings
        plugin = self._plugin(uuid)
        if payload.get("raw") is not None:
            result = plugin_settings.write(self.cwd, plugin, raw=payload["raw"])
        else:
            result = plugin_settings.write(self.cwd, plugin,
                                           values=payload.get("values", {}))
        logging.getLogger("plugins").info(
            "Настройки плагина %s сохранены в %s", plugin.name, result["file"])
        return result

    # ------------------------------------------------------------------ #
    #  Секретный пароль входа в Telegram-ПУ
    # ------------------------------------------------------------------ #

    def tg_password_status(self) -> dict:
        from Utils import cardinal_tools
        stored = self.config.secret_key_hash()
        return {
            "set": not cardinal_tools.secret_key_unset(stored),
            "usable": not cardinal_tools.secret_key_unusable(stored),
        }

    def set_tg_password(self, password: str) -> dict:
        """
        Задаёт (или очищает) пароль входа в ПУ бота: plaintext в API не живёт,
        сразу пишется хеш — такой же, как у first_setup и check_password.
        """
        from Utils import cardinal_tools
        password = str(password or "").strip()
        if not password:
            self.config.set_secret_key_hash("")
            result = {"ok": True, "set": False, "password": None}
        else:
            if len(password) < 8:
                raise ConfigValueError("-", "password", "минимум 8 символов")
            if password.lower() == password or password.upper() == password:
                raise ConfigValueError("-", "password", "нужны заглавные и строчные буквы")
            if not any(ch.isdigit() for ch in password):
                raise ConfigValueError("-", "password", "нужна хотя бы одна цифра")
            hashed = cardinal_tools.hash_password(password)
            self.config.set_secret_key_hash(hashed)
            result = {
                "ok": True,
                "set": True,
                "password": "bcrypt" if hashed.startswith("$2") else "fpc$1$",
            }
        self.reset_fp()
        self.reload_bot_config()
        # Telegram создаётся при старте бота: приложение перезапускает движок
        # само (EngineController.recycle) — из Python поток бота не убить.
        result["restart"] = True
        return result

    def upload_plugin(self, filename: str, data: bytes) -> dict:
        """
        Кладёт плагин в plugins/ и подключает его к живому боту.

        Проверяет то же самое, что и загрузка через Telegram: разметку noplug,
        UUID4, дубликат и синтаксис модуля. Невалидный файл удаляется —
        мусор в папке плагинов ломает следующий старт бота.
        """
        cardinal = self.bot.cardinal
        if cardinal is None:
            raise NotConfigured("Бот не запущен — запустите его, чтобы загрузить плагин")

        from cardinal import Cardinal, PluginData

        name = os.path.basename(filename or "").strip()
        if not name.lower().endswith(".py"):
            raise ConfigValueError("-", "file", "плагин должен быть файлом .py")
        name = re.sub(r"[^\w.\- ]", "_", name, flags=re.UNICODE).strip()
        if not name or name == ".py":
            raise ConfigValueError("-", "file", "не удалось определить имя файла")

        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            raise ConfigValueError("-", "file", "файл не в кодировке utf-8") from None
        if "\x00" in text:
            raise ConfigValueError("-", "file", "это не текстовый файл")

        folder = os.path.join(self.cwd, "plugins")
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, name)
        # Файл с таким именем уже есть — не затираем чужой плагин молча.
        if os.path.exists(path):
            raise ConfigValueError("-", "file", f"файл {name} уже существует — переименуйте плагин")

        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

        def discard(reason: str) -> None:
            try:
                os.remove(path)
            except OSError:
                pass
            raise ConfigValueError("-", "file", reason)

        try:
            if not Cardinal.is_plugin(name):
                discard("файл отмечен как noplug — он не для запуска")
            if "plugins" not in sys.path:
                sys.path.append("plugins")
            module, fields = Cardinal.load_plugin(name)
        except ConfigValueError:
            raise
        except Exception as exc:  # noqa: BLE001 - синтаксис/импорты плагина
            logging.getLogger("plugins").debug("TRACEBACK", exc_info=True)
            discard(f"плагин не загрузился: {exc.__class__.__name__}: {exc}")

        uuid = str(fields.get("UUID", ""))
        if not Cardinal.is_uuid_valid(uuid):
            discard("у плагина нет валидного UUID4")
        if uuid in cardinal.plugins:
            discard(f"плагин с UUID {uuid} уже загружен")

        plugin = PluginData(fields["NAME"], fields["VERSION"], fields["DESCRIPTION"], fields["CREDITS"], uuid,
                            f"plugins/{name}", module, fields["SETTINGS_PAGE"], fields["BIND_TO_DELETE"],
                            True, False)
        cardinal.plugins[uuid] = plugin
        try:
            cardinal.add_handlers_from_plugin(module, uuid)
        except Exception:  # noqa: BLE001 - хендлеры не должны ломать загрузку
            logging.getLogger("plugins").debug("TRACEBACK", exc_info=True)

        logging.getLogger("plugins").info("Плагин загружен: %s v%s (%s)", plugin.name, plugin.version, name)
        return {"plugin": _plugin_item(uuid, plugin), "running": self.bot.running}

    def plugin_action(self, action: str, uuid: str) -> dict:
        """Включает/выключает, закрепляет/открепляет или удаляет плагин."""
        cardinal = self.bot.cardinal
        if cardinal is None:
            raise NotConfigured("Бот не запущен")
        if uuid not in cardinal.plugins:
            raise ConfigValueError("-", "uuid", "плагин не найден — обновите список")
        plugin = cardinal.plugins[uuid]

        if action == "toggle":
            cardinal.toggle_plugin(uuid)
        elif action == "pin":
            cardinal.pin_plugin(uuid)
        elif action == "delete":
            if plugin.delete_handler:
                try:
                    plugin.delete_handler(cardinal, None)
                except Exception:  # noqa: BLE001
                    logging.getLogger("plugins").debug("TRACEBACK", exc_info=True)
            if os.path.exists(plugin.path):
                os.remove(plugin.path)
            # Хендлеры остаются в списках, но run_handlers пропускает всё,
            # чего нет в cardinal.plugins — чистить их руками не нужно.
            cardinal.plugins.pop(uuid, None)
            logging.getLogger("plugins").info("Плагин удалён: %s", plugin.name)
            return {"ok": True, "uuid": uuid}
        else:
            raise ConfigValueError("-", "action", "неизвестное действие")

        return {"plugin": _plugin_item(uuid, cardinal.plugins[uuid]), "running": self.bot.running}

    def greetings_reset(self) -> dict:
        """
        Сбрасывает кулдаун и порог приветствий — чтобы проверить приветствие
        сразу, а не через сутки.
        """
        cardinal = self.bot.cardinal
        if cardinal is None:
            raise NotConfigured("Бот не запущен")
        for chat_id in list(cardinal.old_users):
            cardinal.old_users[chat_id] = 0
        cardinal.greeting_chat_id_threshold = 0
        cardinal.greeting_threshold_chat_ids = set()
        try:
            from Utils import cardinal_tools
            cardinal_tools.cache_old_users(cardinal.old_users)
        except Exception:  # noqa: BLE001 - кэш не должен ломать сброс
            logging.getLogger("bot").debug("TRACEBACK", exc_info=True)
        logging.getLogger("bot").info("Кулдаун приветствий сброшен")
        return {"ok": True}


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

    def _raw_body(self) -> bytes:
        """Сырое тело запроса — для загрузки файлов (плагинов)."""
        length = int(self.headers.get("Content-Length") or 0)
        if length <= 0:
            return b""
        return self.rfile.read(length)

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
            if path == "/api/plugins":
                return self._send(_json(self.ctx.plugins()))
            if path == "/api/plugins/settings":
                uuid = parse_qs(url.query).get("uuid", [""])[0]
                return self._send(_json(self.ctx.plugin_settings(uuid)))
            if path == "/api/tg/password":
                return self._send(_json(self.ctx.tg_password_status()))
            if _CHAT_ID.match(path) and path.endswith("/messages"):
                return self._send(_json({"error": "метод не поддерживается"}, 405))
            if _CHAT_ID.match(path):
                chat_id = int(_CHAT_ID.match(path).group(1))
                return self._send(_json(self.ctx.fp.chat(chat_id)))
            if path.startswith("/api/"):
                return self._send(_json({"error": "не найдено"}, 404))
            return self._static(path)
        except ConfigValueError as exc:
            return self._send(_value_error(exc))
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
                return self._send(_json({"account": self.ctx.connect_account()}))
            if path == "/api/config/reload":
                self.ctx.reset_fp()
                return self._send(_json({"ok": True, "reload": self.ctx.reload_bot_config()}))
            if path == "/api/greetings/reset":
                return self._send(_json(self.ctx.greetings_reset()))
            if path == "/api/plugins/upload":
                name = parse_qs(url.query).get("name", [""])[0]
                data = self._raw_body()
                if not data:
                    return self._send(_json({"error": "файл пустой"}, 400))
                return self._send(_json(self.ctx.upload_plugin(name, data)))
            if path in ("/api/plugins/toggle", "/api/plugins/pin", "/api/plugins/delete"):
                payload = self._body()
                action = path.rsplit("/", 1)[1]
                return self._send(_json(self.ctx.plugin_action(action, str(payload.get("uuid", "")))))
            if path == "/api/plugins/settings":
                payload = self._body()
                return self._send(_json(self.ctx.save_plugin_settings(
                    str(payload.get("uuid", "")), payload)))
            if path == "/api/tg/password":
                payload = self._body()
                return self._send(_json(self.ctx.set_tg_password(
                    str(payload.get("password", "")))))
            if path == "/api/plugins/import":
                # Получаем выгрузку плагина напрямую (без Telegram-документа):
                # приложение затем применяет её командой /kosload.
                payload = self._body()
                return self._send(_json(self.ctx.save_plugin_import(
                    str(payload.get("content", "")))))
            if path == "/api/plugins/repair":
                # Перезаписывает все копии плагина с этим UUID свежим кодом:
                # старый загруженный файл перестаёт перекрывать встроенный.
                payload = self._body()
                return self._send(_json(self.ctx.repair_plugin(
                    str(payload.get("uuid", "")), str(payload.get("code", "")))))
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
        except ConfigValueError as exc:
            return self._send(_value_error(exc))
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
                # Конфиг применяется к живому боту сразу, без перезапуска.
                result["reload"] = self.ctx.reload_bot_config()
                return self._send(_json(result))
            if path != "/api/config":
                return self._send(_json({"error": "не найдено"}, 404))
            payload = self._body()
            result = self.ctx.config.write(payload.get("values", {}))
            self.ctx.reset_fp()          # конфиг мог смениться — пересоздаём клиента
            result["reload"] = self.ctx.reload_bot_config()
            return self._send(_json(result))
        except ConfigValueError as exc:
            return self._send(_value_error(exc))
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
