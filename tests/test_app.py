"""
Тесты приложения: схема конфига, хранилище, бот-подпроцесс, HTTP-слой.

Запуск из корня проекта:

    python -m pytest tests/ -q        # или
    python tests/test_app.py          # без pytest
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from app.config_schema import SCHEMA, validate, ConfigValueError          # noqa: E402
from app.config_io import ConfigStore, ConfigError, field_default         # noqa: E402
from app.bot import BotProcess                                             # noqa: E402


# ─────────────────────────── Схема ───────────────────────────

def test_schema_covers_all_bot_sections():
    """Схема обязана покрывать все секции, которые читает бот."""
    from first_setup import default_config
    missing = set(default_config) - set(SCHEMA)
    assert not missing, f"секции без схемы: {missing}"


def test_toggle_validation():
    assert validate("FunPay", "autoRaise", "0") == "0"
    assert validate("FunPay", "autoRaise", "1") == "1"
    for bad in ("2", "", "true", "yes"):
        try:
            validate("FunPay", "autoRaise", bad)
        except ConfigValueError:
            continue
        raise AssertionError(f"toggle принял {bad!r}")


def test_select_validation():
    assert validate("FunPay", "locale", "ru") == "ru"
    try:
        validate("FunPay", "locale", "de")
    except ConfigValueError:
        pass
    else:
        raise AssertionError("select принял несуществующий язык")


def test_number_range():
    assert validate("Other", "requestsDelay", "5") == "5"
    for bad in ("0", "101", "-1", "abc", "3.5"):
        try:
            validate("Other", "requestsDelay", bad)
        except ConfigValueError:
            continue
        raise AssertionError(f"number принял {bad!r}")


def test_unknown_field_rejected():
    try:
        validate("FunPay", "no_such_field", "1")
    except ConfigValueError:
        pass
    else:
        raise AssertionError("принято неизвестное поле")


def test_field_defaults_never_empty_for_toggles():
    """Пустой toggle сломал бы load_main_config — дефолт обязан быть 0/1."""
    for section, data in SCHEMA.items():
        for name, spec in data["fields"].items():
            if spec["type"] == "toggle":
                assert field_default(section, name) in ("0", "1"), f"{section}.{name}"


# ─────────────────────────── Хранилище ───────────────────────────

def _tmp_store(tmpdir: str) -> ConfigStore:
    return ConfigStore(os.path.join(tmpdir, "_main.cfg"))


def test_write_creates_valid_bot_config(tmp_path=None):
    """Файл, собранный приложением, обязан проходить валидацию бота."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        store = _tmp_store(td)
        store.write({"FunPay": {"golden_key": "abc", "autoRaise": "1", "locale": "ru"}})

        from Utils.config_loader import load_main_config
        cfg = load_main_config(store.path)
        assert cfg["FunPay"]["golden_key"] == "abc"
        assert cfg["FunPay"]["autoRaise"] == "1"
        # Недостанное подтянулось из дефолтов, а не пустой строкой.
        assert cfg["FunPay"]["autoResponse"] != ""


def test_write_rejects_bad_values_without_touching_file(tmp_path=None):
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        store = _tmp_store(td)
        store.write({"FunPay": {"golden_key": "ok"}})
        before = open(store.path, encoding="utf-8").read()

        try:
            store.write({"FunPay": {"autoRaise": "7"}})
        except ConfigError as exc:
            assert exc.errors and exc.errors[0]["field"] == "autoRaise"
        else:
            raise AssertionError("невалидное значение прошло")

        after = open(store.path, encoding="utf-8").read()
        assert before == after, "файл изменился, хотя валидация упала"


def test_write_rejects_unknown_section(tmp_path=None):
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        store = _tmp_store(td)
        try:
            store.write({"Nope": {"x": "1"}})
        except ConfigError:
            pass
        else:
            raise AssertionError("неизвестная секция прошла")


