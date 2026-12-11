"""
Чтение и запись ``configs/_main.cfg``.

Конфиг — INI с разделителем ``:`` и регистрозависимыми ключами (в FPC
``optionxform = str``), поэтому здесь то же самое: иначе при сохранении
перестанут совпадать имена полей и бот перестанет находить настройки.

Перед записью каждое значение прогоняется через
:func:`app.config_schema.validate` — опечатка в числе или лишний символ в
переключателе не должны дойти до бота.
"""

from __future__ import annotations

import configparser
import os
import threading
from typing import Any

from .config_schema import SCHEMA, REQUIRED, validate, ConfigValueError

__all__ = ["ConfigStore", "ConfigError", "MASK", "mask_secret"]

_DEFAULTS_CACHE: dict | None = None


def _defaults() -> dict:
    """
    Дефолтные значения из :data:`first_setup.default_config`.

    Тот же источник, что и у бота при первичной настройке, поэтому файл,
    собранный из дефолтов + то, что пользователь поменял, проходит
    ``load_main_config`` без доработок. Импорт тяжёлый (telebot, colorama),
    поэтому результат кэшируется.
    """
    global _DEFAULTS_CACHE
    if _DEFAULTS_CACHE is None:
        try:
            from first_setup import default_config
            _DEFAULTS_CACHE = {s: dict(f) for s, f in default_config.items()}
        except Exception:  # noqa: BLE001 - без дефолтов тоже можно жить
            _DEFAULTS_CACHE = {}
    return _DEFAULTS_CACHE


def field_default(section: str, field: str) -> str:
    """
    Значение поля по умолчанию: сначала дефолт из ``first_setup``,
    иначе — выведенный из типа поля в схеме (toggle → ``"0"``,
    select → первый вариант, number → нижняя граница).
    """
    value = _defaults().get(section, {}).get(field)
    if value is not None and value != "":
        return value

    spec = SCHEMA.get(section, {}).get("fields", {}).get(field)
    if not spec:
        return ""
    kind = spec["type"]
    if kind == "toggle":
        return "0"
    if kind == "select":
        options = spec.get("options") or []
        return options[0][0] if options else ""
    if kind == "number":
        return str(spec.get("min", 0))
    return ""


class ConfigError(ValueError):
    """Не удалось сохранить конфиг; ``errors`` — список проблем по полям."""

    def __init__(self, errors: list[dict]):
        super().__init__("; ".join(f"[{e['section']}] {e['field']}: {e['message']}" for e in errors))
        self.errors = errors


# Маска секретов в ответе API: хвост виден, тело — нет. Такое значение
# обратно в файл не пишется (см. ConfigStore.write), иначе «Сохранить»
# затёр бы настоящий golden_key звёздочками.
MASK = "••••"


def mask_secret(value: str) -> str:
    """golden_key / токен -> маска для ответа API."""
    if not value:
        return value
    return f"{MASK}{value[-4:]}"


