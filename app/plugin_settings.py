"""
Настройки плагинов для мобильного приложения.

У плагина FunPayCardinal своя страница настроек живёт в Telegram-боте и
рисуется самим плагином через callback-кнопки — перенести её в приложение
буквально нельзя. Здесь даём универсальный доступ к тому, что плагины
реально используют: к их файлам настроек (JSON / INI) рядом с плагином
и в storage/. Приложение показывает пары ключ-значение и сырой текст,
сохраняетchanges на месте; плагин подхватывает их при перезапуске бота.

Что умеет:
* находить файл настроек по имени файла плагина, UUID и явному атрибуту
  ``SETTINGS_FILE`` / ``CONFIG_FILE`` в модуле плагина;
* читать JSON (плоские ключи) и INI (ключи вида ``секция.поле``);
* писать как по парам, так и сырым текстом, атомарно и без путей извне cwd.
"""

from __future__ import annotations

import configparser
import json
import os
import re
from typing import Any

from .config_io import MASK, mask_secret

__all__ = ["read", "write"]

_KEY = re.compile(r"^[\w.\- ]{1,120}$", re.UNICODE)
_EXTS = (".json", ".cfg", ".ini")
_SECRET_WORDS = ("key", "token", "secret", "password", "passwd", "apikey")


def _is_secret(key: str) -> bool:
    """api_key / token / secret / password — маскируются в ответе приложению."""
    parts = re.split(r"[^a-z0-9]+", str(key).lower())
    return any(part in _SECRET_WORDS for part in parts)


def _rel(path: str) -> str | None:
    """Приводит путь к безопасному относительному (внутри cwd)."""
    if not isinstance(path, str) or not path.strip():
        return None
    norm = os.path.normpath(path.strip().replace("\\", "/"))
    if os.path.isabs(norm) or norm.startswith("..") or norm.startswith("/"):
        return None
    return norm


def _explicit(cwd: str, plugin: Any) -> list[str]:
    """Файл, который плагин объявил сам (KOSell Rent: SETTINGS_FILE)."""
    module = getattr(plugin, "plugin", None)
    out: list[str] = []
    for attr in ("SETTINGS_FILE", "CONFIG_FILE", "SETTINGS_PATH", "CONFIG_PATH"):
        value = getattr(module, attr, None)
        safe = _rel(value) if isinstance(value, str) else None
        if safe and safe not in out:
            out.append(safe)
    return out


def _candidates(cwd: str, plugin: Any) -> list[str]:
    stem = os.path.splitext(os.path.basename(getattr(plugin, "path", "") or ""))[0]
    uuid = getattr(plugin, "uuid", "") or ""
    bases: list[str] = []
    if stem:
        for suffix in ("", "_config", "_settings"):
            for ext in _EXTS:
                bases.append(f"plugins/{stem}{suffix}{ext}")
    if uuid:
        for ext in _EXTS:
            bases.append(f"plugins/{uuid}{ext}")

    # Плагины часто держат настройки в storage/ под своим именем — ищем и там.
    for folder in ("storage", "storage/cache", "storage/plugins"):
        full = os.path.join(cwd, folder)
        if not os.path.isdir(full):
            continue
        try:
            names = os.listdir(full)
        except OSError:
            continue
        for name in names:
            if not name.lower().endswith(_EXTS):
                continue
            if (stem and stem.lower() in name.lower()) or (uuid and uuid in name):
                bases.append(f"{folder}/{name}")

    out: list[str] = []
    for base in bases:
        if base not in out and os.path.isfile(os.path.join(cwd, base)):
            out.append(base)
    return out


def _default_file(cwd: str, plugin: Any) -> str:
    stem = os.path.splitext(os.path.basename(getattr(plugin, "path", "") or ""))[0] or "plugin"
    safe = re.sub(r"[^\w.\-]", "_", stem)
    return f"plugins/{safe}.json"


def resolve(cwd: str, plugin: Any) -> str:
    # Явно объявленный плагином файл имеет приоритет, даже если его ещё нет:
    # лучше создать settings.json там, где плагин его точно прочитает.
    explicit = _explicit(cwd, plugin)
    if explicit:
        return explicit[0]
    found = _candidates(cwd, plugin)
    return found[0] if found else _default_file(cwd, plugin)


def _parse(raw: str, fmt: str):
    if fmt == "json":
        data = json.loads(raw) if raw.strip() else {}
        if not isinstance(data, dict):
            raise ValueError("ожидался JSON-объект")
        return data
    parser = configparser.ConfigParser(delimiters=(":", "="), interpolation=None)
    parser.optionxform = str
    if raw.strip():
        parser.read_string(raw)
    return parser