def test_write_raw_rejects_garbage(tmp_path=None):
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        store = _tmp_store(td)
        for bad in ("!!! not ini [[[", "[Whatever]\nfoo: bar\n"):
            try:
                store.write_raw(bad)
            except ConfigError:
                continue
            raise AssertionError(f"мусор прошёл: {bad!r}")
        assert not store.exists, "файл создался из мусора"


def test_write_raw_accepts_real_config(tmp_path=None):
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        store = _tmp_store(td)
        store.write_raw("[FunPay]\ngolden_key: xyz\nautoRaise: 0\n")
        assert store.exists
        assert "golden_key: xyz" in store.read_raw()


def test_read_shows_defaults_when_no_file(tmp_path=None):
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        store = _tmp_store(td)
        data = store.read()
        assert data["exists"] is False
        # Пустое поле не должно отдаваться пустым, если есть дефолт.
        assert data["values"]["FunPay"]["autoRaise"] in ("0", "1")


def test_secret_masking_roundtrip(tmp_path=None):
    """Секрет в API маскируется, а маска обратно не затирает файл."""
    import tempfile
    from app.config_io import mask_secret

    with tempfile.TemporaryDirectory() as td:
        store = _tmp_store(td)
        store.write({"FunPay": {"golden_key": "SUPERSECRETKEY1234"}})

        masked = store.read()["values"]["FunPay"]["golden_key"]
        assert masked == mask_secret("SUPERSECRETKEY1234") == "••••1234", masked

        # Форма «Сохранить всё» присылает маску — файл обязан хранить настоящее.
        store.write({"FunPay": {"golden_key": masked}})
        assert "SUPERSECRETKEY1234" in store.read_raw()

        # Вставка нового ключа работает как раньше.
        store.write({"FunPay": {"golden_key": "NEWKEY9876543210"}})
        raw = store.read_raw()
        assert "NEWKEY9876543210" in raw and "SUPERSECRETKEY1234" not in raw

        # Пустое значение — честная очистка, а не маска.
        store.write({"FunPay": {"golden_key": ""}})
        assert store.read()["values"]["FunPay"]["golden_key"] in ("", "abc")


# ─────────────────────────── Бот-подпроцесс ───────────────────────────

def test_bot_start_and_stop():
    """Бот поднимается и гаснет по SIGTERM; журнал при этом копится."""
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        # Пустой main.py: нам нужен только жизненный цикл, а не настоящий бот.
        entry = os.path.join(td, "main.py")
        with open(entry, "w", encoding="utf-8") as fh:
            fh.write("import sys, time\nprint('hello from bot', flush=True)\n"
                     "time.sleep(300)\n")

        bot = BotProcess(cwd=td, entry=entry)
        assert bot.running is False

        status = bot.start()
        assert status["running"] is True
        assert status["pid"]

        deadline = time.time() + 5
        while time.time() < deadline:
            texts = " ".join(e["text"] for e in bot.logs()["items"])
            if "hello from bot" in texts:
                break
            time.sleep(0.05)
        else:
            texts = " ".join(e["text"] for e in bot.logs()["items"])
        assert "hello from bot" in texts, f"журнал пуст: {texts!r}"

        stopped = bot.stop(timeout=5)
        assert stopped["running"] is False
        assert bot.pid is None


def test_bot_restart_swaps_process(tmp_path=None):
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        entry = os.path.join(td, "main.py")
        with open(entry, "w", encoding="utf-8") as fh:
            fh.write("import time\ntime.sleep(300)\n")
        bot = BotProcess(cwd=td, entry=entry)
        bot.start()
        first = bot.pid
        bot.restart()
        second = bot.pid
        assert second and second != first, "рестарт не поднял новый процесс"
        bot.stop(timeout=5)


def test_bot_stop_when_not_running_is_safe():
    bot = BotProcess(cwd=".", entry="main.py")
    status = bot.stop()
    assert status["running"] is False


# ─────────────────────────── HTTP ───────────────────────────

def _request(url: str, method: str = "GET", payload: dict | None = None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode())
    except urllib.error.HTTPError as exc:
        body = exc.read().decode()
        try:
            return exc.code, json.loads(body)
        except ValueError:
            return exc.code, {"error": body}


