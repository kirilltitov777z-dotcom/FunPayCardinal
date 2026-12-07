"""
Клиент FunPay для чата приложения.

Живёт отдельно от запущенного бота: бот работает подпроцессом и сам владеет
своим Runner'ом, а здесь запросы делаются по мере необходимости — один
запрос на обновление списка, один на открытие чата. Никакого второго
фонового опроса площадки, никакой гонки двух сессий за один аккаунт.

Плюс к этому чат остаётся рабочим, даже когда бот остановлен.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

import FunPayAPI
from FunPayAPI import exceptions as fp_exceptions
from FunPayAPI import types as fp_types

logger = logging.getLogger("app.fp")


def _enum(value: Any) -> str | None:
    """Enum -> строка. У MessageTypes значение есть, у кого нет — сам объект."""
    if value is None:
        return None
    return str(getattr(value, "value", value))


def chat_to_dict(chat: fp_types.ChatShortcut) -> dict:
    return {
        "id": chat.id,
        "name": chat.name or f"Чат {chat.id}",
        "lastMessage": chat.last_message_text or "",
        "unread": bool(chat.unread),
        "lastByBot": bool(chat.last_by_bot),
        "nodeName": chat.node_name,
        "messageId": chat.node_msg_id,
    }


def message_to_dict(message: fp_types.Message, my_id: int | None) -> dict:
    author_id = message.author_id
    mine = bool(my_id is not None and author_id == my_id) or bool(message.by_bot)
    return {
        "id": message.id,
        "text": message.text or "",
        "author": message.author or "",
        "authorId": author_id,
        "mine": mine,
        "type": _enum(message.type),
        "image": message.image_link,
        "imageName": message.image_name,
        "badge": message.badge,
        "byBot": bool(message.by_bot),
        "employee": bool(message.is_employee),
        "support": bool(message.is_support),
        "moderation": bool(message.is_moderation),
        "arbitration": bool(message.is_arbitration),
        "autoreply": bool(message.is_autoreply),
        "initiator": message.initiator_username,
        "chatId": message.chat_id,
    }


class FunPayClient:
    """Обёртка над :class:`FunPayAPI.Account` с одним мьютексом на всё."""

    def __init__(self, golden_key: str, user_agent: str, proxy: dict | None = None,
                 locale: str | None = None, client_name: str = "CardinalApp/1.0"):
        self._golden_key = golden_key or ""
        self._user_agent = user_agent or None
        self._proxy = proxy
        self._locale = locale
        self._client_name = client_name
        self._lock = threading.RLock()
        self._account: FunPayAPI.Account | None = None
        self._profile: dict = {}

    # ------------------------------------------------------------------ #
    #  Подключение
    # ------------------------------------------------------------------ #

    @property
    def connected(self) -> bool:
        return self._account is not None and self._account.is_initiated

    def connect(self, load_catalog: bool = False) -> dict:
        """
        (Пере)создаёт аккаунт и авторизуется.

        :param load_catalog: тянуть каталог игр — для кнопки «Подключить» он
            не нужен: первый запрос и так подтверждает ключ, а каталог на
            телефоне грузится заметно дольше и упирался в таймаут.
        :return: словарь профиля.
        """
        with self._lock:
            if not self._golden_key:
                raise ValueError("golden_key не задан — заполните его в конфиге")

            account = FunPayAPI.Account(
                self._golden_key,
                self._user_agent,
                proxy=self._proxy,
                locale=self._locale,
                client_name=self._client_name,
            )
            account.get(load_catalog=load_catalog)
            self._account = account
            self._profile = {
                "id": account.id,
                "username": account.username,
                "banned": bool(account.banned),
            }
            logger.info("Аккаунт подключён: %s", account.username)
            return dict(self._profile)

    def profile(self) -> dict:
        with self._lock:
            if not self.connected:
                return {}
            return dict(self._profile)

    def _require(self) -> FunPayAPI.Account:
        if not self.connected:
            raise fp_exceptions.AccountNotInitiatedError()
        assert self._account is not None
        return self._account

    # ------------------------------------------------------------------ #
    #  Чаты
    # ------------------------------------------------------------------ #

    def chats(self, update: bool = True) -> list[dict]:
        """Список чатов, отсортированный по ID последнего сообщения (свежие сверху)."""
        with self._lock:
            account = self._require()
            shortcuts = account.get_chats(update=update)
        result = [chat_to_dict(c) for c in shortcuts.values()]
        result.sort(key=lambda c: c["messageId"], reverse=True)
        return result

    def chat(self, chat_id: int) -> dict:
        """Один чат с историей (последние ~100 сообщений)."""
        with self._lock:
            account = self._require()
            chat = account.get_chat(chat_id, with_history=True)
            my_id = account.id
        return {
            "id": chat.id,
            "name": chat.name or f"Чат {chat.id}",
            "lookingText": chat.looking_text,
            "lookingLink": chat.looking_link,
            "messages": [message_to_dict(m, my_id) for m in (chat.messages or [])],
        }

    def send(self, chat_id: int, text: str) -> dict:
        """Отправляет сообщение и возвращает его же в том виде, в каком оно ляжет в ленту."""
        text = (text or "").strip()
        if not text:
            raise ValueError("Пустое сообщение")
        if len(text) > 4000:
            raise ValueError("Сообщение слишком длинное (макс. 4000)")

        with self._lock:
            account = self._require()
            shortcut = account.get_chat_by_id(chat_id)
            message = account.send_message(
                chat_id,
                text=text,
                chat_name=shortcut.name if shortcut else None,
                interlocutor_id=shortcut.interlocutor_id if shortcut else None,
                update_last_saved_message=True,
            )
            my_id = account.id
        return message_to_dict(message, my_id)
