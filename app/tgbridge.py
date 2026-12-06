"""
Мост Telegram <-> приложение (Android).

Кардинал на Android не запускает свой бесконечный поллинг (см. cardinal.py):
вместо него здесь один свой цикл get_updates, который

* кормит полученные апдейты в TeleBot (``process_new_updates``) — все команды
  и уведомления бота работают как обычно;
* складывает личные сообщения в очередь — их видно во вкладке «Telegram»
  мобильного приложения;
* умеет отправлять ответы тем же экземпляром бота, поэтому второй поллинг
  нигде не конфликтует (409 terminated by other getUpdates не бывает).

Модуль живёт в том же процессе, что и сервер, поэтому сервер просто берёт
текущий мост через :func:`current`.
"""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from collections import deque

logger = logging.getLogger("tgbridge")

# Сколько сообщений чата храним в памяти и на диске.
CHAT_LIMIT = 300
CHAT_FILE = os.path.join("storage", "tg_chat.json")

_current: "TGBridge | None" = None
_current_lock = threading.Lock()


class TGBridge:
    """Один поток поллинга + очередь сообщений для экрана чата."""

    def __init__(self, cardinal):
        self.cardinal = cardinal
        self.bot = cardinal.telegram.bot
        self._lock = threading.RLock()
        self._messages: deque[dict] = deque(maxlen=CHAT_LIMIT)
        self._seq = 0
        self._offset = 0
        self._chat_id: int | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.username: str | None = None
        self._load()

    # ------------------------------------------------------------------ #
    #  Жизненный цикл
    # ------------------------------------------------------------------ #

    def start(self) -> None:
        try:
            me = self.bot.get_me()
            self.username = getattr(me, "username", None)
        except Exception:  # noqa: BLE001 - без сети просто работаем молча
            logger.debug("get_me не прошёл", exc_info=True)
        self._thread = threading.Thread(target=self._loop, daemon=True, name="tg-bridge")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                updates = self.bot.get_updates(self._offset, timeout=20)
            except Exception:  # noqa: BLE001 - сеть мигнула, пробуем снова
                logger.debug("get_updates", exc_info=True)
                time.sleep(3)
                continue
            for update in updates or []:
                self._offset = update.update_id + 1
                try:
                    self._capture(update)
                    self.bot.process_new_updates([update])
                except Exception:  # noqa: BLE001
                    logger.debug("обработка апдейта", exc_info=True)

    # ------------------------------------------------------------------ #
    #  Чат
    # ------------------------------------------------------------------ #

    def _capture(self, update) -> None:
        msg = getattr(update, "message", None) or getattr(update, "edited_message", None)
        if msg is None:
            return
        chat = getattr(msg, "chat", None)
        if chat is None or getattr(chat, "type", None) != "private":
            return
        text = getattr(msg, "text", None) or getattr(msg, "caption", None) or ""
        if not text:
            return
        with self._lock:
            self._chat_id = chat.id
            self._append_locked({
                "text": str(text),
                "ts": float(getattr(msg, "date", time.time()) or time.time()),
                "out": False,
            })
            self._save_locked()

    def send(self, text: str) -> dict:
        text = (text or "").strip()
        if not text:
            raise ValueError("Сообщение пустое")
        with self._lock:
            chat_id = self._chat_id
        if not chat_id:
            raise RuntimeError("Чата ещё нет — напишите боту в Telegram один раз, "
                               "и он появится здесь")
        # parse_mode=None: пользовательский текст не должен разбираться как HTML.
        self.bot.send_message(chat_id, text, parse_mode=None)
        with self._lock:
            item = self._append_locked({"text": text, "ts": time.time(), "out": True})
            self._save_locked()
        return item

    def messages(self, since: int = 0) -> dict:
        with self._lock:
            items = [m for m in self._messages if m["seq"] > since]
            return {"items": items, "seq": self._seq}

    def info(self) -> dict:
        with self._lock:
            return {
                "enabled": True,
                "username": self.username,
                "chatId": self._chat_id,
                "alive": self._thread is not None and self._thread.is_alive(),
            }

    # ------------------------------------------------------------------ #
    #  Хранилище
    # ------------------------------------------------------------------ #

    def _append_locked(self, item: dict) -> dict:
        self._seq += 1
        entry = {"seq": self._seq, **item}
        self._messages.append(entry)
        return entry

    def _save_locked(self) -> None:
        try:
            os.makedirs(os.path.dirname(CHAT_FILE) or ".", exist_ok=True)
            with open(CHAT_FILE, "w", encoding="utf-8") as fh:
                json.dump(
                    {"seq": self._seq, "chatId": self._chat_id,
                     "messages": list(self._messages)},
                    fh, ensure_ascii=False,
                )
        except Exception:  # noqa: BLE001
            logger.debug("сохранение чата", exc_info=True)

    def _load(self) -> None:
        try:
            with open(CHAT_FILE, encoding="utf-8") as fh:
                data = json.load(fh)
            self._seq = int(data.get("seq") or 0)
            self._chat_id = data.get("chatId")
            for m in data.get("messages") or []:
                self._messages.append(m)
        except Exception:  # noqa: BLE001 - файла ещё нет
            pass


# ---------------------------------------------------------------------- #
#  Доступ для сервера
# ---------------------------------------------------------------------- #

def attach(cardinal) -> "TGBridge | None":
    """Подключает мост к только что инициализированному Кардиналу."""
    global _current
    try:
        if not cardinal.MAIN_CFG["Telegram"].getboolean("enabled"):
            return None
        if cardinal.telegram is None:
            return None
        bridge = TGBridge(cardinal)
        bridge.start()
        with _current_lock:
            _current = bridge
        logger.info("Мост Telegram запущен (bot: @%s)", bridge.username)
        return bridge
    except Exception:  # noqa: BLE001
        logger.debug("attach", exc_info=True)
        return None


def current() -> "TGBridge | None":
    with _current_lock:
        return _current


def describe() -> dict:
    """Ответ на GET /api/tg."""
    bridge = current()
    if bridge is None:
        return {"enabled": False,
                "reason": "Telegram выключен в конфиге или бот не запущен"}
    return bridge.info()