def test_http_endpoints():
    """Полный проход по маршрутам сервера на живом порту."""
    from app.server import serve
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        server = serve(host="127.0.0.1", port=0, cwd=ROOT,
                       config_path=os.path.join(td, "_main.cfg"))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base = f"http://127.0.0.1:{port}"
        try:
            status, body = _request(f"{base}/api/status")
            assert status == 200 and "bot" in body and "configExists" in body

            status, body = _request(f"{base}/api/config")
            assert status == 200 and body["schema"], "схема не отдалась"
            assert body["exists"] is False

            status, body = _request(f"{base}/api/sys")
            assert status == 200

            status, body = _request(f"{base}/api/chats")
            assert status == 409, f"без подключения ожидали 409, получили {status}"

            status, body = _request(f"{base}/api/config", "PUT",
                                    {"values": {"FunPay": {"autoRaise": "9"}}})
            assert status == 422 and body["errors"], "невалидное значение не отловилось"

            status, body = _request(f"{base}/api/config", "PUT",
                                    {"values": {"FunPay": {"golden_key": "k", "autoRaise": "1"}}})
            assert status == 200 and body.get("ok")

            status, body = _request(f"{base}/api/config")
            assert body["exists"] is True
            # Секрет отдаётся замаскированным, а не текстом.
            masked = body["values"]["FunPay"]["golden_key"]
            assert masked.startswith("••••"), masked

            # Сохранение с маской не затирает настоящее значение в файле.
            status, _ = _request(f"{base}/api/config", "PUT",
                                 {"values": {"FunPay": {"golden_key": masked}}})
            assert status == 200
            import configparser
            parser = configparser.ConfigParser(delimiters=(":",), interpolation=None)
            parser.optionxform = str
            parser.read(os.path.join(td, "_main.cfg"), encoding="utf-8")
            assert parser["FunPay"]["golden_key"] == "k", "маска затёрла настоящий ключ"

            status, body = _request(f"{base}/api/nope")
            assert status == 404

            # Статика и защита от выхода за корень.
            with urllib.request.urlopen(f"{base}/", timeout=10) as resp:
                assert resp.status == 200 and "text/html" in resp.headers["Content-Type"]
            status, _ = _request(f"{base}/api/chats/1/messages")
            assert status == 405, "GET на отправку должен быть 405"
        finally:
            server.shutdown()
            server.server_close()


def test_greetings_cooldown_units():
    """Кулдаун приветствий: дни, а легаси-секунды пересчитываются сами."""
    from Utils.cardinal_tools import greetings_cooldown_days

    assert greetings_cooldown_days("2") == 2
    assert greetings_cooldown_days(0) == 0
    assert greetings_cooldown_days("") == 0
    assert greetings_cooldown_days("abc") == 0
    # Старая панель писала «Кулдаун, сек»: 86400 → сутки, а не 237 лет.
    assert greetings_cooldown_days(86400) == 1
    assert greetings_cooldown_days(172800) == 2


def test_greetings_cooldown_validate_converts_legacy_seconds():
    assert validate("Greetings", "greetingsCooldown", "2") == "2"
    assert validate("Greetings", "greetingsCooldown", "0") == "0"
    assert validate("Greetings", "greetingsCooldown", "86400") == "1"
    for bad in ("3651", "90000", "-1", "abc"):
        try:
            validate("Greetings", "greetingsCooldown", bad)
        except ConfigValueError:
            continue
        raise AssertionError(f"кулдаун принял {bad!r}")


def _main_cfg(**patch):
    """Конфиг как у бота, но из дефолтов first_setup с парой подмен."""
    import configparser
    from first_setup import default_config

    parser = configparser.ConfigParser(delimiters=(":",), interpolation=None)
    parser.optionxform = str
    parser.read_dict({section: dict(fields) for section, fields in default_config.items()})
    for path, value in patch.items():
        section, field = path.split(".")
        parser.set(section, field, value)
    return parser