class ConfigStore:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.RLock()

    # ------------------------------------------------------------------ #

    @property
    def exists(self) -> bool:
        return os.path.exists(self.path)

    def _read(self) -> configparser.ConfigParser:
        parser = configparser.ConfigParser(delimiters=(":",), interpolation=None)
        parser.optionxform = str
        with open(self.path, "r", encoding="utf-8") as fh:
            parser.read_file(fh)
        return parser

    def read(self) -> dict:
        """
        Схема + текущие значения.

        Отсутствующие поля отдаются пустыми строками — фронтенд покажет их
        как незаполненные, а не как отсутствующие.
        """
        with self._lock:
            parser = self._read() if self.exists else None

            values: dict[str, dict[str, str]] = {}
            for section, data in SCHEMA.items():
                row: dict[str, str] = {}
                for name, spec in data["fields"].items():
                    if spec["type"] == "hidden":
                        continue
                    value = parser.get(section, name, fallback=None) if parser else None
                    if value is None or value == "":
                        # Пустое или отсутствующее — показываем то, что бот
                        # подставил бы сам: дефолт, а не пустую строку.
                        value = field_default(section, name)
                    elif spec["type"] == "secret":
                        # Секреты отдаём замаскированными — хвост для сверки.
                        value = mask_secret(value)
                    row[name] = value
                values[section] = row

            return {
                "path": self.path,
                "exists": self.exists,
                "schema": SCHEMA,
                "values": values,
            }

    def read_raw(self) -> str:
        """Сырой текст файла — для вкладки «как есть»."""
        if not self.exists:
            return ""
        with self._lock:
            with open(self.path, "r", encoding="utf-8") as fh:
                return fh.read()

    def secret_key_hash(self) -> str:
        """Хеш секретного пароля ПУ Telegram (только для проверки статуса)."""
        with self._lock:
            parser = self._read() if self.exists else None
            return (parser.get("Telegram", "secretKeyHash", fallback="")
                    if parser else "")

    def set_secret_key_hash(self, value: str) -> dict:
        """Записывает хеш пароля, не задевая остальные настройки конфига."""
        with self._lock:
            parser = self._read() if self.exists else configparser.ConfigParser(
                delimiters=(":",), interpolation=None)
            parser.optionxform = str
            if not parser.has_section("Telegram"):
                parser.add_section("Telegram")
            parser.set("Telegram", "secretKeyHash", str(value or ""))
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                parser.write(fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
        return {"ok": True, "path": self.path}

    def write_raw(self, raw: str) -> dict:
        """
        Сохраняет сырой текст, предварительно убедившись, что это валидный INI.

        :raises ConfigError: если текст не парсится или в нём нет ни одной
            известной секции — файл в этом случае не трогается.
        """
        raw = raw or ""
        parser = configparser.ConfigParser(delimiters=(":",), interpolation=None)
        parser.optionxform = str
        try:
            parser.read_string(raw)
        except configparser.Error as exc:
            raise ConfigError([{"section": "-", "field": "-", "message": f"ошибка разбора: {exc}"}]) from exc

        known = [s for s in SCHEMA if parser.has_section(s)]
        if raw.strip() and not known:
            raise ConfigError([{"section": "-", "field": "-",
                                "message": "ни одной известной секции — похоже, это не тот файл"}])

        with self._lock:
            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                fh.write(raw)
                if raw and not raw.endswith("\n"):
                    fh.write("\n")
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)

        return {"ok": True, "path": self.path}

    # ------------------------------------------------------------------ #

    def write(self, values: dict[str, dict[str, str]]) -> dict:
        """
        Сохраняет значения. Поля, не пришедшие в запросе, остаются как были.

        :raises ConfigError: если хоть одно значение не прошло проверку —
            файл в этом случае не трогается вообще.
        """
        errors: list[dict] = []
        clean: dict[str, dict[str, str]] = {}

        for section, data in values.items():
            if section not in SCHEMA:
                errors.append({"section": section, "field": "*", "message": "неизвестная секция"})
                continue
            clean[section] = {}
            for field, raw in data.items():
                spec = SCHEMA.get(section, {}).get("fields", {}).get(field)
                if (spec is not None and spec["type"] == "secret" and isinstance(raw, str)
                        and raw.startswith(MASK) and raw != ""):
                    # Секрет пришёл замаскированным — значение не менялось,
                    # оставляем в файле настоящее, а не звёздочки.
                    continue
                try:
                    clean[section][field] = validate(section, field, raw)
                except ConfigValueError as exc:
                    errors.append({"section": exc.section, "field": exc.field, "message": exc.message})

        if errors:
            raise ConfigError(errors)

        with self._lock:
            if self.exists:
                parser = self._read()
            else:
                parser = configparser.ConfigParser(delimiters=(":",), interpolation=None)
                parser.optionxform = str

            for section, rows in clean.items():
                if not parser.has_section(section):
                    parser.add_section(section)
                for field, value in rows.items():
                    parser.set(section, field, value)

            # Секции/поля, которых в файле ещё нет, но которые нужны боту,
            # досоздаём дефолтами из first_setup: load_main_config не принимает
            # пустые значения у большинства ключей. Сначала — все поля из
            # дефолтов (они покрывают и те, чего нет в схеме), затем —
            # обязательные из схемы, на случай если дефолта для них нет.
            defaults = _defaults()
            for section, fields in defaults.items():
                if not parser.has_section(section):
                    parser.add_section(section)
                for field, value in fields.items():
                    if not parser.has_option(section, field):
                        parser.set(section, field, value)
            for section, fields in REQUIRED.items():
                if not parser.has_section(section):
                    parser.add_section(section)
                for field in fields:
                    if not parser.has_option(section, field):
                        parser.set(section, field, field_default(section, field))

            os.makedirs(os.path.dirname(self.path) or ".", exist_ok=True)
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                parser.write(fh)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)

        return {"ok": True, "path": self.path}