def read(cwd: str, plugin: Any) -> dict:
    rel = resolve(cwd, plugin)
    path = os.path.join(cwd, rel)
    exists = os.path.isfile(path)
    fmt = "json" if rel.lower().endswith(".json") else "ini"
    raw = ""
    values: dict[str, str] = {}
    structured: set[str] = set()
    if exists:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            raw = fh.read()
        parsed = _parse(raw, fmt)
        if fmt == "json":
            for key, value in parsed.items():
                name = str(key)
                if isinstance(value, str):
                    values[name] = mask_secret(value) if _is_secret(name) else value
                else:
                    # Словари/списки отдаём как JSON-строку: приложение редактирует
                    # их текстом, а write() разберёт обратно в структуру.
                    values[name] = json.dumps(value, ensure_ascii=False)
                    structured.add(name)
        else:
            for section in parsed.sections():
                for key, value in parsed.items(section):
                    name = f"{section}.{key}"
                    values[name] = mask_secret(value) if _is_secret(name) else value

    entries = [
        {
            "key": k,
            "value": v,
            "secret": _is_secret(k),
            "structured": k in structured,
        }
        for k, v in values.items()
    ]
    hint = ""
    if getattr(plugin, "settings_page", False):
        hint = ("У плагина есть своя страница в Telegram («Плагины» → «Настройки»). "
                "Здесь можно править его файл настроек — изменения подхватятся после перезапуска бота.")
    elif not exists:
        hint = ("Файл настроек у этого плагина не найден. Если он хранит настройки в "
                f"{rel}, добавьте значения ниже и сохраните; иначе настройка доступна только в самом плагине.")
    else:
        hint = "Изменения подхватятся после перезапуска бота."

    return {
        "uuid": getattr(plugin, "uuid", ""),
        "name": getattr(plugin, "name", ""),
        "file": rel,
        "exists": exists,
        "format": fmt,
        "raw": raw,
        "values": values,
        "entries": entries,
        "settingsPage": bool(getattr(plugin, "settings_page", False)),
        "hint": hint,
    }


def _clean_values(values: Any) -> dict[str, str]:
    if not isinstance(values, dict) or len(values) > 200:
        raise ValueError("слишком много полей (максимум 200)")
    out: dict[str, str] = {}
    for key, value in values.items():
        key = str(key).strip()
        if not _KEY.match(key):
            raise ValueError(f"недопустимое имя поля: {key!r}")
        # Словари/списки приходят из API JSON — сохраняем их как JSON-строку,
        # иначе str() даст питоновские кавычки и плагин не прочитает файл.
        if isinstance(value, (dict, list)):
            text = json.dumps(value, ensure_ascii=False)
        else:
            text = "" if value is None else str(value)
        if len(text) > 20000:
            raise ValueError(f"слишком длинное значение поля {key!r}")
        out[key] = text
    return out


def _restore(name: str, text: str):
    """Возвращает структуру из JSON-строки; маску секрета не пишем обратно."""
    if _is_secret(name) and text.strip().startswith(MASK):
        return None
    stripped = text.lstrip()
    if stripped.startswith(("{", "[")):
        try:
            decoded = json.loads(text)
            if isinstance(decoded, (dict, list)):
                return decoded
        except Exception:  # noqa: BLE001 - оставляем как строку
            pass
    return text


def write(cwd: str, plugin: Any, values: Any = None, raw: Any = None) -> dict:
    """Записывает настройки плагина; ``raw`` имеет приоритет над ``values``."""
    rel = resolve(cwd, plugin)
    path = os.path.join(cwd, rel)
    fmt = "json" if rel.lower().endswith(".json") else "ini"
    exists = os.path.isfile(path)

    if raw is not None:
        text = str(raw)
        if MASK in text:
            raise ValueError("в тексте есть замаскированные секреты — введите ключ заново "
                             "или сохраняйте по полям")
        parsed = _parse(text, fmt)  # валидация до записи
        if fmt == "json":
            text = json.dumps(parsed, ensure_ascii=False, indent=2)
    else:
        changes = _clean_values(values)
        if not changes:
            raise ValueError("нет полей для сохранения")
        parsed = _parse(open(path, encoding="utf-8", errors="replace").read(), fmt) if exists else (
            {} if fmt == "json" else _parse("", fmt))
        if fmt == "json":
            for key, value in changes.items():
                restored = _restore(key, value)
                if restored is not None:
                    parsed[key] = restored
            text = json.dumps(parsed, ensure_ascii=False, indent=2)
        else:
            for key, value in changes.items():
                if _is_secret(key) and value.strip().startswith(MASK):
                    continue
                if "." in key:
                    section, field = key.split(".", 1)
                else:
                    section, field = "DEFAULT", key
                if not parsed.has_section(section):
                    parsed.add_section(section)
                parsed.set(section, field, value)
            lines: list[str] = []
            parsed.write(lines.append)
            text = "".join(lines)

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        fh.write(text)
        if text and not text.endswith("\n"):
            fh.write("\n")
        fh.flush()
        os.fsync(fh.fileno())
    os.replace(tmp, path)
    return {"ok": True, "file": rel, "restart": True}