def test_restart_sections_detection():
    """Только настройки «жизни» бота требуют перезапуска, остальное — на лету."""
    from app.bot import _restart_sections

    base = _main_cfg()
    assert _restart_sections(base, _main_cfg()) == []
    # Мелочь — применяется сразу, бота дёргать не надо.
    assert _restart_sections(base, _main_cfg(**{"FunPay.autoRaise": "1"})) == []
    assert _restart_sections(base, _main_cfg(**{"Greetings.sendGreetings": "1"})) == []
    # А аккаунт/прокси/Telegram/language пересобираются только при старте.
    assert _restart_sections(base, _main_cfg(**{"FunPay.golden_key": "new"})) == ["FunPay.golden_key"]
    assert _restart_sections(base, _main_cfg(**{"Proxy.enable": "1"})) == ["Proxy"]
    assert _restart_sections(base, _main_cfg(**{"Telegram.enabled": "1"})) == ["Telegram.enabled"]
    assert _restart_sections(base, _main_cfg(**{"Other.language": "en"})) == ["Other.language"]


def test_plugins_api_requires_running_bot():
    """Плагины и сброс приветствий отвечают внятно, когда бота нет."""
    from app.server import serve
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        server = serve(host="127.0.0.1", port=0, cwd=ROOT,
                       config_path=os.path.join(td, "_main.cfg"))
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"
        try:
            status, body = _request(f"{base}/api/plugins")
            assert status == 409 and "Бот не запущен" in body["error"], body

            status, body = _request(f"{base}/api/greetings/reset", "POST")
            assert status == 409 and "Бот не запущен" in body["error"], body

            status, body = _request(f"{base}/api/plugins/toggle", "POST", {"uuid": "нет"})
            assert status == 409, body

            status, body = _request(f"{base}/api/plugins/delete", "POST", {"uuid": "нет"})
            assert status == 409, body

            # Загрузка без бота не должна оставлять мусор в plugins/.
            req = urllib.request.Request(f"{base}/api/plugins/upload?name=x.py",
                                         data=b"print(1)", method="POST")
            req.add_header("Content-Type", "application/octet-stream")
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    status, body = resp.status, json.loads(resp.read() or b"{}")
            except urllib.error.HTTPError as exc:
                status = exc.code
                body = json.loads(exc.read() or b"{}")
            assert status == 409, body
            assert not os.path.exists(os.path.join(ROOT, "plugins", "x.py")), "мусор остался"
        finally:
            server.shutdown()
            server.server_close()


class _FakeThread:
    """Заглушка живого потока бота — Cardinal в тестах не поднимаем."""

    def is_alive(self):
        return True


class _FakeCardinal:
    def __init__(self):
        self.plugins = {}
        self.registered = []
        self.old_users = {1: 100.0, 2: 200.0}
        self.greeting_chat_id_threshold = 5
        self.greeting_threshold_chat_ids = {3}

    def add_handlers_from_plugin(self, module, uuid):
        self.registered.append(uuid)

    def toggle_plugin(self, uuid):
        self.plugins[uuid].enabled = not self.plugins[uuid].enabled

    def pin_plugin(self, uuid):
        self.plugins[uuid].pinned = not self.plugins[uuid].pinned


_DEMO_PLUGIN = """
UUID = "12345678-1234-4234-8234-123456789abc"
NAME = "Demo"
VERSION = "1.0"
DESCRIPTION = "тестовый плагин"
CREDITS = "ollie"
SETTINGS_PAGE = False
BIND_TO_DELETE = None
"""


