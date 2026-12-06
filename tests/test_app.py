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
            assert body["exists"] is True and body["values"]["FunPay"]["golden_key"] == "k"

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
