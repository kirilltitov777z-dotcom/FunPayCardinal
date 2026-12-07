"""
Схема ``configs/_main.cfg``.

Описывает, какие секции и поля есть в конфиге, как они называются для
человека и каким элементом управления рисуются. Тот же набор полей и та же
валидация, что в :func:`Utils.config_loader.load_main_config` — схема здесь
нужна, чтобы фронтенд мог построить форму, а бэкенд — проверить значения
перед записью.

Типы полей:
    toggle  — переключатель, значения "0" / "1"
    select  — выпадающий список из options
    number  — число в диапазоне [min, max]
    text    — строка одной строкой
    area    — многострочный текст
    secret  — то же, что text, но значение маскируется в ответе API
"""

from __future__ import annotations

__all__ = ["SCHEMA", "validate"]

# Общие опции языка.
_LANGUAGES = [("ru", "Русский"), ("en", "English"), ("uk", "Українська")]

SCHEMA: dict[str, dict] = {
    "FunPay": {
        "title": "FunPay",
        "desc": "Авторизация и поведение на площадке.",
        "fields": {
            "golden_key": {"type": "secret", "label": "Golden Key",
                           "hint": "Значение куки golden_key из браузера"},
            "user_agent": {"type": "text", "label": "User-Agent",
                           "hint": "Должен совпадать с браузером, из которого взят ключ"},
            "autoRaise": {"type": "toggle", "label": "Авто-поднятие лотов"},
            "autoResponse": {"type": "toggle", "label": "Автоответы"},
            "autoDelivery": {"type": "toggle", "label": "Автовыдача"},
            "multiDelivery": {"type": "toggle", "label": "Мультивыдача"},
            "autoRestore": {"type": "toggle", "label": "Авто-восстановление лотов"},
            "autoDisable": {"type": "toggle", "label": "Авто-отключение при ошибках"},
            "oldMsgGetMode": {"type": "toggle", "label": "Старый режим получения сообщений"},
            "keepSentMessagesUnread": {"type": "toggle", "label": "Не помечать отправленные прочитанными"},
            "locale": {"type": "select", "label": "Язык FunPay", "options": _LANGUAGES},
        },
    },
    "Telegram": {
        "title": "Telegram",
        "desc": "Уведомления и управление через Telegram-бота.",
        "fields": {
            "enabled": {"type": "toggle", "label": "Включён"},
            "token": {"type": "secret", "label": "Токен бота"},
            "secretKeyHash": {"type": "hidden", "label": "Хеш секретного пароля"},
            "blockLogin": {"type": "toggle", "label": "Блокировать вход по команде"},
            "proxy": {"type": "text", "label": "Прокси", "hint": "Например socks5://user:pass@host:port"},
        },
    },
    "BlockList": {
        "title": "Блок-лист",
        "desc": "Что боту запрещено делать автоматически.",
        "fields": {
            "blockDelivery": {"type": "toggle", "label": "Запретить автовыдачу"},
            "blockResponse": {"type": "toggle", "label": "Запретить автоответы"},
            "blockNewMessageNotification": {"type": "toggle", "label": "Запретить уведомления о сообщениях"},
            "blockNewOrderNotification": {"type": "toggle", "label": "Запретить уведомления о заказах"},
            "blockCommandNotification": {"type": "toggle", "label": "Запретить уведомления о командах"},
        },
    },
    "NewMessageView": {
        "title": "Просмотр сообщений",
        "desc": "Какие сообщения показывать в уведомлениях.",
        "fields": {
            "includeMyMessages": {"type": "toggle", "label": "Показывать свои"},
            "includeFPMessages": {"type": "toggle", "label": "Показывать сообщения FunPay"},
            "includeBotMessages": {"type": "toggle", "label": "Показывать сообщения ботов"},
            "notifyOnlyMyMessages": {"type": "toggle", "label": "Только свои"},
            "notifyOnlyFPMessages": {"type": "toggle", "label": "Только FunPay"},
            "notifyOnlyBotMessages": {"type": "toggle", "label": "Только боты"},
            "showImageName": {"type": "toggle", "label": "Показывать имя изображения"},
        },
    },
    "Greetings": {
        "title": "Приветствия",
        "desc": "Автоматическое приветствие в новых чатах.",
        "fields": {
            "ignoreSystemMessages": {"type": "toggle", "label": "Игнорировать системные"},
            "onlyNewChats": {"type": "toggle", "label": "Только новые чаты"},
            "sendGreetings": {"type": "toggle", "label": "Отправлять приветствие"},
            "greetingsText": {"type": "area", "label": "Текст приветствия",
                              "hint": "Переменные: $chat_name, $username"},
            "greetingsCooldown": {"type": "number", "label": "Кулдаун между приветствиями, дней",
                                  "hint": "0 — без кулдауна; старые значения в секундах пересчитаются сами",
                                  "min": 0, "max": 3650},
        },
    },
    "OrderConfirm": {
        "title": "Подтверждение заказа",
        "desc": "Ответ покупателю после подтверждения заказа.",
        "fields": {
            "watermark": {"type": "toggle", "label": "Водяной знак"},
            "sendReply": {"type": "toggle", "label": "Отправлять ответ"},
            "replyText": {"type": "area", "label": "Текст ответа",
                          "hint": "Переменные: $username, $order_id"},
        },
    },
    "ReviewReply": {
        "title": "Ответы на отзывы",
        "desc": "Автоответ на оставленный отзыв, по звёздам.",
        "fields": {
            **{f"star{i}Reply": {"type": "toggle", "label": f"Звёзд: {i}"} for i in range(1, 6)},
            **{f"star{i}ReplyText": {"type": "area", "label": f"Текст для {i} звёзд"} for i in range(1, 6)},
        },
    },
    "Proxy": {
        "title": "Прокси",
        "desc": "Выходные запросы через прокси.",
        "fields": {
            "enable": {"type": "toggle", "label": "Использовать прокси"},
            "proxy": {"type": "text", "label": "Адрес",
                      "hint": "scheme://login:password@ip:port"},
            "check": {"type": "toggle", "label": "Проверять при запуске"},
        },
    },
    "Other": {
        "title": "Прочее",
        "desc": "Общие настройки.",
        "fields": {
            "watermark": {"type": "text", "label": "Водяной знак"},
            "requestsDelay": {"type": "number", "label": "Задержка запросов, сек", "min": 1, "max": 100},
            "language": {"type": "select", "label": "Язык интерфейса", "options": _LANGUAGES},
        },
    },
}