def test_upload_plugin_validation():
    """Загрузка плагина: мусор отклоняется, файл не остаётся, валидный — подключается."""
    import shutil
    import tempfile
    from app.server import AppContext, ConfigValueError

    td = tempfile.mkdtemp()
    old_cwd = os.getcwd()
    os.environ["FPC_MOBILE"] = "1"
    try:
        ctx = AppContext(cwd=td, config_path=os.path.join(td, "_main.cfg"))
        ctx.bot._thread = _FakeThread()
        ctx.bot._cardinal = _FakeCardinal()
        os.chdir(td)   # Cardinal читает plugins/ относительно рабочей папки

        def expect_error(fn, why):
            try:
                fn()
            except ConfigValueError:
                return
            raise AssertionError(f"принято без ошибки: {why}")

        # Не .py и пустой файл.
        expect_error(lambda: ctx.upload_plugin("note.txt", b"x"), "не-.py")
        expect_error(lambda: ctx.upload_plugin("empty.py", b""), "пустой файл")
        # Не utf-8 / бинарный мусор.
        expect_error(lambda: ctx.upload_plugin("bin.py", b"\xff\xfe\x00"), "бинарь")
        # Файл, помеченный noplug.
        expect_error(lambda: ctx.upload_plugin("skip.py", b"# noplug\nUUID = 'x'"), "noplug")
        # Сломанный синтаксис — файла остаться не должно.
        expect_error(lambda: ctx.upload_plugin("broken.py", b"def ("), "синтаксис")
        assert not os.path.exists(os.path.join(td, "plugins", "broken.py")), "битый файл остался"
        # Нет UUID4.
        expect_error(lambda: ctx.upload_plugin("nouuid.py", b"NAME = 'x'\n"), "нет UUID")

        # Валидный плагин: сохранился, зарегистрирован, хендлеры подключены.
        result = ctx.upload_plugin("demo_plugin.py", _DEMO_PLUGIN.encode())
        assert result["plugin"]["name"] == "Demo", result
        assert os.path.exists(os.path.join(td, "plugins", "demo_plugin.py"))
        uuid = result["plugin"]["uuid"]
        assert uuid in ctx.bot._cardinal.plugins
        assert uuid in ctx.bot._cardinal.registered

        # Второй раз с тем же именем — отказ, чужой файл не затирается.
        expect_error(lambda: ctx.upload_plugin("demo_plugin.py", _DEMO_PLUGIN.encode()), "дубль имени")
        # Тот же UUID в другом файле — тоже отказ, файл при этом подчищается.
        expect_error(lambda: ctx.upload_plugin("other.py", _DEMO_PLUGIN.encode()), "дубль UUID")
        assert not os.path.exists(os.path.join(td, "plugins", "other.py")), "дубль остался на диске"

        # Включение/удаление по UUID.
        item = ctx.plugin_action("toggle", uuid)["plugin"]
        assert item["enabled"] is False
        item = ctx.plugin_action("toggle", uuid)["plugin"]
        assert item["enabled"] is True
        ctx.plugin_action("delete", uuid)
        assert uuid not in ctx.bot._cardinal.plugins
        assert not os.path.exists(os.path.join(td, "plugins", "demo_plugin.py"))
        expect_error(lambda: ctx.plugin_action("delete", uuid), "удаление несуществующего")

        # Сброс приветствий: кулдаун и порог обнуляются — тест без ожидания суток.
        assert ctx.greetings_reset()["ok"]
        assert set(ctx.bot._cardinal.old_users.values()) == {0}
        assert ctx.bot._cardinal.greeting_chat_id_threshold == 0
        assert ctx.bot._cardinal.greeting_threshold_chat_ids == set()
    finally:
        os.chdir(old_cwd)
        os.environ.pop("FPC_MOBILE", None)
        shutil.rmtree(td, ignore_errors=True)


def test_static_traversal_blocked():
    from app.server import serve
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        server = serve(host="127.0.0.1", port=0, cwd=ROOT,
                       config_path=os.path.join(td, "_main.cfg"))
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            req = urllib.request.Request(f"http://127.0.0.1:{port}/../../etc/passwd")
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    code = resp.status
            except urllib.error.HTTPError as exc:
                code = exc.code
            assert code in (403, 404), f"тaversal прошёл: {code}"
        finally:
            server.shutdown()
            server.server_close()


def test_plugin_settings_roundtrip():
    """Настройки плагина: чтение, запись по полям и сырым текстом."""
    from app import plugin_settings
    import tempfile
    import types

    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "plugins"))
        plugin = types.SimpleNamespace(
            path="plugins/demo.py", uuid="11111111-1111-4111-8111-111111111111",
            name="Demo", settings_page=True, plugin=types.SimpleNamespace(),
        )
        first = plugin_settings.read(td, plugin)
        assert first["file"] == "plugins/demo.json" and not first["exists"]

        plugin_settings.write(td, plugin, values={"foo": "bar", "number": 2})
        loaded = plugin_settings.read(td, plugin)
        assert loaded["values"]["foo"] == "bar"
        assert loaded["values"]["number"] == "2"
        assert loaded["exists"]

        plugin_settings.write(td, plugin, values={"api_key": "secret123", "texts": {"hi": "there"}})
        loaded = plugin_settings.read(td, plugin)
        masked = loaded["values"]["api_key"]
        assert masked.startswith("••••")
        assert json.loads(loaded["values"]["texts"]) == {"hi": "there"}
        entry = next(e for e in loaded["entries"] if e["key"] == "texts")
        assert entry["structured"] and entry["secret"] is False

        # Маски не должны затирать настоящий ключ, структура — остаётся структурой.
        plugin_settings.write(td, plugin, values={
            "api_key": "••••1234", "texts": '{"hi": "new"}',
        })
        loaded = plugin_settings.read(td, plugin)
        assert loaded["values"]["api_key"] == masked
        assert "secret123" in open(os.path.join(td, "plugins/demo.json"), encoding="utf-8").read()

        plugin_settings.write(td, plugin, raw='{"only": "this"}')
        assert plugin_settings.read(td, plugin)["values"] == {"only": "this"}


def test_plugin_settings_explicit_file():
    """KOSell Rent держит настройки в SETTINGS_FILE — приложение обязано найти."""
    from app import plugin_settings
    import tempfile
    import types

    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "storage", "plugins", "kosell_rent"))
        rel = "storage/plugins/kosell_rent/settings.json"
        with open(os.path.join(td, rel), "w", encoding="utf-8") as fh:
            fh.write('{"api_key": "k", "enabled": true}')
        plugin = types.SimpleNamespace(
            path="plugins/KOSellRent.py", uuid="11111111-1111-4111-8111-111111111111",
            name="KOSell Rent", settings_page=True,
            plugin=types.SimpleNamespace(SETTINGS_FILE=rel),
        )
        data = plugin_settings.read(td, plugin)
        assert data["file"] == rel
        assert data["values"]["api_key"].startswith("••••")
        assert data["values"]["enabled"] == "true"

        # Даже если файл ещё не создан — пишем туда, откуда плагин читает.
        fresh = "storage/plugins/kosell_rent/fresh.json"
        plugin.plugin.SETTINGS_FILE = fresh
        assert plugin_settings.read(td, plugin)["file"] == fresh


def test_telegram_password_hash_stored():
    """Пароль ПУ сохраняется хешем и проверяется без plaintext в конфиге."""
    from Utils import cardinal_tools
    import tempfile

    with tempfile.TemporaryDirectory() as td:
        store = ConfigStore(os.path.join(td, "_main.cfg"))
        password = "SecretPass1"
        store.set_secret_key_hash(cardinal_tools.hash_password(password))
        stored = store.secret_key_hash()
        assert not cardinal_tools.secret_key_unset(stored)
        assert cardinal_tools.check_password(password, stored)
        store.set_secret_key_hash("")
        assert cardinal_tools.secret_key_unset(store.secret_key_hash())


# ─────────────────────────── Прогон ───────────────────────────

def _run_all() -> int:
    tests = [(n, o) for n, o in sorted(globals().items())
             if n.startswith("test_") and callable(o)]
    failed = 0
    for name, fn in tests:
        try:
            fn()
            print(f"  ok    {name}")
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  FAIL  {name}: {exc.__class__.__name__}: {exc}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(_run_all())