# Секции и поля, которые обязаны присутствовать в конфиге (как в config_loader).
REQUIRED = {
    section: [name for name, f in data["fields"].items() if f["type"] != "hidden"]
    for section, data in SCHEMA.items()
}


class ConfigValueError(ValueError):
    """Значение не прошло проверку схемы."""

    def __init__(self, section: str, field: str, message: str):
        super().__init__(f"[{section}] {field}: {message}")
        self.section = section
        self.field = field
        self.message = message


def validate(section: str, field: str, value: str) -> str:
    """
    Проверяет одно значение по схеме и возвращает его нормализованную форму.

    :raises ConfigValueError: если секции/поля нет в схеме или значение невалидно.
    """
    spec = SCHEMA.get(section, {}).get("fields", {}).get(field)
    if spec is None:
        raise ConfigValueError(section, field, "неизвестное поле")

    kind = spec["type"]
    value = "" if value is None else str(value)

    if kind == "toggle":
        if value not in ("0", "1"):
            raise ConfigValueError(section, field, "ожидалось 0 или 1")
        return value

    if kind == "select":
        allowed = [key for key, _ in spec["options"]]
        if value not in allowed:
            raise ConfigValueError(section, field, f"допустимо: {', '.join(allowed)}")
        return value

    if kind == "number":
        if not value.isdigit():
            raise ConfigValueError(section, field, "ожидалось целое число")
        number = int(value)
        low, high = spec.get("min", 0), spec.get("max", 10**9)
        # Старая панель подписывала кулдаун приветствий как «сек» — сохранение
        # не должно падать на легаси-значении: 86400 сек → 1 день.
        if section == "Greetings" and field == "greetingsCooldown" and number > high:
            seconds_in_day = 24 * 60 * 60
            if number % seconds_in_day == 0 and low <= number // seconds_in_day <= high:
                number //= seconds_in_day
            else:
                raise ConfigValueError(section, field, f"диапазон: {low}–{high} (дней)")
        if not low <= number <= high:
            raise ConfigValueError(section, field, f"диапазон: {low}–{high}")
        return str(number)

    if kind == "hidden":
        return value

    # text / area / secret
    if len(value) > 20000:
        raise ConfigValueError(section, field, "слишком длинное значение")
    return value
