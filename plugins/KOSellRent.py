# KOSell Rent v1.0.0 — плагин аренды аккаунтов KOSell для FunPayCardinal.
# Основа: https://github.com/dzhantdeveloper/KOSellRent-Dzhanto-FunPayCardinal
# MIT License, Copyright (c) 2026 dzhantdeveloper — см. KOSellRent-LICENSE.txt.
# Адаптация для Cardinal Mobile: на Android зависимости уже внутри APK,
# pip из плагина не вызывается (Chaquopy не умеет ставить пакеты в рантайме).
from __future__ import annotations
import difflib
import io
import math
import html as _html
import hashlib
import json
import logging
import os
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from collections import deque, Counter
from datetime import datetime, timezone, timedelta
from typing import TYPE_CHECKING


def _ensure_deps():
    # В Android-сборке requests уже в APK (Chaquopy), pip в рантайме недоступен.
    if os.environ.get("FPC_MOBILE") == "1":
        return
    try:
        import requests
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "--quiet", "requests"])


_ensure_deps()

import requests
import telebot
from telebot.types import InlineKeyboardMarkup as K, InlineKeyboardButton as B
from tg_bot import CBT
from FunPayAPI.updater.events import NewOrderEvent, NewMessageEvent
from FunPayAPI.common.enums import MessageTypes, SubCategoryTypes
from FunPayAPI.types import LotFields

if TYPE_CHECKING:
    from cardinal import Cardinal

NAME = "KOSell Rent"
VERSION = "1.0.0"
DESCRIPTION = "Форк плагина аренды Steam-аккаунтов KOSell от @Dzhanto"
CREDITS = "@Dzhanto"
UUID = "8e9270f9-66ff-4ec2-aa61-06828fae6c06"
AUTO_UPDATE = False
SETTINGS_PAGE = True

logger = logging.getLogger("FPC.kosell_rent")
LP = "[KOSellRent]"

API_BASE = "https://www.kosell.store/api/v1"
TIMEOUT = 25

PLUGIN_DIR = "storage/plugins/kosell_rent"
os.makedirs(PLUGIN_DIR, exist_ok=True)
SETTINGS_FILE = os.path.join(PLUGIN_DIR, "settings.json")
MAPPINGS_FILE = os.path.join(PLUGIN_DIR, "mappings.json")
RENTALS_FILE = os.path.join(PLUGIN_DIR, "rentals.json")
HIDDEN_FILE = os.path.join(PLUGIN_DIR, "hidden.json")
HANDLED_FILE = os.path.join(PLUGIN_DIR, "handled_orders.json")
STATS_FILE = os.path.join(PLUGIN_DIR, "stats.json")

ORDER_URL = "https://funpay.com/orders/{order_id}/"

_DIV = "━━━━━━━━━━━━━━"

DEFAULT_TEXTS = {
    "text_delivery": (
        "🎮 Аккаунт выдан · {game}\n"
        f"{_DIV}\n"
        "👤 Логин: {login}\n"
        "🔑 Пароль: {password}\n"
        "⏳ Срок аренды: {hours} ч.\n"
        "🕒 Действует до: {expires}\n"
        f"{_DIV}\n\n"
        "🔐 Steam Guard код: !код {login}\n"
        "Приятной игры! 🎉\n"
        f"{_DIV}"
    ),
    "text_extension": (
        "🔄 Аренда продлена\n"
        f"{_DIV}\n"
        "🎮 Игра: {game}\n"
        "👤 Логин: {login}\n"
        "➕ Добавлено: {hours} ч.\n"
        "🕒 Новое окончание: {expires}\n"
        f"{_DIV}"
    ),
    "text_friend_activated": (
        "🤝 Режим «Для друга» включён\n"
        f"{_DIV}\n"
        "⏱ Действует: {minutes} мин.\n"
        f"{_DIV}\n\n"
        "Оплатите лот ещё раз — бот выдаст новый отдельный аккаунт, а не продлит текущий.\n"
        f"{_DIV}"
    ),
    "text_friend_already": (
        "🤝 Режим «Для друга» уже активен\n"
        f"{_DIV}\n\n"
        "Оплатите лот — бот выдаст новый отдельный аккаунт.\n"
        f"{_DIV}"
    ),
    "text_code": (
        "🔐 Steam Guard код\n"
        f"{_DIV}\n"
        "👤 Логин: {login}\n"
        "🔢 Код: {code}\n"
        "⏳ Действует: ~{ttl} сек.\n"
        f"{_DIV}"
    ),
    "text_code_ask_login": (
        "👥 У вас несколько аккаунтов\n"
        f"{_DIV}\n"
        "{logins}\n"
        f"{_DIV}\n\n"
        "Укажите нужный логин: !код логин"
    ),
    "text_code_not_found": (
        "❌ Активный аккаунт не найден\n"
        f"{_DIV}\n\n"
        "Если вы только что оплатили заказ — подождите минуту и повторите команду.\n"
        f"{_DIV}"
    ),
    "text_ask_which_account": (
        "👥 Несколько аккаунтов · {game}\n"
        f"{_DIV}\n"
        "{logins}\n"
        f"{_DIV}\n\n"
        "Какой продлить? Напишите: !прод логин"
    ),
    "text_extend_applied": (
        "✅ Продление применено\n"
        f"{_DIV}\n"
        "👤 Логин: {login}\n"
        "➕ Добавлено: {hours} ч.\n"
        "🕒 До: {expires}\n"
        f"{_DIV}"
    ),
    "text_extend_no_pending": (
        "ℹ️ Нет ожидающих продлений\n"
        f"{_DIV}\n\n"
        "Сначала купите лот, затем отправьте: !прод логин\n"
        f"{_DIV}"
    ),
    "text_review_bonus": (
        "🎉 Спасибо за отзыв!\n"
        f"{_DIV}\n"
        "🎁 Бонус: +{hours} ч. аренды\n"
        "🕒 До: {expires}\n"
        f"{_DIV}"
    ),
    "text_partial": (
        "⚠️ Выдача выполнена частично\n"
        f"{_DIV}\n"
        "✅ Выдано: {delivered} из {ordered}\n"
        f"{_DIV}\n\n"
        "Остальные аккаунты временно недоступны — продавец уведомлён и довыдаст их в ближайшее время.\n"
        f"{_DIV}"
    ),
    "text_problem": (
        "🔴 Что-то пошло не так\n"
        f"{_DIV}\n\n"
        "Автоматическая обработка заказа не удалась. Продавец уже уведомлён и скоро вам поможет. Спасибо за ожидание!\n"
        f"{_DIV}"
    ),
    "text_rental_ended": (
        "⌛️ Аренда завершена\n"
        f"{_DIV}\n"
        "🎮 Игра: {game}\n"
        f"{_DIV}\n\n"
        "Спасибо, что выбрали нас! Если всё понравилось — оставьте, пожалуйста, отзыв 💚 "
        "Это помогает держать низкие цены. Ждём снова!\n"
        f"{_DIV}"
    ),
    "text_password_pending": (
        "🎮 Аккаунт выдан · {game}\n"
        f"{_DIV}\n"
        "👤 Логин: {login}\n"
        "⏳ Срок аренды: {hours} ч.\n"
        f"{_DIV}\n\n"
        "🔐 Пароль ещё готовится — как только он будет получен, бот сразу пришлёт его сюда. "
        "Продавец уже уведомлён.\n"
        f"{_DIV}"
    ),
}

_OLD_DEFAULT_TEXTS_1_1_29 = {
    "text_delivery": (
        "🎮 Ваш арендованный аккаунт ({game}):\n\n"
        "👤 Логин: {login}\n"
        "🔑 Пароль: {password}\n\n"
        "⏳ Аренда на {hours} ч.\n"
        "🕒 Действует до: {expires}\n\n"
        "🔐 Steam Guard код: напишите команду !код {login}\n"
        "Приятной игры!"
    ),
    "text_extension": (
        "✅ Аренда аккаунта {login} ({game}) продлена на {hours} ч.\n"
        "🕒 Новое время окончания: {expires}"
    ),
    "text_friend_activated": (
        "✅ Режим «Для друга» активен {minutes} мин.\n"
        "Оплатите лот ещё раз — бот выдаст новый отдельный аккаунт, а не продлит текущий."
    ),
    "text_friend_already": "✅ Режим «Для друга» уже активен.",
    "text_code": "🔐 Steam Guard код для {login}: {code}\nДействует ~{ttl} сек.",
    "text_code_ask_login": (
        "У вас несколько аккаунтов. Укажите логин: !код логин\n{logins}"
    ),
    "text_code_not_found": "❌ Активный аккаунт не найден. Если только что оплатили — подождите минуту.",
    "text_ask_which_account": (
        "У вас несколько аккаунтов для {game}. Какой продлить?\n"
        "Напишите: !прод логин\n{logins}"
    ),
    "text_extend_applied": "✅ Продление применено для {login} на {hours} ч.\n🕒 До: {expires}",
    "text_extend_no_pending": "Нет ожидающих продлений. Купите лот, затем используйте !прод логин.",
    "text_review_bonus": "🎉 Спасибо за отзыв! Аккаунт продлён на {hours} ч.\n🕒 До: {expires}",
    "text_partial": (
        "✅ Выдано аккаунтов: {delivered} из {ordered}.\n"
        "Остальные временно недоступны — продавец уведомлён и довыдаст их в ближайшее время."
    ),
    "text_problem": (
        "⚠️ Что-то пошло не так с автоматической выдачей. "
        "Продавец уже уведомлён и скоро вам поможет. Спасибо за ожидание!"
    ),
    "text_rental_ended": (
        "⌛️ Аренда аккаунта ({game}) завершена. Спасибо, что выбрали нас!\n\n"
        "Если всё понравилось — оставьте, пожалуйста, отзыв 💚 Это очень помогает нам "
        "держать низкие цены и радовать вас. Ждём снова!"
    ),
}

DEFAULT_SETTINGS = {
    "enabled": True,
    "api_key": "",
    "currency": "RUB",
    "auto_hide_no_stock": True,
    "stock_check_sec": 900,
    "fp_fee_percent": 0,
    "usd_rub_rate": 0,
    "auto_hide_zero_balance": False,
    "auto_refund": False,
    "review_bonus_enabled": False,
    "notify_sales": False,
    "friend_minutes": 10,
    "review_bonus_hours": 3,
    "review_bonus_min_stars": 5,
    "balance_threshold": 0,
    "notify_rental_end": True,
    "tz_offset_hours": 3,
    "poll_sec": 60,
    "extend_cooldown": 30,
    "texts": {},
    "map_url": "https://www.kosell.store/downloads/kosell_funpay_map.json",
    "ac_usd_rub": 95.0,
    "ac_subcat_cap": 15,
    "ac_min_price": 1,
    "ac_allow_sub_rub": False,
    "loss_fix_pct": 5,
    "min_price_migrated": False,
    "ac_template": None,
}

MAP_FILE = os.path.join(PLUGIN_DIR, "funpay_map.json")
MISC_GAMES_FILE = os.path.join(PLUGIN_DIR, "misc_funpay_games.json")
NAME_OVERRIDES_FILE = os.path.join(PLUGIN_DIR, "name_overrides.json")
MAP_URLS = [
    "https://www.kosell.store/downloads/kosell_funpay_map.json",
    "https://kosell.store/downloads/kosell_funpay_map.json",
    "https://ru.kosell.store/downloads/kosell_funpay_map.json",
]
PH_TIME, PH_GAME = "KOSTIME", "KOSGAME"
KOSELL_MIN_HOURS = 1
UPDATE_URLS = [
    "https://www.kosell.store/downloads/KOSellRent.py",
    "https://kosell.store/downloads/KOSellRent.py",
]
PLUGIN_INFO_URLS = [
    "https://www.kosell.store/api/plugin/info",
    "https://kosell.store/api/plugin/info",
    "https://ru.kosell.store/api/plugin/info",
]
UPDATE_CHECK_SEC = 1800
SELF_PATH = os.path.abspath(__file__)
SELF_UPDATE_URL = (
    "https://raw.githubusercontent.com/kirilltitov777z-dotcom/FunPayCardinal/"
    "main/plugins/KOSellRent.py"
)
UPDATE_PENDING_FILE = os.path.join(PLUGIN_DIR, "update_pending.json")
AC_DEBUG = False
AC_CREATE_DELAY = 2.5
AC_DELETE_DELAY = 0.4
FP_LIMITS_HINT = (
    "Лимиты FunPay: краткое описание EN — до ~70 символов; "
    "на подкатегорию обычно ~8–10 лотов (зависит от аккаунта). "
    "Дублирующие лоты в одном разделе запрещены."
)
DURATION_PRESETS = {
    "short": [3, 10, 24],
    "standard": [3, 24, 72, 168],
    "full": [3, 24, 72, 168, 360, 720],
}

SETTINGS: dict = {}
MAPPINGS: list = []
RENTALS: dict = {}
HIDDEN: dict = {}
HANDLED: list = []

cardinal_instance: "Cardinal | None" = None
tg = None
bot: "telebot.TeleBot | None" = None

_lock = threading.Lock()
STATS: dict = {"events": []}
_stats_lock = threading.Lock()
_poll_stop = threading.Event()
_poll_thread: "threading.Thread | None" = None

_friend: dict = {}
_pending_ext: dict = {}
_ext_last: dict = {}
_processed_msgs: set = set()
_processed_review: set = set()
_admin_alert_dedup: dict = {}
_balance_alerted = {"low": False}

_map_cache: dict = {"data": None, "ts": 0}
_misc_cache: dict = {}
_ac_wizard: dict = {}
_ac_plan: dict = {}
_ac_running: dict = {"on": False}
_ac_lock = threading.Lock()
_update_state: dict = {"pending_restart": False, "latest": None}


def _ac_begin(title: str) -> bool:
    with _ac_lock:
        if _ac_running.get("on"):
            return False
        _ac_running.clear()
        _ac_running.update({"on": True, "title": title, "done": 0, "total": 0,
                            "created": 0, "skipped": 0, "failed": 0, "started": None})
        return True
_products_cache: dict = {"data": None, "ts": 0, "err": False}
_pub_lots_cache: dict = {}
_price_cache: dict = {}
_node_form_cache: dict = {}
AC_CACHE_TTL = 900


def _load_json(path, default):
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return default


def _save_json(path, data):
    try:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
    except Exception as e:
        logger.error(f"{LP} save {path} failed: {e}")


def load_all():
    global SETTINGS, MAPPINGS, RENTALS, HIDDEN, HANDLED, STATS
    SETTINGS = {**DEFAULT_SETTINGS, **_load_json(SETTINGS_FILE, {})}
    saved_texts = dict(SETTINGS.get("texts") or {})
    for _k, _v in list(saved_texts.items()):
        if _v == _OLD_DEFAULT_TEXTS_1_1_29.get(_k):
            saved_texts.pop(_k, None)
        elif isinstance(_v, str) and _v.endswith("\nKOSell Rent"):
            saved_texts[_k] = _v[:-len("\nKOSell Rent")]
    SETTINGS["texts"] = {**DEFAULT_TEXTS, **saved_texts}
    if not SETTINGS.get("min_price_migrated"):
        try:
            if float(SETTINGS.get("ac_min_price") or 0) == 15.0:
                SETTINGS["ac_min_price"] = 1
                _t = SETTINGS.get("ac_template")
                if isinstance(_t, dict):
                    _t["min_price"] = 1
                logger.info(f"{LP} Мин. цена лота 15₽ (старое значение по умолчанию) заменена на 1₽")
        except Exception:
            pass
        SETTINGS["min_price_migrated"] = True
        _save_json(SETTINGS_FILE, SETTINGS)
    mp = _load_json(MAPPINGS_FILE, [])
    MAPPINGS = mp if isinstance(mp, list) else []
    RENTALS = _load_json(RENTALS_FILE, {})
    HIDDEN = _load_json(HIDDEN_FILE, {})
    st = _load_json(STATS_FILE, {"events": []})
    STATS = st if isinstance(st, dict) and isinstance(st.get("events"), list) else {"events": []}
    h = _load_json(HANDLED_FILE, [])
    HANDLED = h if isinstance(h, list) else []
    known = {str(m.get("lot_id")) for m in MAPPINGS if m.get("lot_id")}
    orphans = [lid for lid in HIDDEN if lid not in known]
    if orphans:
        for lid in orphans:
            HIDDEN.pop(lid, None)
        save_hidden()
        logger.info(f"{LP} Очищено осиротевших скрытых лотов: {len(orphans)}")
    logger.info(f"{LP} Loaded: mappings={len(MAPPINGS)}, rentals_buyers={len(RENTALS)}")


def save_settings():
    _save_json(SETTINGS_FILE, SETTINGS)


def save_mappings():
    _save_json(MAPPINGS_FILE, MAPPINGS)


def save_rentals():
    _save_json(RENTALS_FILE, RENTALS)


def save_hidden():
    _save_json(HIDDEN_FILE, HIDDEN)


def save_handled():
    _save_json(HANDLED_FILE, HANDLED[-500:])


class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def get_text(key: str) -> str:
    return (SETTINGS.get("texts") or {}).get(key) or DEFAULT_TEXTS.get(key, "")


def fmt(key: str, **kwargs) -> str:
    try:
        return get_text(key).format_map(_SafeDict(**kwargs))
    except Exception:
        return get_text(key)


def _parse_iso(value) -> float:
    if not value:
        return 0.0
    try:
        s = str(value).replace("Z", "+00:00")
        return datetime.fromisoformat(s).timestamp()
    except Exception:
        return 0.0


def _tz_label(offset: int) -> str:
    if offset == 3:
        return "МСК"
    if offset == 0:
        return "UTC"
    return f"UTC{'+' if offset >= 0 else ''}{offset}"


def _fmt_expires(value) -> str:
    ts = _parse_iso(value)
    if not ts:
        return str(value or "—")
    try:
        offset = int(SETTINGS.get("tz_offset_hours", 3) or 0)
    except Exception:
        offset = 3
    try:
        tz = timezone(timedelta(hours=offset))
        return datetime.fromtimestamp(ts, tz=tz).strftime("%d.%m.%Y %H:%M ") + _tz_label(offset)
    except Exception:
        return str(value)


class KOSellAPI:
    def __init__(self, api_key: str):
        self.key = api_key
        self.s = requests.Session()
        self.s.headers.update({
            "X-API-Key": api_key,
            "Accept": "application/json",
            "Content-Type": "application/json",
        })
        self._calls = deque()

    def _throttle(self):
        now = time.time()
        while self._calls and now - self._calls[0] > 60:
            self._calls.popleft()
        if len(self._calls) >= 58:
            wait = 60 - (now - self._calls[0]) + 0.5
            if wait > 0:
                logger.warning(f"{LP} [API] self-throttle, wait {wait:.1f}s")
                time.sleep(wait)
        self._calls.append(time.time())

    def _req(self, method, path, **kwargs):
        kwargs.setdefault("timeout", TIMEOUT)
        retry_net = kwargs.pop("retry_net", True)
        url = f"{API_BASE}{path}"
        for attempt in range(3):
            self._throttle()
            try:
                r = self.s.request(method, url, **kwargs)
            except requests.RequestException as e:
                logger.warning(f"{LP} [API] {method} {path} net error (try {attempt+1}): {e}")
                if attempt == 2 or not retry_net:
                    return None
                time.sleep(2)
                continue
            if r.status_code == 429:
                wait = int(r.headers.get("Retry-After", "5") or 5)
                logger.warning(f"{LP} [API] 429 on {path}, wait {wait}s")
                time.sleep(wait)
                continue
            return r
        return None

    @staticmethod
    def _err_code(r) -> str:
        if r is None:
            return "connection_error"
        try:
            j = r.json()
            if isinstance(j, dict):
                return str(j.get("error") or j.get("detail") or f"http_{r.status_code}")
        except Exception:
            pass
        return f"http_{r.status_code}"

    def balance(self):
        r = self._req("GET", "/account/balance")
        if r is not None and r.status_code == 200:
            try:
                return r.json()
            except Exception:
                return None
        return None

    def products(self, search: "str | None" = None, currency: str = "RUB"):
        path = f"/rental/products?currency={requests.utils.quote(currency)}"
        if search:
            path += f"&search={requests.utils.quote(search)}"
        r = self._req("GET", path)
        if r is not None and r.status_code == 200:
            try:
                data = r.json()
                return data if isinstance(data, list) else []
            except Exception:
                return None
        return None

    def calculate_price(self, product_id: int, hours: int):
        body = {"product_id": int(product_id), "hours": int(hours)}
        r = self._req("POST", "/rental/calculate-price", json=body)
        if r is not None and r.status_code == 200:
            try:
                return r.json()
            except Exception:
                return None
        return None

    def rent(self, product_id: int, hours: int, currency: str):
        body = {"product_id": int(product_id), "duration_hours": int(hours), "currency": currency}
        r = self._req("POST", "/rental/rent", json=body, retry_net=False)
        if r is not None and r.status_code in (200, 201):
            try:
                return r.json(), None
            except Exception:
                return None, "bad_response"
        return None, self._err_code(r)

    def credentials(self, uid: str):
        r = self._req("GET", f"/rental/{uid}/credentials")
        if r is not None and r.status_code == 200:
            try:
                return r.json()
            except Exception:
                return None
        return None

    def code(self, uid: str):
        r = self._req("GET", f"/rental/{uid}/code")
        if r is not None and r.status_code == 200:
            try:
                return r.json()
            except Exception:
                return None
        return None

    def extend(self, uid: str, hours: int, currency: str):
        body = {"hours": int(hours), "currency": currency}
        r = self._req("POST", f"/rental/{uid}/extend", json=body, retry_net=False)
        if r is not None and r.status_code in (200, 201):
            try:
                return r.json(), None
            except Exception:
                return None, "bad_response"
        return None, self._err_code(r)

    def terminate(self, uid: str):
        r = self._req("POST", f"/rental/{uid}/terminate")
        if r is not None and r.status_code in (200, 201):
            try:
                return r.json(), None
            except Exception:
                return {}, None
        return None, self._err_code(r)

    def active(self):
        r = self._req("GET", "/rental/active")
        if r is not None and r.status_code == 200:
            try:
                data = r.json()
                return data if isinstance(data, list) else []
            except Exception:
                return None
        return None


def _sanitize_key(raw: str) -> str:
    s = (raw or "").strip()
    if len(s) >= 2 and s[0] in "\"'`" and s[-1] == s[0]:
        s = s[1:-1].strip()
    return "".join(ch for ch in s if ch.isprintable() and not ch.isspace())


def _get_api() -> "KOSellAPI | None":
    key = _sanitize_key(SETTINGS.get("api_key", ""))
    if not key:
        return None
    return KOSellAPI(key)


def _dbg(msg: str):
    if SETTINGS.get("ac_debug"):
        logger.info(f"{LP} [AC-DEBUG] {msg}")


def _products(api: "KOSellAPI | None", force: bool = False):
    if api is None:
        return None
    now = time.time()
    if (not force and _products_cache["data"] is not None
            and now - _products_cache["ts"] < AC_CACHE_TTL):
        return _products_cache["data"]
    data = api.products()
    if data is None:
        _products_cache["err"] = True
        _dbg("products(): ошибка API (None) — отдаю прошлый кэш если есть")
        return _products_cache["data"] if _products_cache["data"] is not None else None
    _products_cache.update({"data": data, "ts": now, "err": False})
    _dbg(f"products(): загружено {len(data)} товаров, кэш на {AC_CACHE_TTL//60} мин")
    return data


def _bar(done: int, total: int, width: int = 14) -> str:
    total = max(1, total)
    frac = min(1.0, done / total)
    fill = int(round(frac * width))
    return f"{'█' * fill}{'░' * (width - fill)} {int(frac * 100)}% ({done}/{total})"


def _send(chat_id, text: str):
    if cardinal_instance and chat_id and text:
        try:
            cardinal_instance.send_message(chat_id, text, watermark=False)
        except Exception as e:
            logger.error(f"{LP} send to {chat_id} failed: {e}")


def notify_buyer_problem(chat_id):
    _send(chat_id, get_text("text_problem"))


def _admins():
    if cardinal_instance and cardinal_instance.telegram:
        return list(cardinal_instance.telegram.authorized_users)
    return []


_CUR_SYM = {"RUB": "₽", "USD": "$", "EUR": "€"}


def _fmt_amount(value, cur="RUB") -> str:
    try:
        x = round(float(value) + 1e-9, 2)
    except Exception:
        return str(value)
    s = (f"{x:,.0f}" if x == int(x) else f"{x:,.2f}").replace(",", " ")
    return f"{s} {_CUR_SYM.get(str(cur or 'RUB').upper(), cur)}"


def _card_text(icon: str, title: str, rows, note: str = "") -> str:
    out = [f"{icon} <b>{_html.escape(title)}</b>", ""]
    for ico, label, value, style in rows:
        if value is None or value == "":
            continue
        v = _html.escape(str(value))
        if style == "code":
            v = f"<code>{v}</code>"
        elif style == "b":
            v = f"<b>{v}</b>"
        out.append(f"{ico} {label}: {v}" if label else f"{ico} {v}")
    if note:
        out.append("")
        out.append(f"<i>{_html.escape(note)}</i>")
    out.append("")
    out.append("<i>KOSell Rent</i>")
    return "\n".join(out)


def _admin_broadcast(text: str, kb=None):
    if not bot:
        return
    for admin_id in _admins():
        try:
            bot.send_message(admin_id, text, parse_mode="HTML", reply_markup=kb)
        except Exception:
            pass


def notify_admins_card(icon: str, title: str, rows, order_id=None, note: str = ""):
    kb = None
    if order_id:
        kb = K()
        kb.add(B("🔗 Открыть заказ", url=ORDER_URL.format(order_id=order_id)))
    _admin_broadcast(_card_text(icon, title, rows, note), kb)


def notify_admins(reason: str, order=None, raw: str = "", extra: str = "", dedup_key: "str | None" = None):
    if dedup_key:
        last = _admin_alert_dedup.get(dedup_key, 0)
        if time.time() - last < 60:
            return
        _admin_alert_dedup[dedup_key] = time.time()

    lines = ["⚠️ <b>Требуется внимание</b>", "", f"<blockquote>{_html.escape(reason)}</blockquote>", ""]
    kb = None
    if order is not None:
        oid = getattr(order, "id", "?")
        buyer = getattr(order, "buyer_username", "?")
        lines.append(f"👤 Покупатель: <b>{_html.escape(str(buyer))}</b>")
        lines.append(f"🧾 Заказ: <code>{_html.escape(str(oid))}</code>")
        desc = getattr(order, "description", "") or ""
        if desc:
            lines.append(f"🎮 Лот: {_html.escape(desc[:80])}")
        kb = K()
        kb.add(B("🔗 Открыть заказ", url=ORDER_URL.format(order_id=oid)))
    if extra:
        lines.append(f"ℹ️ {_html.escape(extra)}")
    if raw:
        lines.append(f"<code>{_html.escape(raw[:200])}</code>")
    lines.append("")
    lines.append("<i>KOSell Rent</i>")
    _admin_broadcast("\n".join(lines), kb)


def notify_admins_info(text: str):
    _admin_broadcast(f"{LP} {text}")


def _money_rows(order, cost_rub):
    rows = []
    try:
        rev = float(getattr(order, "price", 0) or 0)
    except Exception:
        rev = 0.0
    cur = _cur_code(getattr(order, "currency", None)) or "RUB"
    if rev:
        rows.append(("💳", "Оплата", _fmt_amount(rev, cur), "b"))
    if cost_rub is not None:
        rows.append(("🏷", "Расход KOSell", _fmt_amount(cost_rub, "RUB"), ""))
        if rev and cur == "RUB":
            profit = rev - cost_rub
            rows.append(("📈", "Прибыль", f"{'+' if profit >= 0 else '−'}{_fmt_amount(abs(profit), 'RUB')}", "b"))
    return rows


_HUMAN_ERR = {
    "no_stock": "Нет свободных аккаунтов на KOSell",
    "insufficient_balance": "Недостаточно средств на балансе KOSell",
    "invalid_api_key": "Неверный API ключ KOSell",
    "account_disabled": "Аккаунт KOSell отключён",
    "rate_limited": "Превышен лимит запросов KOSell",
    "not_found": "Товар/аренда не найдены на KOSell",
    "connection_error": "Нет связи с KOSell",
}


def _human_err(code: str) -> str:
    return _HUMAN_ERR.get(code, f"Ошибка KOSell: {code}")


def _duration_in_desc(hours: int, desc_l: str) -> bool:
    if not desc_l or not hours:
        return False
    for lang in ("ru", "en"):
        t = _format_kostime(int(hours), lang).strip().lower()
        if t and t in desc_l:
            return True
    return False


MATCH_MIN_SIMILARITY = 0.6


def _norm_text(s) -> str:
    return re.sub(r"\s+", " ", (s or "").strip().lower())


def _strip_tag(s) -> str:
    return _norm_text(_TAG_RE.sub(" ", s or ""))


def _similarity(a: str, b: str) -> float:
    if not a or not b:
        return 0.0
    return difflib.SequenceMatcher(None, a, b).ratio()


def _fetch_full_order(cardinal, order):
    for attempt in range(3):
        try:
            full = cardinal.account.get_order(order.id)
            if full:
                return full
        except Exception as e:
            logger.warning(f"{LP} order {getattr(order, 'id', '?')}: get_order не удался "
                           f"(попытка {attempt + 1}/3): {e}")
        time.sleep(2 * (attempt + 1))
    return None


def _order_info(order, full, lot_id=None) -> dict:
    short = (getattr(full, "short_description", None) or getattr(order, "description", None) or "")
    fulld = getattr(full, "full_description", None) or ""
    subcat = (getattr(getattr(full, "subcategory", None), "id", None)
              or getattr(getattr(order, "subcategory", None), "id", None))
    if not lot_id:
        for obj in (full, order):
            lid = getattr(obj, "lot_id", None)
            if lid:
                lot_id = lid
                break
            m = re.search(r"/(?:lots|chips)/offer\?id=(\d+)", getattr(obj, "html", "") or "")
            if m:
                lot_id = m.group(1)
                break
    blob = "\n".join(x for x in (short, fulld, getattr(order, "description", "") or "") if x)
    return {"short": short, "full": fulld, "subcat": subcat, "lot_id": lot_id, "blob": blob}


def _match_mapping(info: dict) -> "dict | None":
    lot_id = info.get("lot_id")
    subcat = info.get("subcat")
    short_l = (info.get("short") or "").lower()
    desc_l = (info.get("blob") or "").lower()

    exact = None
    if lot_id:
        for m in MAPPINGS:
            if m.get("lot_id") and str(m["lot_id"]) == str(lot_id):
                exact = m
                break

    cands = []
    for m in MAPPINGS:
        kw = (m.get("title_keyword") or "").strip().lower()
        sc = m.get("subcategory_id")
        if sc and subcat and str(sc) != str(subcat):
            continue
        if kw:
            if kw in desc_l:
                cands.append(m)
        elif sc and subcat and str(sc) == str(subcat):
            cands.append(m)

    pool = cands or MAPPINGS

    def _by_dur(text_l):
        return [m for m in pool if _duration_in_desc(int(m.get("hours") or 0), text_l)
                and (not (m.get("title_keyword") or "").strip()
                     or (m.get("title_keyword") or "").strip().lower() in desc_l)]

    dur_cands = _by_dur(short_l) or _by_dur(desc_l)

    if exact and (not desc_l or _duration_in_desc(int(exact.get("hours") or 0), desc_l)):
        return exact
    if dur_cands:
        if exact and exact in dur_cands:
            return exact
        if len(dur_cands) == 1:
            _dbg(f"_match_mapping: матч по длительности -> hours={dur_cands[0].get('hours')} "
                 f"{dur_cands[0].get('product_name')}")
            return dur_cands[0]
    if exact:
        return exact

    o_short = _strip_tag(info.get("short"))
    o_full = _strip_tag(info.get("full"))
    if subcat is not None and (o_short or o_full):
        same = [m for m in MAPPINGS
                if str(m.get("subcategory_id") or "") == str(subcat)
                and (m.get("fp_short") or m.get("fp_full"))]
        eq = []
        for m in same:
            e_s, e_f = _strip_tag(m.get("fp_short")), _strip_tag(m.get("fp_full"))
            if (o_short and e_s and o_short == e_s) or (o_full and e_f and o_full == e_f):
                eq.append(m)
        if len(eq) == 1:
            _dbg(f"_match_mapping: точное совпадение текста лота -> {eq[0].get('product_name')}")
            return eq[0]
        if len(eq) > 1:
            logger.warning(f"{LP} несколько лотов с одинаковым текстом — не могу выбрать, пропуск")
            return None
        best, best_score, ties = None, 0.0, 0
        for m in same:
            e_s, e_f = _strip_tag(m.get("fp_short")), _strip_tag(m.get("fp_full"))
            sim = max(_similarity(o_short, e_s) if o_short and e_s else 0.0,
                      _similarity(o_full, e_f) if o_full and e_f else 0.0)
            if sim > best_score:
                best, best_score, ties = m, sim, 1
            elif sim == best_score and sim > 0:
                ties += 1
        if best and best_score >= MATCH_MIN_SIMILARITY and ties == 1:
            _dbg(f"_match_mapping: похожесть {best_score:.2f} -> {best.get('product_name')}")
            return best

    if len(cands) == 1:
        return cands[0]
    if len(cands) > 1:
        logger.warning(f"{LP} order: неоднозначная привязка (игра найдена, длительность не распознана), "
                       f"пропуск во избежание неверной выдачи")
    return None


_TAG_RE = re.compile(r"rent\s*[:：]\s*([A-Za-z0-9]{5})(?![A-Za-z0-9])", re.IGNORECASE)
_TAG_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def _gen_tag() -> str:
    used = {str(m.get("tag") or "").upper() for m in MAPPINGS}
    while True:
        tag = "".join(random.choices(_TAG_ALPHABET, k=5))
        if tag not in used:
            return tag


def _write_tag_to_lot(lot_id, tag: str):
    if not cardinal_instance:
        return False, "Cardinal недоступен"
    try:
        lf = cardinal_instance.account.get_lot_fields(int(lot_id))
    except Exception as e:
        return False, f"не удалось получить лот: {e}"
    if not lf:
        return False, "лот не найден"
    line = f"rent: {tag}"
    has_rx = re.compile(r"rent:\s*" + re.escape(tag) + r"(?![A-Za-z0-9])", re.IGNORECASE)

    def _with_tag(desc):
        desc = desc or ""
        if has_rx.search(desc):
            return desc
        return f"{desc.rstrip()}\n{line}" if desc.strip() else line

    ru = getattr(lf, "description_ru", None) or ""
    en = getattr(lf, "description_en", None) or ""
    if not ru.strip() and not en.strip():
        lf.description_ru = line
    else:
        if ru.strip():
            lf.description_ru = _with_tag(ru)
        if en.strip():
            lf.description_en = _with_tag(en)
    try:
        cardinal_instance.account.save_lot(lf)
    except Exception as e:
        return False, f"ошибка записи: {e}"
    return True, ""


def _match_by_tag(blob: str) -> "dict | None":
    tags = {str(m.get("tag") or "").upper(): m for m in MAPPINGS if m.get("tag")}
    if not tags or not blob:
        return None
    found = []
    for mm in _TAG_RE.finditer(blob):
        t = mm.group(1).upper()
        if t in tags and t not in found:
            found.append(t)
    if len(found) == 1:
        m = tags[found[0]]
        _dbg(f"_match_by_tag: метка rent: {found[0]} -> {m.get('product_name')} {m.get('hours')}ч")
        return m
    if len(found) > 1:
        logger.warning(f"{LP} в заказе несколько меток rent: {found} — однозначно определить лот нельзя")
    return None


def _store_lot_texts(m: dict) -> bool:
    if not cardinal_instance or not m.get("lot_id"):
        return False
    try:
        lf = cardinal_instance.account.get_lot_fields(int(m["lot_id"]))
    except Exception as e:
        logger.debug(f"{LP} не удалось получить тексты лота {m.get('lot_id')}: {e}")
        return False
    if not lf:
        return False
    short = (getattr(lf, "title_ru", None) or getattr(lf, "title_en", None) or "").strip()
    full = (getattr(lf, "description_ru", None) or getattr(lf, "description_en", None) or "").strip()
    if short:
        m["fp_short"] = short
    if full:
        m["fp_full"] = full
    return bool(short or full)


def _backfill_lot_texts():
    try:
        todo = [m for m in MAPPINGS if m.get("lot_id") and not (m.get("fp_short") or m.get("fp_full"))]
        if not todo:
            return
        done = 0
        for m in todo:
            if _store_lot_texts(m):
                done += 1
            time.sleep(1.5)
        if done:
            save_mappings()
        logger.info(f"{LP} Сохранены тексты лотов для привязок: {done}/{len(todo)}")
    except Exception as e:
        logger.error(f"{LP} backfill lot texts error: {e}")


def _buyer_key(chat_id) -> str:
    return str(chat_id)


def _now() -> float:
    return time.time()


def _active_rentals(buyer_key: str) -> list:
    out = []
    for r in RENTALS.get(buyer_key, []):
        if r.get("refunded"):
            continue
        exp = r.get("expires_ts", 0)
        if not exp or exp > _now() - 60:
            out.append(r)
    return out


def _add_rental(buyer_key, rec: dict):
    RENTALS.setdefault(buyer_key, []).append(rec)
    save_rentals()


def _cleanup_rentals():
    changed = False
    for bk in list(RENTALS.keys()):
        kept = [r for r in RENTALS[bk] if (r.get("expires_ts", 0) or 0) > _now() - 3600]
        if len(kept) != len(RENTALS[bk]):
            RENTALS[bk] = kept
            changed = True
        if not kept:
            del RENTALS[bk]
            changed = True
    if changed:
        save_rentals()


def _friend_active(buyer_key: str) -> bool:
    ts = _friend.get(buyer_key)
    if not ts:
        return False
    if _now() - ts > SETTINGS.get("friend_minutes", 10) * 60:
        _friend.pop(buyer_key, None)
        return False
    return True


def _friend_set(buyer_key: str):
    _friend[buyer_key] = _now()


def _friend_clear(buyer_key: str):
    _friend.pop(buyer_key, None)


def _maybe_refund(order):
    if not SETTINGS.get("auto_refund"):
        return False
    oid = getattr(order, "id", None)
    if not oid or not cardinal_instance:
        return False
    try:
        cardinal_instance.account.refund(oid)
        notify_admins_card("💸", "Выполнен авто-возврат", [("🧾", "Заказ", oid, "code")], order_id=oid)
        return True
    except Exception as e:
        notify_admins(f"Не удалось сделать авто-возврат: {e}", order=order, dedup_key=f"refund:{oid}")
        return False


def _cur_code(cur) -> str:
    if cur is None:
        return ""
    name = getattr(cur, "name", None)
    if isinstance(name, str) and name.upper() in ("RUB", "USD", "EUR"):
        return name.upper()
    t = str(cur).strip()
    return {"₽": "RUB", "$": "USD", "€": "EUR"}.get(t, t.upper())


def _stat_cost_rub(api, product_id, hours):
    if api is None or not product_id or not hours:
        return None
    prod = {"id": int(product_id)}
    try:
        for p in (_products(api) or []):
            if int(p.get("id") or 0) == int(product_id):
                prod = p
                break
        rub = _kosell_cost_rub(api, prod, int(hours))
    except Exception as ex:
        logger.debug(f"{LP} stats: рублёвая цена не получена: {ex}")
        return None
    return float(rub) if rub and rub > 0 else None


def _stat_add(kind: str, order, game, hours, data, req_cur, api=None, product_id=None):
    try:
        cost = 0.0
        cost_cur = str(req_cur or "RUB").upper()
        if isinstance(data, dict):
            try:
                pp = data.get("price_paid")
                cost = float(pp) if pp is not None else 0.0
            except Exception:
                cost = 0.0
            cc = data.get("currency_used") or data.get("currency") or data.get("используемая_валюта") or data.get("валюта")
            if cc:
                cost_cur = str(cc).upper()
            if not cost and cost_cur == "RUB" and data.get("price_rub"):
                try:
                    cost = float(data["price_rub"])
                except Exception:
                    pass
        cost_rub = _stat_cost_rub(api, product_id, hours)
        cost_src = "calc"
        if cost_rub is None:
            cost_src = "paid"
            if cost_cur == "RUB":
                cost_rub = cost
        logger.info(f"{LP} stats[{kind}]: price_paid={cost} {cost_cur}, расход в рублях="
                    f"{cost_rub if cost_rub is not None else 'будет пересчитан по курсу'} ({cost_src})")
        oid = str(getattr(order, "id", "") or "") if order is not None else ""
        with _stats_lock:
            rev, rev_cur = 0.0, ""
            if kind in ("rent", "extend") and oid:
                if not any(e.get("order_id") == oid and e.get("revenue") for e in STATS["events"]):
                    try:
                        rev = float(getattr(order, "price", 0) or 0)
                    except Exception:
                        rev = 0.0
                    rev_cur = _cur_code(getattr(order, "currency", None)) or "RUB"
            STATS["events"].append({
                "ts": _now(), "kind": kind, "order_id": oid, "game": game or "",
                "hours": int(hours or 0), "revenue": rev, "rev_cur": rev_cur,
                "cost": cost, "cost_cur": cost_cur, "cost_rub": cost_rub,
                "cost_src": cost_src, "product_id": int(product_id) if product_id else None,
            })
            if len(STATS["events"]) > 50000:
                STATS["events"] = STATS["events"][-50000:]
            _save_json(STATS_FILE, STATS)
        return cost_rub
    except Exception as e:
        logger.warning(f"{LP} stats add failed: {e}")
        return None


def _stat_mark_refund(order_id: str):
    try:
        with _stats_lock:
            changed = False
            for e in STATS["events"]:
                if str(e.get("order_id") or "").upper() == str(order_id).upper() and not e.get("refunded"):
                    e["refunded"] = True
                    changed = True
            if changed:
                _save_json(STATS_FILE, STATS)
    except Exception as e:
        logger.warning(f"{LP} stats refund mark failed: {e}")


def _is_ambiguous_err(err) -> bool:
    e = str(err or "")
    return e == "connection_error" or e.startswith("http_5") or e == "bad_response"


def _iso_from_ts(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(ts))


def _remaining_sec(a: dict) -> int:
    for k in ("remaining_seconds", "оставшееся_время_в_секундах", "remaining_time_seconds"):
        v = a.get(k)
        if v is not None:
            try:
                return int(float(v))
            except Exception:
                pass
    return 0


def _reconcile_rent(api, product_id, hours):
    time.sleep(3)
    active = api.active()
    if not isinstance(active, list):
        return None, "unknown"
    known = {str(r.get("uid")) for lst in RENTALS.values() for r in lst}
    cands = []
    for a in active:
        uid = str(a.get("rental_uid") or "")
        if not uid or uid in known:
            continue
        if str(a.get("product_id")) != str(product_id):
            continue
        try:
            dh = int(a.get("duration_hours") or 0)
        except Exception:
            dh = 0
        if dh and dh != int(hours):
            continue
        cands.append(a)
    if len(cands) == 1:
        a = cands[0]
        rem = _remaining_sec(a)
        exp_ts = _now() + (rem if rem else int(hours) * 3600)
        return {
            "rental_uid": a.get("rental_uid"),
            "steam_login": a.get("steam_login", ""),
            "price_paid": a.get("price_paid"),
            "currency_used": a.get("currency_used") or a.get("используемая_валюта"),
            "expires_at": _iso_from_ts(exp_ts),
        }, None
    return None, ("ambiguous" if cands else "none")


def _reconcile_extend(api, rental, hours):
    time.sleep(3)
    active = api.active()
    if not isinstance(active, list):
        return "unknown", None
    for a in active:
        if str(a.get("rental_uid")) != str(rental.get("uid")):
            continue
        rem = _remaining_sec(a)
        if not rem:
            return "unknown", None
        new_ts = _now() + rem
        old_ts = float(rental.get("expires_ts") or 0)
        if abs(new_ts - (old_ts + int(hours) * 3600)) <= 300:
            return "ok", {"new_expires_at": _iso_from_ts(new_ts), "price_paid": a.get("price_paid"),
                          "currency": a.get("currency_used") or a.get("используемая_валюта")}
        if abs(new_ts - old_ts) <= 300:
            return "no", None
        return "unknown", None
    return "no", None


def _fetch_password(api, uid, tries: int = 4) -> str:
    for i in range(tries):
        creds = api.credentials(uid)
        pw = (creds or {}).get("steam_password") if isinstance(creds, dict) else ""
        if pw:
            return pw
        if i < tries - 1:
            time.sleep(1.5 + i)
    return ""


def _password_retry_worker(api, uid, chat_id, login, game, hours, expires_raw):
    for wait in (20, 30, 60, 60, 120, 180, 300):
        time.sleep(wait)
        try:
            pw = _fetch_password(api, uid, tries=1)
        except Exception:
            pw = ""
        if pw:
            _send(chat_id, fmt("text_delivery", login=login, password=pw, game=game,
                               hours=hours, expires=_fmt_expires(expires_raw)))
            notify_admins_card("🔐", "Пароль получен позже", [("🔑", "Логин", login, "code")],
                           note="Данные отправлены покупателю")
            return
    notify_admins(f"Пароль для {login} так и не получен — отправьте его покупателю вручную.",
                  extra=f"uid={uid}", dedup_key=f"credfinal:{uid}")


def _do_new_rental(api, mapping, chat_id, buyer_name, order, hours: int, notify_fail: bool = True):
    product_id = mapping["product_id"]
    currency = mapping.get("currency") or SETTINGS.get("currency", "RUB")
    game = mapping.get("product_name") or "аккаунт"

    hours = max(KOSELL_MIN_HOURS, min(720, int(hours or 0)))
    data, err = api.rent(product_id, hours, currency)
    if (err or not data) and _is_ambiguous_err(err):
        first_err = err
        found, rerr = _reconcile_rent(api, product_id, hours)
        if found:
            data, err = found, None
            notify_admins_card("♻️", "Аренда найдена после потери ответа",
                               [("🔑", "Логин", found.get("steam_login"), "code"),
                                ("🧾", "Заказ", getattr(order, "id", "?"), "code"),
                                ("⚠️", "Ошибка", first_err, "code")],
                               order_id=getattr(order, "id", None),
                               note="Аккаунт выдан покупателю")
        elif rerr in ("ambiguous", "unknown"):
            if notify_fail:
                notify_buyer_problem(chat_id)
            notify_admins("Ответ KOSell на аренду потерялся, и не удалось однозначно определить, создана ли аренда. "
                          "Повторный запрос НЕ отправлялся (чтобы не списать деньги дважды). "
                          "Проверьте активные аренды на KOSell и выдайте аккаунт вручную при необходимости.",
                          order=order, raw=str(first_err), dedup_key=f"rentamb:{getattr(order, 'id', '')}")
            return False, "ambiguous"
    if err or not data:
        if err == "insufficient_balance":
            _balance_alerted["low"] = True
        if notify_fail:
            notify_buyer_problem(chat_id)
            notify_admins(f"Не удалось выдать аккаунт: {_human_err(err or 'unknown')}",
                          order=order, raw=str(err), dedup_key=f"rent:{err}")
            if err in ("no_stock", "insufficient_balance"):
                _maybe_refund(order)
        return False, err

    uid = data.get("rental_uid")
    login = data.get("steam_login", "")
    password = _fetch_password(api, uid)
    if not password:
        notify_admins("Аренда создана, но пароль пока не получен (credentials). Бот продолжит попытки и отправит "
                      "пароль покупателю автоматически.",
                      order=order, extra=f"uid={uid} login={login}", dedup_key=f"cred:{uid}")

    expires_raw = data.get("expires_at")
    rec = {
        "uid": uid,
        "product_id": product_id,
        "product_name": game,
        "login": login,
        "expires_raw": expires_raw,
        "expires_ts": _parse_iso(expires_raw),
        "lot_id": mapping.get("lot_id"),
        "order_id": getattr(order, "id", None),
        "created_at": _now(),
        "review_bonus_given": False,
    }
    _add_rental(_buyer_key(chat_id), rec)
    cost_rub = _stat_add("rent", order, game, hours, data, currency, api=api, product_id=product_id)

    if password:
        _send(chat_id, fmt("text_delivery", login=login, password=password, game=game,
                           hours=hours, expires=_fmt_expires(expires_raw)))
    else:
        _send(chat_id, fmt("text_password_pending", login=login, game=game, hours=hours))
        threading.Thread(target=_password_retry_worker,
                         args=(api, uid, chat_id, login, game, hours, expires_raw), daemon=True).start()
    if SETTINGS.get("notify_sales"):
        notify_admins_card("✅", "Аккаунт выдан",
                           [("🎮", "Игра", game, "b"),
                            ("🔑", "Логин", login, "code"),
                            ("👤", "Покупатель", getattr(order, "buyer_username", "?"), "b"),
                            ("⏱", "Срок", _format_kostime(hours), ""),
                            ("📅", "До", _fmt_expires(expires_raw), "")]
                           + _money_rows(order, cost_rub)
                           + [("🧾", "Заказ", getattr(order, "id", "?"), "code")],
                           order_id=getattr(order, "id", None))
    return True, None


def _do_extend(api, mapping, chat_id, rental, order, hours: int):
    currency = mapping.get("currency") or SETTINGS.get("currency", "RUB")
    game = mapping.get("product_name") or rental.get("product_name") or "аккаунт"
    hours = max(KOSELL_MIN_HOURS, min(720, int(hours or 0)))
    data, err = api.extend(rental["uid"], hours, currency)
    if (err or not data) and _is_ambiguous_err(err):
        first_err = err
        status, found = _reconcile_extend(api, rental, hours)
        if status == "ok":
            data, err = found, None
            notify_admins_card("♻️", "Продление применено после потери ответа",
                               [("🔑", "Логин", rental.get("login"), "code"),
                                ("🧾", "Заказ", getattr(order, "id", "?"), "code"),
                                ("⚠️", "Ошибка", first_err, "code")],
                               order_id=getattr(order, "id", None))
        elif status == "unknown":
            notify_buyer_problem(chat_id)
            notify_admins("Ответ KOSell на продление потерялся, и не удалось определить, применено ли оно. "
                          "Повторный запрос НЕ отправлялся (чтобы не списать деньги дважды). Проверьте аренду на KOSell.",
                          order=order, extra=f"uid={rental['uid']}", raw=str(first_err),
                          dedup_key=f"extamb:{getattr(order, 'id', '')}")
            return False
    if err or not data:
        notify_buyer_problem(chat_id)
        notify_admins(f"Не удалось продлить аренду: {_human_err(err or 'unknown')}",
                      order=order, extra=f"uid={rental['uid']}", raw=str(err), dedup_key=f"ext:{err}")
        if err == "insufficient_balance":
            _balance_alerted["low"] = True
        if err in ("no_stock", "insufficient_balance"):
            _maybe_refund(order)
        return False
    new_exp = data.get("new_expires_at")
    rental["expires_raw"] = new_exp
    rental["expires_ts"] = _parse_iso(new_exp)
    try:
        rental.setdefault("ext_orders", []).append(str(getattr(order, "id", "")))
    except Exception:
        pass
    save_rentals()
    cost_rub = _stat_add("extend", order, game, hours, data, currency, api=api,
                         product_id=(mapping or {}).get("product_id") or rental.get("product_id"))
    _send(chat_id, fmt("text_extension", login=rental.get("login", ""), game=game,
                       hours=hours, expires=_fmt_expires(new_exp)))
    if SETTINGS.get("notify_sales"):
        notify_admins_card("⏳", "Аренда продлена",
                           [("🎮", "Игра", game, "b"),
                            ("🔑", "Логин", rental.get("login"), "code"),
                            ("👤", "Покупатель", getattr(order, "buyer_username", "?"), "b"),
                            ("➕", "Добавлено", _format_kostime(hours), ""),
                            ("📅", "До", _fmt_expires(new_exp), "")]
                           + _money_rows(order, cost_rub)
                           + [("🧾", "Заказ", getattr(order, "id", "?"), "code")],
                           order_id=getattr(order, "id", None))
    return True


def _process_order(cardinal: "Cardinal", order, lot_id):
    api = _get_api()
    if not api:
        notify_admins("Заказ получен, но API ключ KOSell не задан — выдача невозможна", order=order,
                      dedup_key="no_api")
        notify_buyer_problem(order.chat_id)
        return

    full = _fetch_full_order(cardinal, order)
    info = _order_info(order, full, lot_id)
    mapping = _match_by_tag(info["blob"]) or _match_mapping(info)
    if not mapping:
        logger.warning(f"{LP} order {order.id}: нет привязки (lot_id={info['lot_id']}, subcat={info['subcat']}, "
                       f"full_loaded={full is not None}, short='{info['short'][:80]}')")
        known_sub = {str(m.get("subcategory_id")) for m in MAPPINGS if m.get("subcategory_id")}
        known_lot = {str(m.get("lot_id")) for m in MAPPINGS if m.get("lot_id")}
        looks_ours = (str(info["subcat"]) in known_sub or str(info["lot_id"]) in known_lot
                      or bool(_TAG_RE.search(info["blob"])) or full is None)
        if looks_ours:
            notify_admins("Заказ не сопоставлен ни с одним лотом KOSell — выдача не выполнена"
                          + ("" if full is not None else " (не удалось загрузить заказ с FunPay)"),
                          order=order,
                          extra=f"Название: {info['short'][:120]}\nПодкатегория: {info['subcat']}",
                          dedup_key=f"nomatch:{order.id}")
        return

    buyer_name = order.buyer_username or ""
    chat_obj = cardinal.account.get_chat_by_name(buyer_name, make_request=True)
    chat_id = chat_obj.id if chat_obj else order.chat_id

    qty = order.amount or 1
    hours_unit = int(mapping.get("hours") or 1)
    buyer_key = _buyer_key(chat_id)

    logger.info(f"{LP} order {order.id} matched product={mapping.get('product_id')} qty={qty} hours_unit={hours_unit}")

    if _friend_active(buyer_key):
        delivered = 0
        last_err = None
        for i in range(qty):
            ok, err = _do_new_rental(api, mapping, chat_id, buyer_name, order, hours_unit, notify_fail=False)
            if ok:
                delivered += 1
                if i < qty - 1:
                    time.sleep(3)
            else:
                last_err = err
                break
        if delivered == 0:
            notify_buyer_problem(chat_id)
            notify_admins(f"Режим друга: не удалось выдать ни одного аккаунта ({_human_err(last_err or 'unknown')})",
                          order=order, raw=str(last_err), dedup_key=f"friend:{last_err}")
            if last_err in ("no_stock", "insufficient_balance"):
                _maybe_refund(order)
        elif delivered < qty:
            _send(chat_id, fmt("text_partial", delivered=delivered, ordered=qty))
            notify_admins(f"Режим друга: выдано {delivered} из {qty} "
                          f"(не хватило: {_human_err(last_err or 'no_stock')})",
                          order=order, extra="Возврат части средств за недовыданные аккаунты можно оформить через тикет FunPay при необходимости.",
                          dedup_key=f"friendpartial:{getattr(order, 'id', '')}")
        return

    total_hours = hours_unit * qty
    existing = [r for r in _active_rentals(buyer_key) if str(r.get("product_id")) == str(mapping["product_id"])]

    if len(existing) == 0:
        _do_new_rental(api, mapping, chat_id, buyer_name, order, total_hours)
    elif len(existing) == 1:
        _do_extend(api, mapping, chat_id, existing[0], order, total_hours)
    else:
        logins = [r.get("login", "") for r in existing]
        _pending_ext[buyer_key] = {
            "hours": total_hours,
            "order_id": order.id,
            "product_id": mapping["product_id"],
            "allowed_logins": logins,
            "price": getattr(order, "price", 0),
            "currency": getattr(order, "currency", None),
            "ts": _now(),
        }
        _send(chat_id, fmt("text_ask_which_account",
                           game=mapping.get("product_name") or "аккаунт",
                           logins="\n".join(f"• {l}" for l in logins)))


def on_new_order(cardinal: "Cardinal", event: NewOrderEvent):
    if not SETTINGS.get("enabled"):
        return
    order = event.order
    try:
        with _lock:
            if order.id in HANDLED:
                return
            HANDLED.append(order.id)
            save_handled()
        lot_id = getattr(event, "lot_id", None)
        if not lot_id:
            m = re.search(r'/(?:lots|chips)/offer\?id=(\d+)', getattr(order, "html", "") or "")
            lot_id = m.group(1) if m else None
        _process_order(cardinal, order, lot_id)
    except Exception as e:
        logger.error(f"{LP} on_new_order error: {e}", exc_info=True)
        try:
            notify_buyer_problem(order.chat_id)
            notify_admins("Внутренняя ошибка при обработке заказа", order=order, raw=str(e))
        except Exception:
            pass


def _cmd_friend(chat_id, buyer_key):
    if _friend_active(buyer_key):
        _send(chat_id, get_text("text_friend_already"))
        return
    _friend_set(buyer_key)
    _send(chat_id, fmt("text_friend_activated", minutes=SETTINGS.get("friend_minutes", 10)))


def _cmd_code(chat_id, buyer_key, arg):
    api = _get_api()
    if not api:
        _send(chat_id, get_text("text_code_not_found"))
        return
    rentals = _active_rentals(buyer_key)
    if not rentals:
        _send(chat_id, get_text("text_code_not_found"))
        return
    target = None
    if arg:
        for r in rentals:
            if (r.get("login") or "").lower() == arg.lower():
                target = r
                break
        if not target:
            _send(chat_id, get_text("text_code_not_found"))
            return
    else:
        if len(rentals) == 1:
            target = rentals[0]
        else:
            logins = "\n".join(f"• {r.get('login', '')}" for r in rentals)
            _send(chat_id, fmt("text_code_ask_login", logins=logins))
            return
    data = api.code(target["uid"])
    if not data or not data.get("code"):
        _send(chat_id, get_text("text_code_not_found"))
        notify_admins("Не удалось получить Steam Guard код", extra=f"uid={target['uid']} login={target.get('login')}",
                      dedup_key=f"code:{target['uid']}")
        return
    ttl = int(data.get("expires_in", 30) or 30)
    if ttl < 5:
        _send(chat_id, "⏳ Секунду, готовлю свежий код…")
        time.sleep(ttl + 1)
        fresh = api.code(target["uid"])
        if fresh and fresh.get("code"):
            data = fresh
            ttl = int(data.get("expires_in", 30) or 30)
    _send(chat_id, fmt("text_code", login=target.get("login", ""),
                       code=data.get("code"), ttl=ttl))


def _cmd_extend(chat_id, buyer_key, arg, buyer_name):
    last = _ext_last.get(buyer_key, 0)
    if _now() - last < SETTINGS.get("extend_cooldown", 30):
        return
    pending = _pending_ext.get(buyer_key)
    if not pending or not arg:
        _send(chat_id, get_text("text_extend_no_pending"))
        return
    if arg.lower() not in [l.lower() for l in pending.get("allowed_logins", [])]:
        _send(chat_id, get_text("text_extend_no_pending"))
        return
    rentals = _active_rentals(buyer_key)
    target = None
    for r in rentals:
        if (r.get("login") or "").lower() == arg.lower():
            target = r
            break
    if not target:
        _send(chat_id, get_text("text_extend_no_pending"))
        return
    api = _get_api()
    if not api:
        notify_buyer_problem(chat_id)
        return
    _ext_last[buyer_key] = _now()
    mapping = next((m for m in MAPPINGS if str(m.get("product_id")) == str(pending["product_id"])), {})
    fake_order = type("O", (), {"id": pending.get("order_id"), "buyer_username": buyer_name,
                                "chat_id": chat_id, "description": "",
                                "price": pending.get("price", 0), "currency": pending.get("currency")})()
    if _do_extend(api, mapping or {"product_id": pending["product_id"]}, chat_id, target, fake_order, pending["hours"]):
        _pending_ext.pop(buyer_key, None)


_CMD_ALIASES = {
    "friend": ("friend", "друг"),
    "code": ("code", "код"),
    "extend": ("prod", "прод", "продлить", "extend"),
}


def _parse_buyer_cmd(text: str):
    t = (text or "").strip()
    bang = t[:1] == "!"
    body = t[1:].strip() if bang else t
    parts = body.split(maxsplit=1)
    if not parts:
        return None
    word = parts[0].lower().rstrip(".,!?:;")
    arg = parts[1].strip() if len(parts) > 1 else None
    for cmd, names in _CMD_ALIASES.items():
        if word in names:
            return cmd, arg, bang
    return None


def _handle_buyer_text(chat_id, text: str, buyer_name=None):
    if not SETTINGS.get("enabled"):
        return
    text = (text or "").strip()
    if not text:
        return
    parsed = _parse_buyer_cmd(text)
    if not parsed:
        return
    cmd, arg, bang = parsed
    low = text.lower()
    buyer_key = _buyer_key(chat_id)

    dkey = f"{chat_id}:{low[:40]}:{int(_now()) // 5}"
    if dkey in _processed_msgs:
        return
    _processed_msgs.add(dkey)
    if len(_processed_msgs) > 500:
        _processed_msgs.clear()

    rentals = _active_rentals(buyer_key)

    if cmd == "friend":
        if arg:
            return
        if not bang and not rentals:
            return
        _cmd_friend(chat_id, buyer_key)
        return

    if not rentals:
        return
    if not bang and arg:
        logins = {(r.get("login") or "").lower() for r in rentals}
        if len(arg.split()) > 1 or arg.lower() not in logins:
            return

    if cmd == "code":
        _cmd_code(chat_id, buyer_key, arg)
    elif cmd == "extend":
        _cmd_extend(chat_id, buyer_key, arg, buyer_name)


_RX_REFUND = re.compile(r"(вернул[аи]?\s+деньги|has refunded|refunded the buyer)", re.IGNORECASE)
_RX_ORDER_ID = re.compile(r"#([A-Za-z0-9]{6,})")
_processed_refunds: set = set()


def _handle_refund(msg):
    text = str(getattr(msg, "text", "") or "")
    mtype = getattr(msg, "type", None)
    is_refund = (mtype is not None and mtype == getattr(MessageTypes, "REFUND", object())) \
        or bool(_RX_REFUND.search(text))
    if not is_refund:
        return
    m = _RX_ORDER_ID.search(text)
    if not m:
        return
    order_id = m.group(1).upper()
    if order_id in _processed_refunds:
        return
    _processed_refunds.add(order_id)
    if len(_processed_refunds) > 500:
        _processed_refunds.clear()

    api = _get_api()
    ended = []
    ext_hit = []
    changed = False
    for bk, lst in list(RENTALS.items()):
        for r in lst:
            if r.get("refunded"):
                continue
            if str(r.get("order_id") or "").upper() == order_id:
                was_active = (r.get("expires_ts") or 0) > _now()
                if was_active and api and r.get("uid"):
                    _d, err = api.terminate(r["uid"])
                    if err:
                        notify_admins(f"Возврат по заказу {order_id}: не удалось завершить аренду {r.get('login')} "
                                      f"({_human_err(err)}). Завершите её вручную на KOSell.",
                                      extra=f"uid={r.get('uid')}", dedup_key=f"term:{r.get('uid')}")
                r["refunded"] = True
                r["expires_ts"] = _now()
                r["end_notified"] = True
                ended.append(r.get("login") or "?")
                _pending_ext.pop(bk, None)
                changed = True
            elif order_id in [str(x).upper() for x in (r.get("ext_orders") or [])]:
                ext_hit.append(r.get("login") or "?")
    if changed:
        save_rentals()
    _stat_mark_refund(order_id)
    if ended:
        notify_admins_card("↩️", "Возврат: аренда завершена",
                           [("🧾", "Заказ", order_id, "code"),
                            ("🔑", "Аккаунты", ", ".join(ended), "code")],
                           order_id=order_id)
    if ext_hit:
        notify_admins_card("↩️", "Возврат продления",
                           [("🧾", "Заказ", order_id, "code"),
                            ("🔑", "Аккаунты", ", ".join(ext_hit), "code")],
                           order_id=order_id,
                           note="Добавленные часы автоматически не снимаются")


_RX_REVIEW_GIVEN = re.compile(
    r'(Покупатель|The buyer).+(оставил отзыв|написал отзыв|изменил отзыв|has given feedback|has changed feedback)',
    re.IGNORECASE)
_RX_STARS = re.compile(r'(\d)\s*(?:звезд|зірк|star|★)', re.IGNORECASE)


def _handle_review(msg):
    if not SETTINGS.get("review_bonus_enabled"):
        return
    text = str(getattr(msg, "text", "") or "")
    if not _RX_REVIEW_GIVEN.search(text) and "★" not in text:
        return
    dedup = f"{msg.chat_id}:{getattr(msg, 'id', '')}"
    if dedup in _processed_review:
        return
    _processed_review.add(dedup)
    if len(_processed_review) > 500:
        _processed_review.clear()

    stars = None
    m = _RX_STARS.search(text)
    if m:
        try:
            stars = int(m.group(1))
        except Exception:
            stars = None
    if stars is None:
        stars = text.count("★") or None
    min_stars = SETTINGS.get("review_bonus_min_stars", 5)
    if stars is not None and stars < min_stars:
        return

    chat_id = msg.chat_id
    buyer_key = _buyer_key(chat_id)
    rentals = _active_rentals(buyer_key)
    if not rentals:
        return
    target = sorted(rentals, key=lambda r: r.get("expires_ts", 0), reverse=True)[0]
    if target.get("review_bonus_given"):
        return
    api = _get_api()
    if not api:
        return
    bonus_hours = SETTINGS.get("review_bonus_hours", 2)
    currency = SETTINGS.get("currency", "RUB")
    data, err = api.extend(target["uid"], bonus_hours, currency)
    if err or not data:
        notify_admins(f"Бонус за отзыв не начислен: {_human_err(err or 'unknown')}",
                      extra=f"uid={target['uid']}", dedup_key=f"revbonus:{err}")
        return
    new_exp = data.get("new_expires_at")
    target["expires_raw"] = new_exp
    target["expires_ts"] = _parse_iso(new_exp)
    target["review_bonus_given"] = True
    save_rentals()
    _stat_add("bonus", None, target.get("product_name"), bonus_hours, data, currency, api=api,
               product_id=target.get("product_id"))
    _send(chat_id, fmt("text_review_bonus", hours=bonus_hours, expires=_fmt_expires(new_exp)))


def _is_own_message(cardinal: "Cardinal", msg) -> bool:
    if getattr(msg, "by_bot", False):
        return True
    own_id = getattr(cardinal.account, "id", None)
    if own_id is not None and getattr(msg, "author_id", None) == own_id:
        return True
    own_name = getattr(cardinal.account, "username", None)
    if own_name and getattr(msg, "author", None) == own_name:
        return True
    return False


def on_new_message(cardinal: "Cardinal", event: NewMessageEvent):
    msg = event.message
    if not msg:
        return
    try:
        if getattr(msg, "type", None) != MessageTypes.NON_SYSTEM:
            _handle_review(msg)
            _handle_refund(msg)
            return
        if _is_own_message(cardinal, msg) or msg.author_id == 0 or getattr(msg, "i_am_buyer", False):
            return
        if not msg.text:
            return
        chat_name = getattr(msg, "chat_name", None) or getattr(msg, "author", None)
        _handle_buyer_text(msg.chat_id, msg.text, buyer_name=chat_name)
    except Exception as e:
        logger.error(f"{LP} on_new_message error: {e}", exc_info=True)


def on_last_chat_message_changed(cardinal: "Cardinal", event):
    chat = getattr(event, "chat", None)
    if not chat:
        return
    try:
        if getattr(chat, "last_by_bot", False) or not getattr(chat, "unread", False):
            return
        last = getattr(chat, "last_message_text", None)
        if not last:
            return
        _handle_buyer_text(chat.id, last, buyer_name=getattr(chat, "name", None))
    except Exception as e:
        logger.error(f"{LP} on_last_chat_message_changed error: {e}", exc_info=True)


_LOT_RETRY_WAITS = [6.0, 15.0, 20.0]


def _set_lot_active(lot_id, active: bool) -> bool:
    if not cardinal_instance:
        return False
    last_err = None
    attempts = len(_LOT_RETRY_WAITS) + 1
    for i in range(attempts):
        try:
            lf = cardinal_instance.account.get_lot_fields(int(lot_id))
            if lf.active == active:
                return True
            lf.active = active
            cardinal_instance.account.save_lot(lf)
            time.sleep(0.5)
            return True
        except Exception as e:
            last_err = e
            if i < attempts - 1:
                wait = _LOT_RETRY_WAITS[i]
                logger.warning(f"{LP} set_lot_active {lot_id}={active} попытка {i+1}/{attempts} не удалась: {e}. "
                               f"Жду {wait:.0f}с и повторяю.")
                time.sleep(wait)
    logger.error(f"{LP} set_lot_active {lot_id}={active} failed после {attempts} попыток: {last_err}")
    return False


def _hide_lot(lot_id, reason: str):
    if str(lot_id) in HIDDEN:
        return
    if _set_lot_active(lot_id, False):
        HIDDEN[str(lot_id)] = reason
        save_hidden()
        logger.info(f"{LP} lot {lot_id} hidden ({reason})")


def _restore_lot(lot_id):
    if str(lot_id) not in HIDDEN:
        return
    if _set_lot_active(lot_id, True):
        HIDDEN.pop(str(lot_id), None)
        save_hidden()
        logger.info(f"{LP} lot {lot_id} restored")


def _poll_cycle(stock: bool = True):
    api = _get_api()
    if not api:
        return
    mapped_lots = [m for m in MAPPINGS if m.get("lot_id")]

    if SETTINGS.get("auto_hide_zero_balance"):
        bal = api.balance()
        if bal is not None:
            cur = SETTINGS.get("currency", "RUB")
            amount = bal.get("balance_rub" if cur == "RUB" else "balance_usd", 0) or 0
            threshold = SETTINGS.get("balance_threshold", 0)
            if amount <= threshold:
                if not _balance_alerted["low"]:
                    notify_admins(f"Баланс KOSell на нуле/ниже порога ({amount} {cur}). "
                                  f"Скрываю лоты - пополните баланс.", dedup_key="balance_low")
                    _balance_alerted["low"] = True
                for m in mapped_lots:
                    _hide_lot(m["lot_id"], "balance")
                return
            else:
                if _balance_alerted["low"]:
                    notify_admins_card("💰", "Баланс KOSell пополнен",
                                       [("💵", "Баланс", f"{amount} {cur}", "b")],
                                       note="Лоты восстанавливаются")
                _balance_alerted["low"] = False
                for lid, reason in list(HIDDEN.items()):
                    if reason == "balance":
                        _restore_lot(lid)

    if stock and SETTINGS.get("auto_hide_no_stock"):
        products = api.products()
        if products is None:
            return
        avail = {}
        for p in products:
            try:
                avail[int(p.get("id"))] = int(p.get("available_accounts", 0) or 0)
            except Exception:
                continue
        for m in mapped_lots:
            pid = m.get("product_id")
            try:
                pid_int = int(pid)
            except Exception:
                continue
            if pid_int not in avail:
                continue
            if avail[pid_int] <= 0:
                _hide_lot(m["lot_id"], "stock")
            else:
                if HIDDEN.get(str(m["lot_id"])) == "stock":
                    _restore_lot(m["lot_id"])


def _notify_expirations():
    if not SETTINGS.get("notify_rental_end", True):
        return
    now = _now()
    changed = False
    for bk, lst in list(RENTALS.items()):
        for r in lst:
            exp = r.get("expires_ts") or 0
            if exp and now >= exp and not r.get("end_notified"):
                try:
                    _send(int(bk), fmt("text_rental_ended",
                                       login=r.get("login", ""),
                                       game=r.get("product_name") or "аккаунт"))
                except Exception:
                    pass
                r["end_notified"] = True
                changed = True
    if changed:
        save_rentals()


def _ver_tuple(v) -> tuple:
    if isinstance(v, (tuple, list)):
        return tuple(int(x) for x in v)
    parts = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in parts) or (0,)


def _parse_remote_version(code: str) -> "str | None":
    m = re.search(r'^\s*VERSION\s*=\s*["\']([^"\']+)["\']', code, re.M)
    return m.group(1) if m else None


def _download_text(url: str) -> "str | None":
    try:
        r = requests.get(url, timeout=30)
        if r.status_code == 200 and r.text:
            return r.text
    except Exception as e:
        logger.debug(f"{LP} update download {url}: {e}")
    return None


def _apply_update(new_code: str, new_ver: str) -> bool:
    if "BIND_TO_PRE_INIT" not in new_code or "VERSION" not in new_code:
        logger.error(f"{LP} update: скачанный файл не похож на плагин — отмена")
        return False
    try:
        bak = SELF_PATH + ".bak"
        try:
            import shutil
            if os.path.exists(bak):
                os.remove(bak)
            shutil.copy2(SELF_PATH, bak)
        except Exception:
            pass
        new_code = new_code.replace("\r\n", "\n").replace("\r", "\n")
        tmp = SELF_PATH + ".new"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            f.write(new_code)
        os.replace(tmp, SELF_PATH)
        logger.info(f"{LP} обновление v{VERSION} → v{new_ver} записано в {SELF_PATH}")
        return True
    except Exception as e:
        logger.error(f"{LP} update apply error: {e}", exc_info=True)
        return False


def _save_update_pending(latest: str, refs: list, notes: str = ""):
    try:
        with open(UPDATE_PENDING_FILE, "w", encoding="utf-8") as f:
            json.dump({"latest": latest, "refs": refs, "notes": notes}, f, ensure_ascii=False)
    except Exception as e:
        logger.error(f"{LP} save update_pending: {e}")


def _notify_update_ready(latest: str, notes: str = ""):
    if not bot:
        return
    txt = (f"<b>{LP}</b>\n"
           f"⬆️ Доступна версия <b>v{latest}</b> (у вас v{VERSION}).\n")
    if notes:
        txt += f"\n<b>Что нового:</b>\n{_html.escape(notes)}\n"
    txt += "\nОбновление уже загружено. Нажмите кнопку ниже, чтобы перезапустить FPC и применить его."
    kb = K()
    kb.row(B("♻️ Перезапустить FPC", callback_data=f"{P}_restart"))
    refs = []
    for admin_id in _admins():
        try:
            msg = bot.send_message(admin_id, txt, parse_mode="HTML", reply_markup=kb)
            refs.append([admin_id, msg.message_id])
        except Exception:
            pass
    _save_update_pending(latest, refs, notes)


def _finalize_update_after_restart():
    if not os.path.exists(UPDATE_PENDING_FILE):
        return
    try:
        with open(UPDATE_PENDING_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        data = None
    try:
        os.remove(UPDATE_PENDING_FILE)
    except Exception:
        pass
    if not data or not bot:
        return
    if _ver_tuple(data.get("latest")) != _ver_tuple(VERSION):
        return
    kb = K()
    kb.row(B("🎛 Открыть меню плагина", callback_data=f"{CBT.PLUGIN_SETTINGS}:{UUID}"))
    done_txt = f"<b>{LP}</b>\n✅ Обновление применено. Текущая версия: <b>v{VERSION}</b>."
    notes = (data.get("notes") or "").strip()
    if notes:
        done_txt += f"\n\n<b>Что нового:</b>\n{_html.escape(notes)}"
    for admin_id, mid in data.get("refs", []):
        try:
            bot.edit_message_text(done_txt, admin_id, mid, parse_mode="HTML", reply_markup=kb)
        except Exception:
            pass


def _extract_notes(data: dict) -> str:
    plugin = data.get("plugin") or {}
    raw = (data.get("changelog") or data.get("release_notes") or data.get("notes")
           or data.get("whats_new") or plugin.get("changelog") or plugin.get("release_notes")
           or plugin.get("notes") or "")
    if isinstance(raw, (list, tuple)):
        lines = [str(x).strip() for x in raw if str(x).strip()]
        raw = "\n".join(f"• {ln}" if not ln.startswith(("•", "-", "—")) else ln for ln in lines)
    raw = str(raw).strip()
    if len(raw) > 1500:
        raw = raw[:1500].rstrip() + "…"
    return raw


def _check_update_via_api() -> "tuple[str, str, str] | None":
    from urllib.parse import urljoin
    for info_url in PLUGIN_INFO_URLS:
        try:
            r = requests.get(info_url, timeout=20)
            if r.status_code != 200:
                continue
            data = r.json()
        except Exception as e:
            logger.debug(f"{LP} update info {info_url}: {e}")
            continue
        remote = str(data.get("latest") or data.get("version") or "").strip()
        if not remote or _ver_tuple(remote) == _ver_tuple(VERSION):
            return None
        dl = ((data.get("plugin") or {}).get("download_url")) or f"/api/plugin/download/plugin/{remote}"
        dl_abs = urljoin(info_url, dl)
        code = _download_text(dl_abs)
        if code and _parse_remote_version(code):
            return code, remote, _extract_notes(data)
    return None


def check_update():
    if not AUTO_UPDATE:
        return
    code = None
    remote = None
    notes = ""
    via_api = _check_update_via_api()
    if via_api:
        code, remote, notes = via_api
    else:
        for url in UPDATE_URLS:
            code = _download_text(url)
            if code:
                break
        if not code:
            logger.warning(f"{LP} проверка обновлений: ни один источник недоступен "
                           f"(API {PLUGIN_INFO_URLS[0]} и статичные URL). Проверьте доступ к kosell.store.")
            return
        remote = _parse_remote_version(code)
    if not remote:
        logger.warning(f"{LP} проверка обновлений: не удалось определить версию на сервере")
        return
    if _ver_tuple(remote) == _ver_tuple(VERSION):
        logger.info(f"{LP} проверка обновлений: актуальная версия v{VERSION} (на сервере v{remote})")
        return
    if _ver_tuple(remote) == _ver_tuple(_update_state.get("latest")) and _update_state.get("pending_restart"):
        return
    logger.info(f"{LP} проверка обновлений: найдена v{remote} (у вас v{VERSION}), загружаю…")
    if _apply_update(code, remote):
        _update_state["pending_restart"] = True
        _update_state["latest"] = remote
        _update_state["notes"] = notes
        _notify_update_ready(remote, notes)
        logger.info(f"{LP} обновление v{remote} загружено, уведомление отправлено админам ({len(_admins())})")


def _poller_loop():
    last_upd = 0.0
    last_stock = 0.0
    try:
        _poll_stop.wait(8)
        if not _poll_stop.is_set():
            check_update()
            last_upd = time.time()
    except Exception as e:
        logger.error(f"{LP} startup update check error: {e}")
    while not _poll_stop.is_set():
        _poll_stop.wait(max(15, SETTINGS.get("poll_sec", 60)))
        if _poll_stop.is_set():
            break
        try:
            if SETTINGS.get("enabled"):
                _notify_expirations()
            _cleanup_rentals()
            do_stock = bool(SETTINGS.get("auto_hide_no_stock")) \
                and time.time() - last_stock >= max(60, int(SETTINGS.get("stock_check_sec", 900) or 900))
            if SETTINGS.get("enabled") and (do_stock or SETTINGS.get("auto_hide_zero_balance")):
                _poll_cycle(stock=do_stock)
                if do_stock:
                    last_stock = time.time()
            if not _update_state.get("pending_restart") and time.time() - last_upd > UPDATE_CHECK_SEC:
                last_upd = time.time()
                try:
                    check_update()
                except Exception as e:
                    logger.error(f"{LP} update check error: {e}")
        except Exception as e:
            logger.error(f"{LP} poll error: {e}", exc_info=True)


def _start_poller():
    global _poll_thread
    if _poll_thread and _poll_thread.is_alive():
        return
    _poll_stop.clear()
    _poll_thread = threading.Thread(target=_poller_loop, daemon=True)
    _poll_thread.start()


def _stop_poller(*args, **kwargs):
    _poll_stop.set()


P = "kos"


def _back_btn(cb):
    return B("◀️ Назад", callback_data=cb)


def _ac_tpl() -> dict:
    t = SETTINGS.get("ac_template")
    return t if isinstance(t, dict) else {}


def _ac_has_template() -> bool:
    t = _ac_tpl()
    return bool(t.get("summary_ru") and t.get("durations"))


def _norm_game(name: str) -> str:
    s = (name or "").lower()
    s = re.sub(r"\(.*?\)", " ", s)
    s = re.sub(r"\[.*?\]", " ", s)
    s = re.sub(r"[+:&/\\,.\-_!?|™®]", " ", s)
    s = re.sub(r"[^a-z0-9а-яё' ]", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def _format_kostime(hours: int, lang: str = "ru") -> str:
    if lang == "en":
        if hours >= 720 and hours % 720 == 0:
            m = hours // 720
            return f"{m} month{'s' if m != 1 else ''}"
        if hours >= 24 and hours % 24 == 0:
            d = hours // 24
            return f"{d} day{'s' if d != 1 else ''}"
        return f"{hours}h"
    if hours >= 720:
        m = max(1, round(hours / 720))
        if m == 1:
            return "1 месяц"
        if 2 <= m % 10 <= 4 and m % 100 not in (12, 13, 14):
            return f"{m} месяца"
        return f"{m} месяцев"
    if hours >= 24 and hours % 24 == 0:
        d = hours // 24
        if d == 1:
            return "1 день"
        if 2 <= d % 10 <= 4 and d % 100 not in (12, 13, 14):
            return f"{d} дня"
        return f"{d} дней"
    if hours % 10 == 1 and hours % 100 != 11:
        return f"{hours} час"
    if hours % 10 in (2, 3, 4) and hours % 100 not in (12, 13, 14):
        return f"{hours} часа"
    return f"{hours} часов"


def _apply_placeholders(text: str, game_name: str, hours: int, lang: str = "ru") -> str:
    if not text:
        return text
    t = _format_kostime(hours, lang)
    g = game_name or ""
    out = text
    for ph in (PH_TIME, "kostime"):
        out = re.sub(re.escape(ph), t, out, flags=re.I)
    for ph in (PH_GAME, "kosgame"):
        out = re.sub(re.escape(ph), g, out, flags=re.I)
    return out


def _normalize_short_en(text: str) -> str:
    text = _ascii(text)
    if len(text) > 70:
        return (text[:67] + "...").strip()
    return text


def _kosell_cost_rub(api: "KOSellAPI | None", prod: dict, hours: int) -> float:
    pid = int(prod.get("id") or 0)
    key = (pid, int(hours))
    now = time.time()
    c = _price_cache.get(key)
    if c and now - c["ts"] < AC_CACHE_TTL:
        return c["rub"]
    rub = None
    if api is not None and pid:
        data = api.calculate_price(pid, hours)
        if data and data.get("total_rub") is not None:
            try:
                rub = float(data["total_rub"])
                _dbg(f"calc-price pid={pid} {hours}ч → {rub}₽ "
                     f"(скидка {data.get('discount_percent')}%)")
            except Exception:
                rub = None
    if rub is None:
        pph_rub = float(prod.get("price_per_hour_rub") or prod.get("price_per_hour") or 0)
        rub = pph_rub * hours
        _dbg(f"calc-price fallback pid={pid} {hours}ч → {rub}₽ (price_per_hour_rub×часы)")
    _price_cache[key] = {"ts": now, "rub": rub}
    return rub


def _money(x) -> str:
    try:
        v = round(float(x) + 1e-9, 2)
    except Exception:
        return str(x)
    if v == int(v):
        return f"{int(v)}"
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _pct(x) -> str:
    try:
        v = round(float(x), 2)
    except Exception:
        return str(x)
    if v == int(v):
        return f"{int(v)}"
    return f"{v:.2f}".rstrip("0").rstrip(".")


def _min_price_floor(tpl: "dict | None" = None) -> float:
    try:
        v = float(SETTINGS.get("ac_min_price", 1) or 0)
    except Exception:
        v = 1.0
    if v >= 1.0:
        return v
    return v if (SETTINGS.get("ac_allow_sub_rub") and v > 0) else 1.0


def _public_price_rub(api: "KOSellAPI | None", prod: dict, hours: int, tpl: "dict | None" = None) -> float:
    t = tpl or _ac_tpl()
    floor = _min_price_floor(t)
    ov = (t.get("price_overrides") or {}).get(f"{prod.get('id')}:{hours}")
    if ov:
        try:
            if float(ov) > 0:
                return round(float(ov), 2)
        except Exception:
            pass
    if t.get("price_mode") == "fixed":
        fp = t.get("fixed_prices") or {}
        val = fp.get(str(hours), fp.get(hours))
        if val is None:
            val = t.get("fixed_public_rub")
        try:
            pv = float(val or 0)
        except Exception:
            pv = 0.0
        return round(pv if pv > 0 else floor, 2)
    markup = float(t.get("markup_percent", 50) or 0)
    base = _kosell_cost_rub(api, prod, hours)
    return round(float(max(floor, base * (1 + markup / 100.0))), 2)


def _lot_input_price(public_rub: float, subcat_id: int) -> float:
    return float(public_rub)


def _map_urls_to_try() -> list:
    custom = (SETTINGS.get("map_url") or "").strip()
    urls = []
    if custom and custom not in MAP_URLS:
        urls.append(custom)
    for u in MAP_URLS:
        if u not in urls:
            urls.append(u)
    return urls


def _fetch_map(force: bool = False) -> "dict | None":
    now = time.time()
    if not force and _map_cache["data"] and now - _map_cache["ts"] < 600:
        return _map_cache["data"]
    data = None
    ok_url = None
    for url in _map_urls_to_try():
        try:
            r = requests.get(url, timeout=TIMEOUT, headers={"Accept": "application/json"})
            ctype = (r.headers.get("Content-Type") or "").lower()
            if r.status_code == 200 and ("json" in ctype or r.text.lstrip()[:1] == "{"):
                candidate = r.json()
                if isinstance(candidate, dict) and candidate.get("games"):
                    data = candidate
                    ok_url = url
                    _save_json(MAP_FILE, data)
                    break
            _dbg(f"map {url}: HTTP {r.status_code}")
        except Exception as e:
            _dbg(f"map {url}: {e}")
    if data and ok_url:
        logger.info(f"{LP} [AC] карта загружена ({len(data.get('games', []))} игр): {ok_url}")
        _map_cache["warned"] = False
    elif not _map_cache.get("warned"):
        logger.info(f"{LP} [AC] все URL карты недоступны — локальный кэш {MAP_FILE}")
        _map_cache["warned"] = True
    if data is None:
        data = _load_json(MAP_FILE, None)
    if data:
        _map_cache["data"] = data
        _map_cache["ts"] = now
    return data


def _map_games_available(api: "KOSellAPI") -> list:
    mp = _fetch_map()
    if not mp:
        return []
    prods = _products(api) or []
    by_id = {int(p["id"]): p for p in prods if str(p.get("id", "")).isdigit()}
    by_name = {str(p.get("name", "")).strip().lower(): p for p in prods}
    out = []
    for g in mp.get("games", []):
        p = by_id.get(int(g.get("kosell_product_id", -1)))
        if not p:
            p = by_name.get(str(g.get("kosell_name", "")).strip().lower())
        if not p:
            for al in (g.get("aliases") or []):
                p = by_name.get(str(al).strip().lower())
                if p:
                    break
        if p:
            out.append((g, p))
    return out


def _load_misc_games() -> dict:
    if _misc_cache:
        return _misc_cache
    data = _load_json(MISC_GAMES_FILE, {})
    by_name, by_norm = {}, {}
    for g in data.get("games", []):
        nm = (g.get("name") or "").strip()
        if not nm:
            continue
        by_name[nm.lower()] = g
        by_norm[_norm_game(nm)] = g
    _misc_cache.update({"meta": data, "by_name": by_name, "by_norm": by_norm})
    return _misc_cache


def _name_overrides() -> dict:
    data = _load_json(NAME_OVERRIDES_FILE, {})
    out = {}
    if isinstance(data, dict):
        for k, v in data.items():
            if k and v:
                out[str(k).strip().lower()] = str(v)
    return out


def _display_name(kosell_name: str) -> str:
    ov = _name_overrides()
    return ov.get((kosell_name or "").strip().lower(), kosell_name or "")


def _misc_any_game_id() -> "str | None":
    m = _load_misc_games().get("by_name") or {}
    for key in ("любая игра", "любая", "any game", "other"):
        g = m.get(key)
        if g and g.get("id"):
            return str(g["id"])
    return None


def _match_misc_game(kosell_name: str) -> "dict | None":
    m = _load_misc_games()
    kn = (kosell_name or "").strip().lower()
    if kn in m["by_name"]:
        return m["by_name"][kn]
    nn = _norm_game(kosell_name)
    if nn in m["by_norm"]:
        return m["by_norm"][nn]
    kt = nn.split()
    best, best_len = None, 0
    for nm, g in m["by_norm"].items():
        ft = nm.split()
        if not ft:
            continue
        if len(ft) == 1:
            if len(ft[0]) < 4:
                continue
            if ft[0] not in kt:
                continue
        elif kt[: len(ft)] != ft:
            continue
        if len(ft) > best_len:
            best_len, best = len(ft), g
    return best


def _all_sellable_games(api: "KOSellAPI") -> list:
    meta = _load_misc_games().get("meta") or {}
    misc_sub = int(meta.get("subcategory_id") or 451)
    misc_field = meta.get("field") or "server_id"
    mapped_pids = set()
    out = []

    def _add_misc(pid, raw_name):
        disp = _display_name(raw_name) or raw_name
        mg = _match_misc_game(disp) or _match_misc_game(raw_name)
        fields = {"fields[type]": "Аренда"}
        if mg:
            fields[misc_field] = str(mg["id"])
        else:
            any_id = _misc_any_game_id()
            if any_id:
                fields[misc_field] = any_id
        out.append({
            "product_id": pid,
            "product_name": raw_name,
            "game_name": (mg.get("name") if mg else None) or disp,
            "subcategory_id": misc_sub,
            "category_id": None,
            "fields": fields,
            "source": "misc",
        })

    for g, prod in _map_games_available(api):
        pid = int(prod["id"])
        gname = prod.get("name") or g.get("kosell_name") or ""
        mapped_pids.add(pid)
        if not _norm_game(gname):
            _dbg(f"игра без латиницы/кириллицы → прочие игры: {gname!r} → {_display_name(gname)!r} (pid={pid})")
            _add_misc(pid, gname)
            continue
        fp = g.get("funpay", {})
        out.append({
            "product_id": pid,
            "product_name": gname,
            "game_name": gname,
            "subcategory_id": int(fp["subcategory_id"]),
            "category_id": fp.get("category_id"),
            "fields": dict(fp.get("fields") or {}),
            "source": "map",
        })

    for prod in (_products(api) or []):
        pid = int(prod["id"])
        if pid in mapped_pids:
            continue
        raw = prod.get("name", "")
        mg = _match_misc_game(_display_name(raw)) or _match_misc_game(raw)
        if not mg:
            continue
        fields = {"fields[type]": "Аренда", misc_field: str(mg["id"])}
        out.append({
            "product_id": pid,
            "product_name": raw,
            "game_name": mg.get("name") or raw,
            "subcategory_id": misc_sub,
            "category_id": None,
            "fields": fields,
            "source": "misc",
        })
    return out


def _existing_lot_keys() -> set:
    keys = set()
    for m in MAPPINGS:
        pid, hrs = m.get("product_id"), m.get("hours")
        if pid is not None and hrs is not None:
            keys.add((int(pid), int(hrs)))
    return keys


def _fp_public_lots(subcat_id: int) -> list:
    sid = int(subcat_id)
    c = _pub_lots_cache.get(sid)
    now = time.time()
    if c and now - c["ts"] < AC_CACHE_TTL:
        return c["lots"]
    out = []
    try:
        lots = cardinal_instance.account.get_subcategory_public_lots(SubCategoryTypes.COMMON, sid)
        for l in lots:
            pr = float(getattr(l, "price", 0) or 0)
            if pr <= 0:
                continue
            desc = (getattr(l, "description", "") or "").lower()
            server = (getattr(l, "server", "") or "")
            server = server.lower() if isinstance(server, str) else ""
            out.append((pr, desc, server))
        _pub_lots_cache[sid] = {"ts": now, "lots": out}
        _dbg(f"FP подкат {sid}: загружено {len(out)} лотов (кэш 15 мин)")
    except Exception as e:
        logger.debug(f"{LP} [AC] public lots fail sub={sid}: {e}")
    return out


_RX_MINORDER = re.compile(r"от\s*\d+\s*(?:час\w*|ч\b|дн\w*|д\b|сут\w*|нед\w*|мес\w*)", re.I)
_RX_BONUS = re.compile(r"[+(]?\s*\d+\s*(?:час\w*|ч\b|дн\w*|д\b)?\s*за\s*отзыв", re.I)


def _duration_regex(hours: int) -> "re.Pattern":
    pats = []
    h = hours
    pats.append(rf"(?<!\d){h}\s*ч(?:ас(?:а|ов)?)?\b")
    if h % 24 == 0:
        d = h // 24
        pats.append(rf"(?<!\d){d}\s*д(?:\b|ень|ня|ней|н\.)")
        pats.append(rf"(?<!\d){d}\s*сут")
        if h == 24:
            pats.append(r"\bсуток\b|\bсутки\b")
    if h % 168 == 0:
        w = h // 168
        pats.append(rf"(?<!\d){w}\s*недел")
    if h % 720 == 0:
        mo = h // 720
        pats.append(rf"(?<!\d){mo}\s*мес(?:яц|яца|яцев)?\b")
    return re.compile("|".join(pats), re.I)


def _fp_lowest_prices_for(subcat_id: int, hours: int, game_name: "str | None" = None, n: int = 5) -> list:
    lots = _fp_public_lots(subcat_id)
    if not lots:
        return []
    rx = _duration_regex(hours)
    gtok = None
    if game_name:
        gtok = _norm_game(game_name).split()
        gtok = gtok[0] if gtok else None
    matched = []
    for pr, desc, server in lots:
        if game_name and gtok and gtok not in desc and gtok not in server:
            continue
        clean = _RX_MINORDER.sub(" ", desc)
        clean = _RX_BONUS.sub(" ", clean)
        if rx.search(clean):
            matched.append(pr)
    if not matched:
        return []
    return sorted(matched)[:n]


def _fp_lowest_prices(subcat_id: int, n: int = 5) -> list:
    lots = _fp_public_lots(subcat_id)
    return sorted(p for p, _, _ in lots)[:n]


def _ascii(text: str) -> str:
    if not text:
        return ""
    text = re.sub(r"[\u0400-\u04FF]", "", text)
    text = re.sub(r"[^\x20-\x7E]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _durations_for(prod: dict, tpl: "dict | None" = None) -> list:
    t = tpl or _ac_tpl()
    want = t.get("durations") or [3, 24, 72, 168]
    mn = int(prod.get("min_hours") or 1)
    mx = int(prod.get("max_hours") or 720)
    return sorted(h for h in want if mn <= h <= mx)


def _build_lot_texts(game_name: str, hours: int, tpl: "dict | None" = None):
    t = tpl or _ac_tpl()
    sru = _apply_placeholders(t.get("summary_ru", ""), game_name, hours, "ru")
    sen = _normalize_short_en(_apply_placeholders(t.get("summary_en", ""), game_name, hours, "en"))
    fru = _apply_placeholders(t.get("desc_ru", ""), game_name, hours, "ru")
    fen = _ascii(_apply_placeholders(t.get("desc_en", ""), game_name, hours, "en"))
    if not sen:
        sen = "RENTAL ACCOUNT INSTANT AUTO DELIVERY"
    return sru, sen, fru, fen


def _node_form(subcat_id: int) -> dict:
    sid = int(subcat_id)
    c = _node_form_cache.get(sid)
    now = time.time()
    if c and now - c["ts"] < AC_CACHE_TTL:
        return c["form"]
    account = cardinal_instance.account
    form = {"defaults": {}, "selects": {}, "required": set()}
    try:
        from bs4 import BeautifulSoup
        r = account.method("get", f"lots/offerEdit?node={sid}", {}, {}, raise_not_200=True)
        bs = BeautifulSoup(r.content.decode(), "lxml")
        f = bs.find("form", class_="form-offer-editor") or bs
        for inp in f.find_all("input"):
            name = inp.get("name")
            if not name or name == "query":
                continue
            if inp.get("type") == "checkbox":
                if inp.has_attr("checked"):
                    form["defaults"][name] = "on"
            else:
                form["defaults"][name] = inp.get("value") or ""
            if inp.get("required") is not None or "required" in (inp.get("class") or []):
                form["required"].add(name)
        for ta in f.find_all("textarea"):
            if ta.get("name"):
                form["defaults"][ta["name"]] = ta.text or ""
        for sel in f.find_all("select"):
            name = sel.get("name")
            if not name:
                continue
            parent = sel.find_parent(class_="form-group")
            pcls = (parent.get("class") or []) if parent else []
            if "hidden" in pcls and "lot-field" not in pcls:
                continue
            opts = []
            selected_val = ""
            for o in sel.find_all("option"):
                val = o.get("value") or ""
                opts.append((val, (o.text or "").strip()))
                if o.get("selected") is not None and val:
                    selected_val = val
            form["selects"][name] = opts
            form["defaults"][name] = selected_val
            if sel.get("required") is not None or "required" in (sel.get("class") or []):
                form["required"].add(name)
        csrf = f.find("input", {"name": "csrf_token"})
        if csrf and csrf.get("value"):
            account.csrf_token = csrf["value"]
        _dbg(f"_node_form sub={sid}: selects={list(form['selects'].keys())} required={sorted(form['required'])}")
    except Exception as e:
        logger.debug(f"{LP} [AC] node_form sub={sid}: {e}")
    _node_form_cache[sid] = {"ts": now, "form": form}
    return form


_PLATFORM_WORDS = {"pc", "пк", "ps", "ps3", "ps4", "ps5", "xbox", "switch", "steam",
                   "origin", "epic", "windows", "win", "mac", "computer", "компьютер"}
_PLATFORM_DETECT = _PLATFORM_WORDS | {"playstation", "плейстейшн", "macos", "linux", "линукс",
                                      "android", "андроид", "ios", "айос", "mobile", "мобил",
                                      "телефон", "nintendo", "нинтендо", "ps2"}
_PLATFORM_AVOID = ("android", "андроид", "ios", "айос", "mobile", "мобил", "телефон",
                   "ps", "xbox", "switch", "nintendo", "playstation", "плейстейшн")


def _looks_platform(nonempty: list) -> bool:
    if not nonempty:
        return False
    hits = 0
    for _v, t in nonempty:
        tl = (t or "").strip().lower()
        if any(p == tl or p in tl for p in _PLATFORM_DETECT):
            hits += 1
    return hits >= max(1, (len(nonempty) + 1) // 2)
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6", "vii": "7",
          "viii": "8", "ix": "9", "x": "10"}
_EDITIONS = [
    ("ultimate", "ультимейт", "ультиматив"),
    ("collector", "коллекцион"),
    ("legendary", "легендар"),
    ("definitive", "дефинитив"),
    ("complete", "complet", "комплит", "полное", "полная"),
    ("game of the year", "goty", "года"),
    ("premium", "премиум"),
    ("deluxe", "делюкс", "делюх"),
    ("gold", "голд", "золот"),
    ("anniversary", "юбилейн", "годовщин"),
    ("enhanced", "энханс", "улучшен"),
    ("special", "спешл", "специальн"),
    ("standard", "standart", "стандарт", "обычн"),
]


def _norm_roman(s: str) -> str:
    s = _norm_game(s)
    return " ".join(_ROMAN.get(tok, tok) for tok in s.split())


def _pick_option(name: str, opts: list, game_name: str = "") -> str:
    nonempty = [(v, (t or "").strip()) for v, t in opts if v]
    if not nonempty:
        return ""
    low = name.lower()
    if "platform" in low or _looks_platform(nonempty):
        for v, t in nonempty:
            if "steam" in t.lower():
                return v
        for v, t in nonempty:
            tl = t.lower()
            if ("windows" in tl or "win" in tl) and "epic" not in tl:
                return v
        for v, t in nonempty:
            tl = t.lower()
            if ("pc" in tl or "пк" in tl or "computer" in tl or "компьютер" in tl) and "epic" not in tl:
                return v
        for v, t in nonempty:
            tl = t.lower()
            if "epic" not in tl and "origin" not in tl and not any(a in tl for a in _PLATFORM_AVOID):
                return v
        return nonempty[0][0]
    if "server" in low or low.endswith("[game]") or low == "game":
        g = set(_norm_roman(game_name).split())
        if g:
            best, best_key = None, (0, 0.0, 0)
            for v, t in nonempty:
                tt = set(_norm_roman(t).split())
                if not tt:
                    continue
                inter = len(g & tt)
                sc = inter / len(tt)
                tl = t.lower()
                if "steam" in tl:
                    plat = 3
                elif ("pc" in tl or "пк" in tl or "windows" in tl) and "epic" not in tl:
                    plat = 2
                elif any(b in tl for b in ("ps", "xbox", "switch", "epic", "playstation", "плейстейшн")):
                    plat = -1
                else:
                    plat = 1
                key = (inter, sc, plat)
                if inter and key > best_key:
                    best_key, best = key, v
            if best and best_key[0] >= 1 and best_key[1] >= 0.5:
                return best
        for key in ("steam",):
            for v, t in nonempty:
                if key in t.lower():
                    return v
        for key in ("pc", "пк"):
            for v, t in nonempty:
                if key in t.lower():
                    return v
        return nonempty[0][0]
    if "offer" in low or "type" in low:
        for v, t in nonempty:
            tl = t.lower()
            if "аренд" in tl or "rent" in tl:
                return v
        gl = (game_name or "").lower()
        for variants in _EDITIONS:
            if any(k in gl for k in variants):
                for v, t in nonempty:
                    if any(k in t.lower() for k in variants):
                        return v
                break
        for key in ("стандарт", "standart", "standard", "обычн", "basic", "base", "common"):
            for v, t in nonempty:
                if key in t.lower():
                    return v
        return nonempty[0][0]
    return nonempty[0][0]


def _fill_missing_from_error(nf: dict, node_form: dict, err_text: str, game_name: str) -> bool:
    pairs = re.findall(r'\[\s*"([^"]+)"\s*,\s*"([^"]*)"\s*\]', err_text or "")
    changed = False
    selects = node_form.get("selects") or {}
    for fname, _msg in pairs:
        cur = nf.get(fname)
        if cur:
            continue
        if fname in selects:
            chosen = _pick_option(fname, selects[fname], game_name)
            if chosen:
                nf[fname] = chosen
                changed = True
                _dbg(f"  дозаполнил select {fname}={chosen} :D")
        else:
            low = fname.lower()
            if "level" in low or "уровен" in low:
                val = "1"
            elif "summary][en" in fname or "desc][en" in fname:
                val = "RENTAL ACCOUNT INSTANT AUTO DELIVERY"
            else:
                val = "1"
            nf[fname] = val
            changed = True
            _dbg(f"  дозаполнил input {fname}={val} :D")
    return changed


class _RateLimited(Exception):
    pass


_FP_FIELD_NAMES = {
    "fields[summary][ru]": "Название (RU)",
    "fields[summary][en]": "Название (EN)",
    "fields[desc][ru]": "Описание (RU)",
    "fields[desc][en]": "Описание (EN)",
    "fields[platform]": "Платформа",
    "fields[type]": "Тип",
    "server_id": "Сервер/игра",
    "price": "Цена",
}


def _humanize_funpay_err(err: str) -> str:
    if not err:
        return "неизвестная ошибка"
    s = str(err)
    low = s.lower()
    if "много предложений" in low or "подождите" in low or "too many" in low:
        return "Лимит создания лотов FunPay (кулдаун)"
    try:
        m = re.search(r'\{.*\}', s, re.S)
        if m:
            data = json.loads(m.group(0))
            main = (data.get("error") or "").strip()
            parts = []
            for pair in (data.get("errors") or []):
                if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                    fld = _FP_FIELD_NAMES.get(pair[0], pair[0])
                    parts.append(f"{fld}: {pair[1]}")
            if parts:
                return (main + " — " if main and main != "Заполните все поля." else "") + "; ".join(parts)
            if main:
                return main
    except Exception:
        pass
    s = s.strip()
    return s[-160:] if len(s) > 160 else s


def _create_one_lot(subcat_id: int, subcat_obj, map_fields: dict, summary_ru: str,
                    summary_en: str, full_ru: str, full_en: str, input_price: float,
                    game_name: str = "") -> "int | None":
    account = cardinal_instance.account
    try:
        before = {int(l.id) for l in account.get_my_subcategory_lots(int(subcat_id))}
    except Exception:
        before = set()

    template_fields = None
    try:
        my = account.get_my_subcategory_lots(int(subcat_id))
        if my:
            template_fields = account.get_lot_fields(int(my[0].id))
    except Exception as e:
        logger.debug(f"{LP} [AC] no template for sub={subcat_id}: {e}")

    node_form = _node_form(subcat_id)

    if template_fields:
        nf = dict(template_fields.fields)
    else:
        nf = dict(node_form.get("defaults") or {})
        nf.setdefault("query", "")
        nf.setdefault("location", "")
        nf.setdefault("deleted", "")
        nf.setdefault("auto_delivery", "")
        nf.setdefault("secrets", "")
        nf.setdefault("fields[payment_msg][ru]", "")
        nf.setdefault("fields[payment_msg][en]", "")

    nf["offer_id"] = "0"
    nf["node_id"] = str(subcat_id)
    nf["fields[summary][ru]"] = summary_ru
    nf["fields[summary][en]"] = summary_en
    nf["fields[desc][ru]"] = full_ru
    nf["fields[desc][en]"] = full_en
    nf["price"] = str(input_price)
    nf["amount"] = "99999"
    nf["active"] = "on"
    nf["offer_type_id"] = "1"
    nf["csrf_token"] = account.csrf_token
    nf["form_created_at"] = str(int(time.time()))
    for k, v in (map_fields or {}).items():
        if v:
            nf[k] = v

    for k in list(nf.keys()):
        kl = k.lower()
        if "secret" in kl or "auto_delivery" in kl or "autodelivery" in kl or kl == "secrets":
            nf.pop(k, None)
    nf["auto_delivery"] = ""
    nf["secrets"] = ""

    selects = node_form.get("selects") or {}
    for name, opts in selects.items():
        valid = {v for v, _ in opts if v}
        cur = nf.get(name)
        low = name.lower()
        ne = [(v, t) for v, t in opts if v]
        is_platform = ("platform" in low) or _looks_platform(ne)
        is_game_select = ("server" in low or low.endswith("[game]") or low == "game"
                          or "type" in low or "offer" in low) and not is_platform
        if is_game_select or is_platform or (not cur) or (valid and cur not in valid):
            chosen = _pick_option(name, opts, game_name)
            if chosen and chosen != cur:
                nf[name] = chosen
                _dbg(f"sub={subcat_id} подобрал {name}={chosen} (игра: {game_name})")
            elif chosen and not cur:
                nf[name] = chosen
    if "fields[type]" not in selects and not nf.get("fields[type]"):
        nf["fields[type]"] = "Аренда"

    if AC_DEBUG or SETTINGS.get("ac_debug"):
        dump = {k: v for k, v in nf.items() if k not in ("csrf_token",)}
        _dbg(f"_create_one_lot sub={subcat_id} поля лота:\n{json.dumps(dump, ensure_ascii=False, indent=1)[:1500]}")

    saved = False
    last_err = ""
    attempt = 0
    while attempt < 6:
        nf["csrf_token"] = account.csrf_token
        lf = LotFields(0, dict(nf), subcat_obj, account.currency)
        try:
            account.save_lot(lf)
            saved = True
            _dbg(f"save_lot OK sub={subcat_id} (попытка {attempt + 1})")
            break
        except Exception as e:
            msg = str(e)
            last_err = msg
            low_msg = msg.lower()
            if "много предложений" in low_msg or "подождите" in low_msg or "too many" in low_msg:
                _dbg(f"rate-limit FunPay sub={subcat_id}: лимит создания, остановка прогона")
                raise _RateLimited(msg)
            _dbg(f"save_lot ошибка sub={subcat_id} (попытка {attempt + 1}): {msg[-300:]}")
            changed = _fill_missing_from_error(nf, node_form, msg, game_name)
            if ("fields[summary][en]" in msg or "fields[desc][en]" in msg) and not nf.get("fields[summary][en]"):
                nf["fields[summary][en]"] = "RENTAL ACCOUNT INSTANT AUTO DELIVERY"
                nf["fields[desc][en]"] = ("Rent a licensed account with instant automatic delivery "
                                          "right after payment. Steam Guard code on request in chat.")
                _tm = _TAG_RE.search(full_ru or "") or _TAG_RE.search(full_en or "")
                if _tm:
                    nf["fields[desc][en]"] += f"\nrent: {_tm.group(1).upper()}"
                changed = True
            attempt += 1
            if not changed:
                logger.warning(f"{LP} [AC] save_lot failed sub={subcat_id}: {msg[-200:]}")
                break

    if not saved:
        return None, _humanize_funpay_err(last_err)

    want = (summary_ru or "").strip()
    try:
        after = account.get_my_subcategory_lots(int(subcat_id))
        new = [l for l in after if int(l.id) not in before]
        if len(new) == 1:
            return int(new[0].id), None
        if len(new) > 1:
            for l in new:
                if (getattr(l, "description", "") or "").strip() == want:
                    return int(l.id), None
            _dbg(f"sub={subcat_id}: >1 новых лота, точного совпадения по названию нет — беру первый")
            return int(new[0].id), None
        for l in after:
            if (getattr(l, "description", "") or "").strip() == want:
                _dbg(f"sub={subcat_id}: lot_id найден по названию (листинг с задержкой)")
                return int(l.id), None
    except Exception as e:
        logger.debug(f"{LP} [AC] post-list fail sub={subcat_id}: {e}")
    return None, "лот создан, но не найден в списке (задержка FunPay)"


def _build_plan(user_id: int, missing_only: bool = True) -> list:
    api = _get_api()
    if not api or not _ac_has_template():
        return []
    tpl = _ac_tpl()
    have = _existing_lot_keys() if missing_only else set()
    items = []
    prods_by_id = {int(p["id"]): p for p in (_products(api) or [])}
    sellable = _all_sellable_games(api)
    _dbg(f"_build_plan: sellable={len(sellable)} missing_only={missing_only} have={len(have)}")
    for sg in sellable:
        prod = prods_by_id.get(sg["product_id"])
        if not prod:
            continue
        for h in _durations_for(prod, tpl):
            if missing_only and (sg["product_id"], h) in have:
                continue
            items.append({
                "product_id": sg["product_id"],
                "product_name": sg["product_name"],
                "game_name": sg["game_name"],
                "subcategory_id": sg["subcategory_id"],
                "fields": sg["fields"],
                "hours": h,
                "source": sg.get("source", "map"),
            })
    _ac_plan[user_id] = {"items": items, "ts": time.time()}
    _dbg(f"_build_plan: план из {len(items)} лотов (цены считаются лениво :D)")
    return items


def _fmt_eta(seconds: float) -> str:
    s = int(round(seconds))
    if s < 60:
        return f"~{max(s, 1)} сек"
    m = s // 60
    if m < 60:
        rem = s % 60
        return f"~{m} мин" + (f" {rem} сек" if rem and m < 5 else "")
    h = m // 60
    mm = m % 60
    return f"~{h} ч" + (f" {mm} мин" if mm else "")


def _ac_progress_edit(chat_id, mid, done, total, created, skipped, failed,
                      title="Создание лотов…", verb="Создано", started=None):
    _ac_running.update({"title": title, "verb": verb, "done": done, "total": total,
                        "created": created, "skipped": skipped, "failed": failed,
                        "started": started})
    if not (chat_id and mid):
        return
    skip_part = f"   ⏭ Пропущено: {skipped}" if skipped else ""
    eta_line = ""
    if started and done < total:
        if done >= 3:
            elapsed = time.time() - started
            remaining = max(0.0, elapsed / done * (total - done))
            eta_line = f"\n⏳ Осталось: <b>{_fmt_eta(remaining)}</b>"
        else:
            eta_line = "\n⏳ Осталось: <b>подсчёт…</b>"
    txt = (f"🚀 <b>{title}</b>\n\n"
           f"<code>{_bar(done, total)}</code>\n\n"
           f"✅ {verb}: {created}{skip_part}   ❌ Ошибок: {failed}{eta_line}\n"
           f"<i>Можно свернуть — процесс идёт в фоне.</i>")
    try:
        bot.edit_message_text(txt, chat_id, mid, parse_mode="HTML")
    except Exception:
        pass


def _autocreate_run(user_id: int, chat_id=None, mid=None):
    created = skipped = failed = 0
    rate_limited = False
    err_counter = Counter()
    err_samples: dict = {}
    try:
        plan = (_ac_plan.get(user_id) or {}).get("items") or []
        total = len(plan)
        cap = int(SETTINGS.get("ac_subcat_cap", 15) or 15)
        existing_lots = {str(m.get("lot_id")) for m in MAPPINGS if m.get("lot_id")}
        sub_counts: dict = {}
        tpl = _ac_tpl()
        api = _get_api()
        prods_by_id = {int(p["id"]): p for p in (_products(api) or [])}
        _dbg(f"_autocreate_run: старт, лотов={total}, cap={cap}")
        started = time.time()
        _ac_progress_edit(chat_id, mid, 0, total, 0, 0, 0, started=started)

        for i, it in enumerate(plan, 1):
            sub_id = it["subcategory_id"]
            if sub_id not in sub_counts:
                try:
                    sub_counts[sub_id] = len(cardinal_instance.account.get_my_subcategory_lots(int(sub_id)))
                except Exception:
                    sub_counts[sub_id] = 0
            if sub_counts[sub_id] >= cap:
                skipped += 1
                _dbg(f"skip {it['game_name']} {it['hours']}ч — лимит раздела {sub_id}")
            else:
                subcat_obj = cardinal_instance.account.get_subcategory(SubCategoryTypes.COMMON, int(sub_id))
                sru, sen, fru, fen = _build_lot_texts(it["game_name"], it["hours"], tpl)
                new_tag = _gen_tag()
                fru = f"{fru.rstrip()}\nrent: {new_tag}" if (fru or "").strip() else f"rent: {new_tag}"
                fen = f"{fen.rstrip()}\nrent: {new_tag}" if (fen or "").strip() else f"rent: {new_tag}"
                prod = prods_by_id.get(it["product_id"], {"id": it["product_id"]})
                public_price = _public_price_rub(api, prod, it["hours"], tpl)
                input_price = _lot_input_price(public_price, sub_id)
                _dbg(f"create {it['game_name']} {it['hours']}ч sub={sub_id} "
                     f"pub={public_price} input={input_price}")
                try:
                    lot_id, err = _create_one_lot(int(sub_id), subcat_obj, it.get("fields") or {},
                                                  sru, sen, fru, fen, input_price, it["game_name"])
                except _RateLimited:
                    rate_limited = True
                    break
                if lot_id and str(lot_id) not in existing_lots:
                    MAPPINGS.append({
                        "lot_id": str(lot_id),
                        "subcategory_id": sub_id,
                        "title_keyword": it["game_name"][:40],
                        "tag": new_tag,
                        "fp_short": sru,
                        "fp_full": fru,
                        "product_id": it["product_id"],
                        "product_name": it["product_name"],
                        "hours": it["hours"],
                        "currency": SETTINGS.get("currency", "RUB"),
                        "auto_created": True,
                    })
                    existing_lots.add(str(lot_id))
                    sub_counts[sub_id] += 1
                    created += 1
                    save_mappings()
                else:
                    failed += 1
                    reason = err or "неизвестная ошибка"
                    err_counter[reason] += 1
                    err_samples.setdefault(reason, f"{it['game_name']} ({it['hours']}ч)")
                    _dbg(f"FAILED {it['game_name']} {it['hours']}ч sub={sub_id}: {reason}")
                time.sleep(AC_CREATE_DELAY)
            if i % 3 == 0 or i == total:
                _ac_progress_edit(chat_id, mid, i, total, created, skipped, failed, started=started)
    except Exception as e:
        logger.error(f"{LP} [AC] run error: {e}", exc_info=True)
    finally:
        _ac_running["on"] = False
        _ac_plan.pop(user_id, None)

    if rate_limited:
        done_txt = (
            f"⛔️ <b>FunPay включил лимит на создание лотов.</b>\n\n"
            f"✅ Успели создать: <b>{created}</b>\n"
            f"⏭ Пропущено (лимит раздела): <b>{skipped}</b>\n"
            f"Привязок всего: <b>{len(MAPPINGS)}</b>\n\n"
            f"⏳ Это кулдаун FunPay (обычно <b>~8 часов</b>). Дальше создавать сейчас бессмысленно — "
            f"вернитесь позже и снова нажмите «Создать недостающие»: плагин дозальёт только оставшиеся."
        )
    else:
        done_txt = (
            f"🤖 <b>Создание лотов завершено.</b>\n\n"
            f"✅ Создано: <b>{created}</b>\n"
            f"⏭ Пропущено (лимит раздела): <b>{skipped}</b>\n"
            f"❌ Ошибок: <b>{failed}</b>\n"
            f"Привязок всего: <b>{len(MAPPINGS)}</b>"
        )
        if failed and err_counter:
            done_txt += "\n\n⚠️ <b>Причины ошибок:</b>"
            for reason, cnt in err_counter.most_common(6):
                sample = err_samples.get(reason, "")
                done_txt += f"\n• <b>{cnt}×</b> {_html.escape(reason)}"
                if sample:
                    done_txt += f"\n   <i>напр.: {_html.escape(sample)}</i>"
            extra = len(err_counter) - 6
            if extra > 0:
                done_txt += f"\n…и ещё {extra} тип(ов) ошибок."
    if chat_id and mid:
        try:
            kb = K()
            kb.row(B("◀️ В меню создания", callback_data=f"{P}_ac"))
            bot.edit_message_text(done_txt, chat_id, mid, parse_mode="HTML", reply_markup=kb)
        except Exception:
            pass
    else:
        notify_admins_info(done_txt)


def _reprice_run(user_id: int, chat_id=None, mid=None):
    account = cardinal_instance.account
    api = _get_api()
    tpl = _ac_tpl()
    prods_by_id = {int(p["id"]): p for p in (_products(api) or [])}
    targets = [m for m in MAPPINGS
               if m.get("auto_created") and m.get("lot_id")
               and m.get("product_id") is not None and m.get("hours") is not None]
    total = len(targets)
    updated = unchanged = failed = 0
    rate_limited = False
    started = time.time()

    def _is_rate_limit(msg: str) -> bool:
        low = (msg or "").lower()
        return ("много предложений" in low or "подождите" in low
                or "too many" in low or "слишком часто" in low)

    try:
        _ac_progress_edit(chat_id, mid, 0, total, 0, 0, 0, "Пересчёт цен…", "Обновлено", started=started)
        for i, m in enumerate(targets, 1):
            did_write = False
            try:
                prod = prods_by_id.get(int(m["product_id"]), {"id": m["product_id"]})
                public = _public_price_rub(api, prod, int(m["hours"]), tpl)
                inp = _lot_input_price(public, int(m["subcategory_id"]))
                lf = account.get_lot_fields(int(m["lot_id"]))
                old = lf.fields.get("price")
                try:
                    old_val = float(str(old).replace(",", ".")) if old not in (None, "") else None
                except Exception:
                    old_val = None
                if old_val is not None and abs(round(old_val, 2) - round(inp, 2)) < 0.005:
                    unchanged += 1
                    _dbg(f"reprice SKIP lot={m['lot_id']} {m['hours']}ч цена не изменилась ({old_val})")
                else:
                    lf.fields["price"] = str(inp)
                    lf.fields["csrf_token"] = account.csrf_token
                    account.save_lot(lf)
                    did_write = True
                    updated += 1
                    _dbg(f"reprice lot={m['lot_id']} {m['hours']}ч {old}→{inp}")
            except Exception as e:
                msg = str(e)
                if _is_rate_limit(msg):
                    _dbg(f"reprice rate-limit FunPay на lot={m.get('lot_id')}: остановка прогона")
                    rate_limited = True
                    break
                failed += 1
                _dbg(f"reprice FAIL lot={m.get('lot_id')}: {msg[-200:]}")
            finally:
                if i % 3 == 0 or i == total:
                    _ac_progress_edit(chat_id, mid, i, total, updated, unchanged, failed,
                                      "Пересчёт цен…", "Обновлено", started=started)
            if did_write:
                time.sleep(AC_CREATE_DELAY + random.uniform(0.0, 1.0))
            else:
                time.sleep(0.4 + random.uniform(0.0, 0.4))
    except Exception as e:
        logger.error(f"{LP} [AC] reprice error: {e}", exc_info=True)
    finally:
        _ac_running["on"] = False

    floor = _money(_min_price_floor(tpl))
    if rate_limited:
        done = (f"⛔️ <b>FunPay лимит на изменение цен.</b>\n\n"
                f"✅ Обновлено: <b>{updated}</b>\n"
                f"➖ Без изменений: <b>{unchanged}</b>\n"
                f"❌ Ошибок: <b>{failed}</b>\n\n"
                f"⏳ Это кулдаун FunPay — вернитесь позже и снова нажмите «Пересчитать цены»: "
                f"уже выставленные цены пропустятся, плагин до-обновит только оставшиеся.")
    else:
        done = (f"♻️ <b>Пересчёт цен завершён.</b>\n\n"
                f"✅ Обновлено: <b>{updated}</b>\n"
                f"➖ Без изменений: <b>{unchanged}</b>\n"
                f"❌ Ошибок: <b>{failed}</b>\n\n"
                f"Наценка: <b>{_pct(tpl.get('markup_percent', 0))}%</b>, мин. цена: <b>{floor}₽</b>")
    if chat_id and mid:
        try:
            kb = K()
            kb.row(B("◀️ В меню создания", callback_data=f"{P}_ac"))
            bot.edit_message_text(done, chat_id, mid, parse_mode="HTML", reply_markup=kb)
        except Exception:
            pass
    else:
        notify_admins_info(done)


def _delete_plugin_run(user_id: int, chat_id=None, mid=None):
    account = cardinal_instance.account
    deleted = failed = 0
    targets = [m for m in MAPPINGS if m.get("lot_id")]
    total = len(targets)
    _dbg(f"delete_plugin: к удалению {total} привязанных лотов")
    started = time.time()
    try:
        _ac_progress_edit(chat_id, mid, 0, total, 0, 0, failed, "Удаление лотов…", "Удалено", started=started)
        done_ids = set()
        for i, m in enumerate(targets, 1):
            lot_id = m.get("lot_id")
            try:
                account.delete_lot(int(lot_id))
                deleted += 1
                done_ids.add(str(lot_id))
                _dbg(f"delete OK lot={lot_id} ({m.get('product_name')} {m.get('hours')}ч)")
            except Exception as e:
                msg = str(e)
                if "не найден" in msg.lower() or "not found" in msg.lower() or "offer" in msg.lower():
                    done_ids.add(str(lot_id))
                    _dbg(f"delete lot={lot_id}: уже нет на FunPay, чищу привязку")
                else:
                    failed += 1
                    _dbg(f"delete FAIL lot={lot_id}: {msg[-160:]}")
            time.sleep(AC_DELETE_DELAY)
            if i % 10 == 0 or i == total:
                _ac_progress_edit(chat_id, mid, i, total, deleted, 0, failed,
                                  "Удаление лотов…", "Удалено", started=started)
        MAPPINGS[:] = [m for m in MAPPINGS if str(m.get("lot_id")) not in done_ids]
        save_mappings()
        if done_ids:
            for lid in done_ids:
                HIDDEN.pop(str(lid), None)
            save_hidden()
    except Exception as e:
        logger.error(f"{LP} [AC] delete_plugin error: {e}", exc_info=True)
    finally:
        _ac_running["on"] = False

    done = (f"🗑 <b>Удаление лотов завершено.</b>\n\n"
            f"✅ Удалено: <b>{deleted}</b>\n"
            f"❌ Ошибок: <b>{failed}</b>\n"
            f"🔗 Осталось привязок: <b>{len(MAPPINGS)}</b>")
    if chat_id and mid:
        try:
            kb = K()
            kb.row(B("◀️ В меню создания", callback_data=f"{P}_ac"))
            bot.edit_message_text(done, chat_id, mid, parse_mode="HTML", reply_markup=kb)
        except Exception:
            pass
    else:
        notify_admins_info(done)


PLUGIN_HELP_TEXT = (
    "<b>ℹ️ Справка KOSell Rent</b>\n\n"
    "<b>Команды покупателя (в чат FunPay)</b>\n"
    "• <code>код</code> / <code>code</code> — Steam Guard код для выданного аккаунта (можно <code>код логин</code>)\n"
    "• <code>прод</code> / <code>prod</code> — продление определенного аккаунта, если арендовано несколько (после повторной оплаты): <code>прод логин</code>\n"
    "• <code>!friend</code> / <code>!друг</code> — режим «для друга» (см. ниже)\n"
    "• Команды работают на русском и английском, с «!» и без него.\n"
    "• Если у покупателя нет активной аренды, команды молча игнорируются (кроме <code>!friend</code>).\n"
    "• После возврата по заказу команды перестают работать, аренда завершается автоматически. "
    "Подтверждённый заказ команды не отключает — они работают, пока идёт аренда.\n\n"
    "<b>Обычная выдача (!friend выключен)</b>\n"
    "• Первый заказ по игре — новый аккаунт.\n"
    "• Повторный заказ по той же игре — продление того же аккаунта.\n"
    "• Время за заказ: <b>часы в привязке лота × кол-во шт (qty)</b>.\n"
    "  Пример: в привязке 1 ч, покупатель взял 3 шт → 1×3 = <b>3 ч</b> на одном аккаунте.\n"
    "  Пример: в привязке 3 ч, покупатель взял 1 шт → <b>3 ч</b> на одном аккаунте.\n"
    "• Лимит KOSell на одну операцию: от 1 до 720 ч. Повторными продлениями суммарно можно больше 720 ч.\n\n"
    "<b>Режим !friend (для друга)</b>\n"
    "• Покупатель пишет <code>!friend</code>, затем оплачивает лот в течение окна (см. параметры).\n"
    "• <b>qty = количество отдельных аккаунтов</b>, а не суммарные часы.\n"
    "• Часы каждого аккаунта — из привязки лота (не умножаются на qty).\n"
    "  Пример: привязка 3 ч, qty=3, !friend вкл → <b>3 аккаунта</b>, каждый на 3 ч.\n"
    "• Нужен один аккаунт на большее время — покупать <b>без</b> !friend.\n"
    "• Нужно несколько аккаунтов друзьям — !friend вкл, qty = число аккаунтов.\n\n"
    "<b>Привязки лотов</b>\n"
    "• Привязка по метке <code>rent: XXXXX</code> (5 символов) в конце подробного описания лота — переименование или копирование лота не ломает выдачу.\n"
    "• Метку плагин добавляет в описание сам при создании привязки.\n"
    "• Раз в 15 минут плагин проверяет наличие игр на KOSell: при 0 аккаунтов лот тихо отключается, при появлении — включается (переключатель в «Функциях»).\n"
    "• «Часы за 1 шт» в привязке — сколько часов аренды за одну штуку в заказе.\n\n"
    "<b>Частые вопросы</b>\n"
    "• Лот «цена за 1 час», мин. 1 ч, qty=3, !friend вкл → 3 акка на 1 ч — это норма.\n"
    "• Один аккаунт на 3 ч → !friend выкл, qty=1, лот с 3 ч в привязке (или 1 ч × 3 шт без friend).\n"
    "• Несколько активных аккаунтов одной игры — бот спросит, какой продлить (!прод логин)."
)


def tg_about(call):
    kb = K()
    kb.row(_back_btn(f"{P}_func"))
    text = (
        f"<b>📌 О плагине</b>\n\n"
        f"<b>Название:</b> {NAME}\n"
        f"<b>Версия:</b> v{VERSION}\n"
        f"<b>Автор:</b> {CREDITS}\n"
        f"<b>Тип:</b> форк от {CREDITS}\n"
        f"<b>Основа:</b> плагин KOSell Rent v1.1.29b (@KOSell1)\n\n"
        "<b>Что делает</b>\n"
        "• Автовыдача арендованных Steam-аккаунтов после оплаты заказа на FunPay\n"
        "• Steam Guard код и продление командами в чате покупателя\n"
        "• Режим «Для друга» (!friend / !друг)\n"
        "• Привязка лотов к играм, автосоздание лотов\n"
        "• Автоскрытие лотов при нехватке аккаунтов или баланса\n"
        "• Авто-возврат при сбое выдачи, бонус за отзыв\n"
        "• Сообщение покупателю об окончании аренды\n"
        "• Статистика: выручка FunPay, расходы KOSell, общая и чистая прибыль\n"
        "• Защита от двойного списания и от выдачи без пароля\n\n"
        "<b>Обновления</b>\n"
        "Автообновление отключено. Новые версии устанавливаются вручную.\n\n"
        f"<b>Связь:</b> {CREDITS}"
    )
    _edit(call, text, kb)


_STAT_PERIODS = [("day", "Сегодня"), ("week", "7 дней"), ("month", "30 дней"), ("all", "Всё время")]


def _stats_period_start(period: str) -> float:
    now = time.time()
    if period == "day":
        lt = time.localtime(now)
        return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, 0, 0, 0, 0, 0, -1))
    if period == "week":
        return now - 7 * 86400
    if period == "month":
        return now - 30 * 86400
    return 0.0


def _usd_rate():
    try:
        r = float(SETTINGS.get("usd_rub_rate") or 0)
    except Exception:
        r = 0.0
    if r > 0:
        return r, False
    try:
        r = float(SETTINGS.get("ac_usd_rub") or 0)
    except Exception:
        r = 0.0
    return (r, True) if r > 0 else (0.0, False)


def _conv_rub(amount, cur):
    cur = (cur or "RUB").upper()
    if cur == "RUB":
        return float(amount)
    if cur == "USD":
        rate, _ = _usd_rate()
        return float(amount) * rate if rate > 0 else None
    return None


def _money(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ") + " ₽"


def _stats_report(period: str) -> str:
    start = _stats_period_start(period)
    label = dict(_STAT_PERIODS).get(period, "")
    fee_pct = float(SETTINGS.get("fp_fee_percent") or 0)
    with _stats_lock:
        events = [e for e in STATS["events"] if (e.get("ts") or 0) >= start]
    rev = cost = bonus_cost = refunded = 0.0
    orders = set()
    n_rent = n_ext = n_bonus = hours = skipped = 0
    per_game: dict = {}
    fallback_rate_used = False
    for e in events:
        c = 0.0
        if e.get("cost_rub") is not None:
            c = float(e["cost_rub"])
        elif e.get("cost"):
            cv = _conv_rub(e["cost"], e.get("cost_cur"))
            if cv is None:
                skipped += 1
            else:
                c = cv
                if str(e.get("cost_cur") or "RUB").upper() == "USD" and _usd_rate()[1]:
                    fallback_rate_used = True
        r = 0.0
        r_raw = e.get("revenue") or 0
        if r_raw:
            rv = _conv_rub(r_raw, e.get("rev_cur"))
            if rv is None:
                skipped += 1
            else:
                r = rv
        cost += c
        g = per_game.setdefault(e.get("game") or "—", {"rev": 0.0, "cost": 0.0, "orders": set()})
        g["cost"] += c
        kind = e.get("kind")
        if kind == "bonus":
            bonus_cost += c
            n_bonus += 1
        if e.get("refunded"):
            refunded += r
        else:
            rev += r
            g["rev"] += r
            if r_raw and e.get("order_id"):
                orders.add(e["order_id"])
                g["orders"].add(e["order_id"])
        if kind == "rent":
            n_rent += 1
            hours += int(e.get("hours") or 0)
        elif kind == "extend":
            n_ext += 1
            hours += int(e.get("hours") or 0)
    gross = rev - cost
    fee = rev * fee_pct / 100.0
    net = gross - fee
    lines = [f"<b>📊 Статистика · {label}</b>", ""]
    lines.append(f"📦 Заказов с выручкой: <b>{len(orders)}</b> (выдач {n_rent}, продлений {n_ext})")
    lines.append(f"⏱ Продано часов: <b>{hours}</b>")
    lines.append("")
    lines.append(f"💰 Выручка FunPay: <b>{_money(rev)}</b>")
    if refunded:
        lines.append(f"↩️ Возвраты (не вошли в выручку): {_money(refunded)}")
    lines.append(f"🏷 Расходы KOSell: <b>{_money(cost)}</b>"
                 + (f" (из них бонусы за отзывы: {_money(bonus_cost)})" if bonus_cost else ""))
    lines.append("━━━━━━━━━━━━━━")
    lines.append(f"📈 Общая прибыль: <b>{_money(gross)}</b>")
    lines.append(f"💳 Комиссия FunPay ({fee_pct:g}%): {_money(fee)}")
    lines.append(f"✅ Чистая прибыль: <b>{_money(net)}</b>")
    lines.append("━━━━━━━━━━━━━━")
    top = sorted(per_game.items(), key=lambda kv: kv[1]["rev"] - kv[1]["cost"] - kv[1]["rev"] * fee_pct / 100.0,
                 reverse=True)[:5]
    top = [(n, g) for n, g in top if g["rev"] or g["cost"]]
    if top:
        lines.append("")
        lines.append("<b>Топ игр по чистой прибыли</b>")
        for i, (name, g) in enumerate(top, 1):
            gn = g["rev"] - g["cost"] - g["rev"] * fee_pct / 100.0
            lines.append(f"{i}. {_html.escape(str(name))} — {_money(gn)} ({len(g['orders'])} зак.)")
    notes = []
    if skipped:
        notes.append(f"⚠️ {skipped} операций не в рублях не учтены: задайте курс USD→RUB кнопкой ниже.")
    if fallback_rate_used:
        notes.append(f"ℹ️ Часть расходов KOSell записана в USD и пересчитана по курсу {_usd_rate()[0]:g} ₽. "
                     f"Задайте точный курс кнопкой ниже.")
    if fee_pct == 0:
        notes.append("ℹ️ Комиссия FunPay сейчас 0% — укажите свой процент кнопкой ниже, чтобы чистая прибыль была точной.")
    if notes:
        lines.append("")
        lines.extend(notes)
    return "\n".join(lines)


def tg_stats(call):
    period = call.data.split(":")[1] if ":" in call.data else "day"
    if period not in dict(_STAT_PERIODS):
        period = "day"
    fee = float(SETTINGS.get("fp_fee_percent") or 0)
    rate = float(SETTINGS.get("usd_rub_rate") or 0)
    kb = K()
    kb.row(*[B(("• " if k == period else "") + lbl, callback_data=f"{P}_stats:{k}") for k, lbl in _STAT_PERIODS[:2]])
    kb.row(*[B(("• " if k == period else "") + lbl, callback_data=f"{P}_stats:{k}") for k, lbl in _STAT_PERIODS[2:]])
    kb.row(B(f"💳 Комиссия FunPay: {fee:g}%", callback_data=f"{P}_stat_fee"),
           B(f"💱 Курс USD→RUB: {rate:g}" if rate else "💱 Курс USD→RUB: —", callback_data=f"{P}_stat_rate"))
    kb.row(B("🔄 Пересчитать расходы", callback_data=f"{P}_stat_recalc"))
    kb.row(B("🗑 Сбросить статистику", callback_data=f"{P}_stat_reset"))
    kb.row(_back_btn(f"{CBT.PLUGIN_SETTINGS}:{UUID}"))
    _edit(call, _stats_report(period), kb)


def _stat_recalc_run(chat_id, mid):
    done = skipped = 0
    failed = False
    try:
        api = _get_api()
        if api is None:
            failed = True
        else:
            by_name = {}
            for m in MAPPINGS:
                pid = m.get("product_id")
                if pid is None:
                    continue
                for nm in (m.get("product_name"), m.get("title_keyword")):
                    if nm:
                        by_name.setdefault(str(nm).strip().lower(), int(pid))
            with _stats_lock:
                events = list(STATS["events"])
            for e in events:
                if e.get("kind") not in ("rent", "extend", "bonus") or e.get("cost_src") == "calc":
                    continue
                pid = e.get("product_id") or by_name.get(str(e.get("game") or "").strip().lower())
                hours = int(e.get("hours") or 0)
                rub = _stat_cost_rub(api, pid, hours) if pid and hours else None
                if rub is None:
                    skipped += 1
                    continue
                e["cost_rub"] = rub
                e["cost_src"] = "recalc"
                e["product_id"] = int(pid)
                done += 1
            with _stats_lock:
                _save_json(STATS_FILE, STATS)
    except Exception as e:
        failed = True
        logger.error(f"{LP} stats recalc error: {e}", exc_info=True)
    finally:
        _ac_running["on"] = False
    kb = K()
    kb.row(_back_btn(f"{P}_stats:day"))
    if failed:
        _msg_edit(chat_id, mid, "❌ <b>Не удалось пересчитать расходы.</b>\n\nПроверьте API-ключ и логи плагина.", kb)
        return
    txt = f"✅ <b>Расходы пересчитаны</b>\n\nОбновлено событий: <b>{done}</b>"
    if skipped:
        txt += f"\nНе удалось определить товар или цену: <b>{skipped}</b>"
    txt += "\n\nДля старых событий взяты текущие цены KOSell, для новых заказов расход фиксируется в момент выдачи."
    _msg_edit(chat_id, mid, txt, kb)


def tg_stat_recalc(call):
    if _ac_running.get("on"):
        bot.answer_callback_query(call.id, "Сейчас выполняется другой процесс", show_alert=True)
        return
    if not _ac_begin("Пересчёт расходов…"):
        bot.answer_callback_query(call.id, "Сейчас выполняется другой процесс", show_alert=True)
        return
    try:
        bot.answer_callback_query(call.id, "⏳ Пересчитываю…")
    except Exception:
        pass
    _edit(call, "🔄 <b>Пересчитываю расходы…</b>\n\nЭто займёт немного времени.", None)
    threading.Thread(target=_stat_recalc_run, args=(call.message.chat.id, call.message.id), daemon=True).start()


def tg_stat_fee(call):
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_stat_fee")
    kb = K()
    kb.row(B("❌ Отмена", callback_data=f"{P}_stats:day"))
    _edit(call, "<b>💳 Комиссия FunPay</b>\n\nВведите процент комиссии, который FunPay удерживает с ваших продаж "
                "(число от 0 до 100, например <code>10</code>). Он используется для расчёта чистой прибыли:", kb)


def tg_stat_rate(call):
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_stat_rate")
    kb = K()
    kb.row(B("❌ Отмена", callback_data=f"{P}_stats:day"))
    _edit(call, "<b>💱 Курс USD → RUB</b>\n\nЕсли часть расходов KOSell идёт в долларах, укажите курс "
                "(сколько рублей за 1 USD, например <code>95</code>). Суммы в долларах пересчитываются по нему:", kb)


def tg_stat_reset(call):
    kb = K()
    kb.row(B("✅ Да, сбросить", callback_data=f"{P}_stat_resety"), B("❌ Нет", callback_data=f"{P}_stats:day"))
    _edit(call, "<b>🗑 Сбросить статистику?</b>\n\nВсе записи о выручке и расходах будут удалены без возможности восстановления.", kb)


def tg_stat_resety(call):
    with _stats_lock:
        STATS["events"] = []
        _save_json(STATS_FILE, STATS)
    tg_stats(type("C", (), {"data": f"{P}_stats:day", "message": call.message, "from_user": call.from_user,
                            "id": call.id})())


def tg_info(call):
    kb = K()
    kb.row(_back_btn(f"{P}_func"))
    _edit(call, PLUGIN_HELP_TEXT, kb)


def _update_banner() -> str:
    st = _update_state
    if st.get("pending_restart"):
        return (f"⬆️ <b>Доступна версия v{st.get('latest')}</b> — обновление загружено.\n"
                f"Нажмите «♻️ Перезапустить FPC», чтобы применить.\n\n")
    return ""


def tg_restart(call):
    try:
        bot.answer_callback_query(call.id, "Перезапуск FPC…")
    except Exception:
        pass
    try:
        bot.edit_message_text(f"<b>{LP}</b>\n♻️ Перезапускаю FPC, применяю обновление…",
                              call.message.chat.id, call.message.id, parse_mode="HTML")
    except Exception:
        pass
    try:
        from Utils.cardinal_tools import restart_program
        restart_program()
    except Exception as e:
        logger.error(f"{LP} restart error: {e}")
        try:
            bot.answer_callback_query(call.id, f"Не удалось перезапустить: {e}", show_alert=True)
        except Exception:
            pass


def _run_status_line() -> str:
    if not _ac_running.get("on"):
        return ""
    rt = _ac_running.get("title", "Процесс")
    rd, rtot = _ac_running.get("done", 0), _ac_running.get("total", 0)
    pct = int(rd * 100 / rtot) if rtot else 0
    rv, rc = _ac_running.get("verb", "Готово"), _ac_running.get("created", 0)
    return f"⏳ <b>{rt}</b> {pct}% · {rv}: {rc}/{rtot}"


_FUNC_TOGGLES = [
    ("auto_hide_no_stock", "Скрывать лоты: нет аккаунтов"),
    ("auto_hide_zero_balance", "Скрывать лоты: нет баланса"),
    ("auto_refund", "Авто-возврат при сбое выдачи"),
    ("review_bonus_enabled", "Бонус за отзыв"),
    ("notify_rental_end", "Сообщение об окончании аренды"),
    ("notify_sales", "Уведомлять о продажах"),
]


def tg_main(call):
    s = SETTINGS
    en = s.get("enabled")
    kb = K()
    if _ac_running.get("on"):
        kb.row(B(f"⏳ {_ac_running.get('title','Процесс')} — обновить", callback_data=f"{P}_main"))
    kb.row(B(f"{'🟢 Автовыдача: ВКЛ' if en else '🔴 Автовыдача: ВЫКЛ'}", callback_data=f"{P}_toggle:enabled"))
    if _update_state.get("pending_restart"):
        kb.row(B(f"♻️ Перезапустить FPC (обновление v{_update_state.get('latest')})", callback_data=f"{P}_restart"))
    kb.row(B("🔑 API ключ", callback_data=f"{P}_apikey"), B("💰 Баланс", callback_data=f"{P}_balance"))
    kb.row(B("🔗 Привязки лотов", callback_data=f"{P}_maps:{_page_of('maps')}"))
    kb.row(B("📦 Создание лотов", callback_data=f"{P}_ac"))
    kb.row(B("📊 Статистика", callback_data=f"{P}_stats:day"))
    kb.row(B("⚙️ Параметры", callback_data=f"{P}_params"), B("✏️ Тексты", callback_data=f"{P}_texts"))
    kb.row(B("🧩 Функции", callback_data=f"{P}_func"))
    kb.row(_back_btn(f"{CBT.EDIT_PLUGIN}:{UUID}:0"))

    key_set = "✅" if s.get("api_key") else "❌ не задан"
    status = _run_status_line()
    text = (
        f"<b>⚙️ KOSell Rent</b> <i>v{VERSION}</i>\n\n"
        + (_update_banner() or "")
        + (status + "\n\n" if status else "")
        + f"API ключ: {key_set}\n"
        f"Валюта оплаты KOSell: <b>{s.get('currency')}</b>\n"
        f"Привязок лотов: {len(MAPPINGS)}\n"
        f"Сейчас скрыто лотов: {len(HIDDEN)}"
    )
    _edit(call, text, kb)


def _msg_edit(chat_id, mid, text, kb=None):
    try:
        bot.edit_message_text(text, chat_id, mid, reply_markup=kb, parse_mode="HTML")
    except Exception as e:
        if "not modified" not in str(e).lower():
            logger.debug(f"{LP} msg_edit: {e}")


def _bulk_lots_run(chat_id, mid, enable: bool):
    seen, lots = set(), []
    for m in MAPPINGS:
        lid = str(m.get("lot_id") or "")
        if lid and lid not in seen:
            seen.add(lid)
            lots.append(lid)
    total = len(lots)
    ok = 0
    failed = []
    consecutive = 0
    aborted = False
    verb = "Включаю" if enable else "Выключаю"
    try:
        for i, lid in enumerate(lots, 1):
            if _set_lot_active(lid, enable):
                ok += 1
                consecutive = 0
                if enable:
                    HIDDEN.pop(lid, None)
                else:
                    HIDDEN[lid] = "manual"
            else:
                failed.append(lid)
                consecutive += 1
                if consecutive >= 3:
                    aborted = True
                    break
            time.sleep(0.4)
            if i % 10 == 0:
                save_hidden()
                _msg_edit(chat_id, mid, f"{'🟢' if enable else '🔴'} <b>{verb} лоты…</b>\n\n"
                                        f"<code>{_bar(i, total)}</code>")
    except Exception as e:
        logger.error(f"{LP} bulk lots error: {e}", exc_info=True)
    finally:
        save_hidden()
        _ac_running["on"] = False
    kb = K()
    kb.row(_back_btn(f"{P}_func"))
    txt = (f"{'🟢 <b>Лоты включены</b>' if enable else '🔴 <b>Лоты выключены</b>'}\n\n"
           f"Переключено: <b>{ok}</b> из {total}")
    if failed:
        txt += f"\n⚠️ Не удалось: {len(failed)} (" + ", ".join(failed[:10]) + (" …" if len(failed) > 10 else "") + ")"
    if aborted:
        txt += "\n⛔ Остановлено: три ошибки подряд (возможно, лимит запросов FunPay). Повторите позже."
    if enable:
        txt += ("\n\nЕсли включено «Скрывать лоты», лоты без аккаунтов или без баланса "
                "скроются снова при следующей проверке.")
    else:
        txt += "\n\nАвто-проверка не включит их обратно — включить можно кнопкой «🟢 Вкл лоты»."
    _msg_edit(chat_id, mid, txt, kb)


def _bulk_lots_start(call, enable: bool):
    if _ac_running.get("on"):
        bot.answer_callback_query(call.id, "Сейчас выполняется другой процесс", show_alert=True)
        return
    if not any(m.get("lot_id") for m in MAPPINGS):
        bot.answer_callback_query(call.id, "Нет привязанных лотов", show_alert=True)
        return
    if not _ac_begin("Включение лотов…" if enable else "Выключение лотов…"):
        bot.answer_callback_query(call.id, "Сейчас выполняется другой процесс", show_alert=True)
        return
    try:
        bot.answer_callback_query(call.id, "⏳ Запущено")
    except Exception:
        pass
    _edit(call, f"{'🟢 Включаю' if enable else '🔴 Выключаю'} лоты…\n\n<code>{_bar(0, 1)}</code>", None)
    threading.Thread(target=_bulk_lots_run, args=(call.message.chat.id, call.message.id, enable),
                     daemon=True).start()


def tg_lots_on(call):
    _bulk_lots_start(call, True)


def tg_lots_off(call):
    n = len({str(m.get("lot_id")) for m in MAPPINGS if m.get("lot_id")})
    kb = K()
    kb.row(B("✅ Да, выключить", callback_data=f"{P}_lots_off_yes"), B("❌ Отмена", callback_data=f"{P}_func"))
    _edit(call, f"❗️ <b>Выключить все лоты?</b>\n\nБудет отключено лотов на FunPay: <b>{n}</b>. "
                f"Они пропадут с продажи, пока вы не нажмёте «🟢 Вкл лоты».", kb)


def tg_lots_off_yes(call):
    _bulk_lots_start(call, False)


BACKUP_FORMAT = "kosell_rent_backup"

# Выгрузка на 561 игру вшита: /kosload работает без Telegram-документа и API.
_EMBEDDED_IMPORT = '{\n  "format": "kosell_rent_backup",\n  "schema": 1,\n  "plugin_version": "1.0.0",\n  "created_at": "2026-12-12T00:59:05+00:00",\n  "data": {\n    "settings": {\n      "enabled": "true",\n      "api_key": "",\n      "currency": "RUB",\n      "auto_hide_no_stock": "false",\n      "stock_check_sec": "900",\n      "fp_fee_percent": "16",\n      "usd_rub_rate": "0",\n      "auto_hide_zero_balance": "true",\n      "auto_refund": "true",\n      "review_bonus_enabled": "false",\n      "notify_sales": "true",\n      "friend_minutes": "10",\n      "review_bonus_hours": "0",\n      "review_bonus_min_stars": "5",\n      "balance_threshold": "0",\n      "notify_rental_end": "true",\n      "tz_offset_hours": "3",\n      "poll_sec": "60",\n      "extend_cooldown": "30",\n      "texts": "{\\"text_delivery\\": \\"🎮 Аккаунт выдан · {game}\\\\n━━━━━━━━━━━━━━\\\\n👤 Логин: {login}\\\\n🔑 Пароль: {password}\\\\n⏳ Срок аренды: {hours} ч.\\\\n🕒 Действует до: {expires}\\\\n━━━━━━━━━━━━━━\\\\n\\\\n🔐 Steam Guard код: !код {login}\\\\nПриятной игры! 🎉\\\\n━━━━━━━━━━━━━━\\", \\"text_extension\\": \\"🔄 Аренда продлена\\\\n━━━━━━━━━━━━━━\\\\n🎮 Игра: {game}\\\\n👤 Логин: {login}\\\\n➕ Добавлено: {hours} ч.\\\\n🕒 Новое окончание: {expires}\\\\n━━━━━━━━━━━━━━\\", \\"text_friend_activated\\": \\"🤝 Режим «Для друга» включён\\\\n━━━━━━━━━━━━━━\\\\n⏱ Действует: {minutes} мин.\\\\n━━━━━━━━━━━━━━\\\\n\\\\nОплатите лот ещё раз — бот выдаст новый отдельный аккаунт, а не продлит текущий.\\\\n━━━━━━━━━━━━━━\\", \\"text_friend_already\\": \\"🤝 Режим «Для друга» уже активен\\\\n━━━━━━━━━━━━━━\\\\n\\\\nОплатите лот — бот выдаст новый отдельный аккаунт.\\\\n━━━━━━━━━━━━━━\\", \\"text_code\\": \\"🔐 Steam Guard код\\\\n━━━━━━━━━━━━━━\\\\n👤 Логин: {login}\\\\n🔢 Код: {code}\\\\n⏳ Действует: ~{ttl} сек.\\\\n━━━━━━━━━━━━━━\\", \\"text_code_ask_login\\": \\"👥 У вас несколько аккаунтов\\\\n━━━━━━━━━━━━━━\\\\n{logins}\\\\n━━━━━━━━━━━━━━\\\\n\\\\nУкажите нужный логин: !код логин\\", \\"text_code_not_found\\": \\"❌ Активный аккаунт не найден\\\\n━━━━━━━━━━━━━━\\\\n\\\\nЕсли вы только что оплатили заказ — подождите минуту и повторите команду.\\\\n━━━━━━━━━━━━━━\\", \\"text_ask_which_account\\": \\"👥 Несколько аккаунтов · {game}\\\\n━━━━━━━━━━━━━━\\\\n{logins}\\\\n━━━━━━━━━━━━━━\\\\n\\\\nКакой продлить? Напишите: !прод логин\\", \\"text_extend_applied\\": \\"✅ Продление применено\\\\n━━━━━━━━━━━━━━\\\\n👤 Логин: {login}\\\\n➕ Добавлено: {hours} ч.\\\\n🕒 До: {expires}\\\\n━━━━━━━━━━━━━━\\", \\"text_extend_no_pending\\": \\"ℹ️ Нет ожидающих продлений\\\\n━━━━━━━━━━━━━━\\\\n\\\\nСначала купите лот, затем отправьте: !прод логин\\\\n━━━━━━━━━━━━━━\\", \\"text_review_bonus\\": \\"🎉 Спасибо за отзыв!\\\\n━━━━━━━━━━━━━━\\\\n🎁 Бонус: +{hours} ч. аренды\\\\n🕒 До: {expires}\\\\n━━━━━━━━━━━━━━\\", \\"text_partial\\": \\"⚠️ Выдача выполнена частично\\\\n━━━━━━━━━━━━━━\\\\n✅ Выдано: {delivered} из {ordered}\\\\n━━━━━━━━━━━━━━\\\\n\\\\nОстальные аккаунты временно недоступны — продавец уведомлён и довыдаст их в ближайшее время.\\\\n━━━━━━━━━━━━━━\\", \\"text_problem\\": \\"🔴 Что-то пошло не так\\\\n━━━━━━━━━━━━━━\\\\n\\\\nАвтоматическая обработка заказа не удалась. Продавец уже уведомлён и скоро вам поможет. Спасибо за ожидание!\\\\n━━━━━━━━━━━━━━\\", \\"text_rental_ended\\": \\"⌛️ Аренда завершена\\\\n━━━━━━━━━━━━━━\\\\n🎮 Игра: {game}\\\\n━━━━━━━━━━━━━━\\\\n\\\\nСпасибо, что выбрали нас! Если всё понравилось — оставьте, пожалуйста, отзыв 💚 Это помогает держать низкие цены. Ждём снова!\\\\n━━━━━━━━━━━━━━\\", \\"text_password_pending\\": \\"🎮 Аккаунт выдан · {game}\\\\n━━━━━━━━━━━━━━\\\\n👤 Логин: {login}\\\\n⏳ Срок аренды: {hours} ч.\\\\n━━━━━━━━━━━━━━\\\\n\\\\n🔐 Пароль ещё готовится — как только он будет получен, бот сразу пришлёт его сюда. Продавец уже уведомлён.\\\\n━━━━━━━━━━━━━━\\"}",\n      "map_url": "https://www.kosell.store/downloads/kosell_funpay_map.json",\n      "ac_usd_rub": "95.0",\n      "ac_subcat_cap": "15",\n      "ac_min_price": "120",\n      "ac_allow_sub_rub": "false",\n      "loss_fix_pct": "10",\n      "min_price_migrated": "true",\n      "ac_template": "{\\"durations\\": [1, 2, 3, 6, 12, 24], \\"summary_ru\\": \\"🟩 АВТОВЫДАЧА 🌿 АРЕНДА KOSGAME STEAM 🌿 KOSTIME\\", \\"summary_en\\": \\"🟩 AUTO-DELIVERY 🌿 KOSGAME STEAM RENTAL 🌿 KOSTIME\\", \\"desc_ru\\": \\"Аккаунт Steam для игры KOSGAME. Время аренды: KOSTIME. Выдача автоматическая.\\\\n\\\\nКоманды покупателя:\\\\n• !код логин — прислать актуальный код Steam Guard для выданного аккаунта.\\\\n• !прод логин — продлить аренду этого же аккаунта (после повторной оплаты лота).\\\\n• !friend — режим «для друга».\\\\n\\\\nКак работает !friend:\\\\nПо умолчанию повторная оплата лота продлевает текущий аккаунт — то же время на том же аккаунте. Команда !friend на несколько минут включает режим, при котором следующая оплата выдаёт новый отдельный аккаунт, а не продлевает старый. Это нужно, если хотят играть вдвоём (себе и другу) или взять второй аккаунт параллельно.\\\\n\\\\nПорядок:\\\\n1) Напишите !friend.\\\\n2) Оплатите лот ещё раз в течение окна (по умолчанию ~10 минут).\\\\n3) Бот выдаст второй аккаунт.\\\\n\\\\nОкно настраивается в параметрах плагина.\\", \\"desc_en\\": \\"Steam account for KOSGAME. Rental time: KOSTIME. Automatic delivery.\\\\n\\\\nBuyer commands:\\\\n• !код <login> — send the current Steam Guard code for the issued account.\\\\n• !прод <login> — extend the rental of the same account (after re-paying the lot).\\\\n• !friend — “for a friend” mode.\\\\n\\\\nHow !friend works:\\\\nBy default, if the buyer pays for the lot again, the bot extends the current account — the same rental time on the same account. The !friend command enables, for a few minutes, a mode in which the next payment issues a new separate account instead of extending the old one. This is needed when buyers want to play together (for themselves and a friend) or take a second account in parallel.\\\\n\\\\nProcedure:\\\\n1) Send !friend.\\\\n2) Pay for the lot again within the window (by default ~10 minutes).\\\\n3) The bot will issue a second account.\\\\n\\\\nThe window is configured in the plugin settings.\\", \\"price_mode\\": \\"fixed\\", \\"markup_percent\\": 300.0, \\"fixed_public_rub\\": 120, \\"fixed_prices\\": {\\"1\\": 120, \\"2\\": 120, \\"3\\": 120, \\"6\\": 180, \\"12\\": 250, \\"24\\": 400}, \\"usd_rub\\": 95.0, \\"min_price\\": 120}",\n      "ac_debug": "false"\n    },\n    "mappings": [\n      {\n        "product_id": 55,\n        "product_name": "Killing Floor 3 - Elite Nightfall Edition",\n        "game_name": "Killing Floor 3 - Elite Nightfall Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 148,\n        "product_name": "Slay the Spire 2",\n        "game_name": "Slay the Spire 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 846,\n        "product_name": "WheelMates",\n        "game_name": "WheelMates",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 13\n      },\n      {\n        "product_id": 790,\n        "product_name": "Little Nightmares Complete Edition",\n        "game_name": "Little Nightmares Complete Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 828,\n        "product_name": "Assassin\'s Creed Syndicate Gold",\n        "game_name": "Assassin\'s Creed Syndicate Gold",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 938,\n        "product_name": "We Were Here Tomorrow",\n        "game_name": "We Were Here Tomorrow",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 1037,\n        "product_name": "Alterum",\n        "game_name": "Alterum",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 184,\n        "product_name": "Total War: WARHAMMER III",\n        "game_name": "Total War: WARHAMMER III",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 87,\n        "product_name": "Liar\'s Bar",\n        "game_name": "Liar\'s Bar",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 51,\n        "product_name": "Forza Horizon 5 - Premium Edition",\n        "game_name": "Forza Horizon 5 - Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 272,\n        "product_name": "The Witcher 3: Wild Hunt — Complete Edition",\n        "game_name": "The Witcher 3: Wild Hunt — Complete Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 12\n      },\n      {\n        "product_id": 781,\n        "product_name": "Marvel’s Spider-Man Remastered",\n        "game_name": "Marvel’s Spider-Man Remastered",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 1091,\n        "product_name": "Mafia III: Definitive Edition",\n        "game_name": "Mafia III: Definitive Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 951,\n        "product_name": "Mycopunk",\n        "game_name": "Mycopunk",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 839,\n        "product_name": "Fell & Sell",\n        "game_name": "Fell & Sell",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 70,\n        "product_name": "Sid Meier\'s Civilization VII - Settler\'s Edition",\n        "game_name": "Sid Meier\'s Civilization VII - Settler\'s Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 1075,\n        "product_name": "Battlefield™ V",\n        "game_name": "Battlefield™ V",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 190,\n        "product_name": "Minecraft Dungeons (Full DLC)",\n        "game_name": "Minecraft Dungeons (Full DLC)",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 12\n      },\n      {\n        "product_id": 867,\n        "product_name": "SILENT HILL: Townfall",\n        "game_name": "SILENT HILL: Townfall",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 874,\n        "product_name": "Ori and the Will of the Wisps",\n        "game_name": "Ori and the Will of the Wisps",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 278,\n        "product_name": "Airport Security Sucks!",\n        "game_name": "Airport Security Sucks!",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 946,\n        "product_name": "GONE Fishing",\n        "game_name": "GONE Fishing",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 176,\n        "product_name": "House Flipper 2",\n        "game_name": "House Flipper 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 309,\n        "product_name": "Frostpunk 2: Deluxe Edition",\n        "game_name": "Frostpunk 2: Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 849,\n        "product_name": "Friendly Steps",\n        "game_name": "Friendly Steps",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 17\n      },\n      {\n        "product_id": 22,\n        "product_name": "F1 25",\n        "game_name": "F1 25",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 12\n      },\n      {\n        "product_id": 1067,\n        "product_name": "Call of Duty®: Black Ops 6",\n        "game_name": "Call of Duty®: Black Ops 6",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 156,\n        "product_name": "Resident Evil Revelations",\n        "game_name": "Resident Evil Revelations",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 1096,\n        "product_name": "Battlefield 4™ Premium Edition",\n        "game_name": "Battlefield 4™ Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 888,\n        "product_name": "Clive Barker\'s Hellraiser: Revival Deluxe Edition",\n        "game_name": "Clive Barker\'s Hellraiser: Revival Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 791,\n        "product_name": "Sephiria",\n        "game_name": "Sephiria",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 940,\n        "product_name": "Escape from Playtime",\n        "game_name": "Escape from Playtime",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 390,\n        "product_name": "Victoria 3",\n        "game_name": "Victoria 3",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 173,\n        "product_name": "Astroneer: Ultimate Edition",\n        "game_name": "Astroneer: Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 269,\n        "product_name": "Backrooms: Escape Together",\n        "game_name": "Backrooms: Escape Together",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 261,\n        "product_name": "Assetto Corsa",\n        "game_name": "Assetto Corsa",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 16\n      },\n      {\n        "product_id": 42,\n        "product_name": "STORROR Parkour PRO",\n        "game_name": "STORROR Parkour PRO",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 189,\n        "product_name": "Crusader Kings III: Starter Edition",\n        "game_name": "Crusader Kings III: Starter Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 876,\n        "product_name": "Nivalis Nights",\n        "game_name": "Nivalis Nights",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 161,\n        "product_name": "Europa Universalis V: Premium Edition",\n        "game_name": "Europa Universalis V: Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 117,\n        "product_name": "Warhammer 40,000: Dawn of War - Definitive Edition",\n        "game_name": "Warhammer 40,000: Dawn of War - Definitive Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 40,\n        "product_name": "Age of Mythology: Retold Premium Edition",\n        "game_name": "Age of Mythology: Retold Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 257,\n        "product_name": "Gothic 1 Remake",\n        "game_name": "Gothic 1 Remake",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 15\n      },\n      {\n        "product_id": 43,\n        "product_name": "Undisputed",\n        "game_name": "Undisputed",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 120,\n        "product_name": "The Crew Motorfest - Deluxe Edition",\n        "game_name": "The Crew Motorfest - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 802,\n        "product_name": "Fields of Mistria",\n        "game_name": "Fields of Mistria",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 1090,\n        "product_name": "Two Point Museum: Explorer Edition",\n        "game_name": "Two Point Museum: Explorer Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 815,\n        "product_name": "HITMAN World of Assassination Deluxe Edition",\n        "game_name": "HITMAN World of Assassination Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 187,\n        "product_name": "Farming Simulator 22",\n        "game_name": "Farming Simulator 22",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 794,\n        "product_name": "Beast of Reincarnation - Deluxe Edition",\n        "game_name": "Beast of Reincarnation - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 349,\n        "product_name": "SILENT HILL 2 - Digital Deluxe",\n        "game_name": "SILENT HILL 2 - Digital Deluxe",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 57,\n        "product_name": "Little Nightmares III - Deluxe Edition",\n        "game_name": "Little Nightmares III - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 19,\n        "product_name": "The Outlast Trials",\n        "game_name": "The Outlast Trials",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 36\n      },\n      {\n        "product_id": 160,\n        "product_name": "Football Manager 26",\n        "game_name": "Football Manager 26",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 18\n      },\n      {\n        "product_id": 1150,\n        "product_name": "UNCHARTED™: Legacy of Thieves Collection",\n        "game_name": "UNCHARTED™: Legacy of Thieves Collection",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 824,\n        "product_name": "Pax Autocratica",\n        "game_name": "Pax Autocratica",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 242,\n        "product_name": "LEGO Batman: Legacy of the Dark Knight - Deluxe Edition",\n        "game_name": "LEGO Batman: Legacy of the Dark Knight - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 12\n      },\n      {\n        "product_id": 357,\n        "product_name": "Manor Lords",\n        "game_name": "Manor Lords",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 331,\n        "product_name": "DAVE THE DIVER Collection",\n        "game_name": "DAVE THE DIVER Collection",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 266,\n        "product_name": "Killer Bean",\n        "game_name": "Killer Bean",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 315,\n        "product_name": "Stellaris: Anniversary Edition",\n        "game_name": "Stellaris: Anniversary Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 307,\n        "product_name": "Blasphemous 2 - Complete Sacrament Edition",\n        "game_name": "Blasphemous 2 - Complete Sacrament Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 366,\n        "product_name": "SpiritVale",\n        "game_name": "SpiritVale",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 841,\n        "product_name": "Mall Rivals",\n        "game_name": "Mall Rivals",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 91,\n        "product_name": "Car Service Together",\n        "game_name": "Car Service Together",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 803,\n        "product_name": "IRON NEST: Heavy Turret Simulator",\n        "game_name": "IRON NEST: Heavy Turret Simulator",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 305,\n        "product_name": "Witchfire",\n        "game_name": "Witchfire",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 54,\n        "product_name": "HELLDIVERS 2",\n        "game_name": "HELLDIVERS 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 20\n      },\n      {\n        "product_id": 29,\n        "product_name": "PEAK",\n        "game_name": "PEAK",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 35\n      },\n      {\n        "product_id": 4,\n        "product_name": "Schedule I",\n        "game_name": "Schedule I",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 54\n      },\n      {\n        "product_id": 181,\n        "product_name": "Super Battle Golf",\n        "game_name": "Super Battle Golf",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 96,\n        "product_name": "Subnautica",\n        "game_name": "Subnautica",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 201,\n        "product_name": "The Spell Brigade",\n        "game_name": "The Spell Brigade",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 844,\n        "product_name": "Dragon\'s Dogma 2",\n        "game_name": "Dragon\'s Dogma 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 10,\n        "product_name": "Phasmophobia",\n        "game_name": "Phasmophobia",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 35,\n        "product_name": "Stardew Valley",\n        "game_name": "Stardew Valley",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 6,\n        "product_name": "Red Dead Redemption 2",\n        "game_name": "Red Dead Redemption 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 107,\n        "product_name": "Anno 117: Pax Romana Gold Edition",\n        "game_name": "Anno 117: Pax Romana Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 963,\n        "product_name": "Deadly Days: Roadtrip",\n        "game_name": "Deadly Days: Roadtrip",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 220,\n        "product_name": "Killing Floor 2 - Ultimate Edition",\n        "game_name": "Killing Floor 2 - Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 86,\n        "product_name": "Bodycam",\n        "game_name": "Bodycam",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 139\n      },\n      {\n        "product_id": 822,\n        "product_name": "No More Room in Hell 2",\n        "game_name": "No More Room in Hell 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 823,\n        "product_name": "Doloc Town",\n        "game_name": "Doloc Town",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 1058,\n        "product_name": "WARNO",\n        "game_name": "WARNO",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 219,\n        "product_name": "Forza Horizon 6 - Premium Edition",\n        "game_name": "Forza Horizon 6 - Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 26\n      },\n      {\n        "product_id": 241,\n        "product_name": "Old World",\n        "game_name": "Old World",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 175,\n        "product_name": "EverSiege: Untold Ages",\n        "game_name": "EverSiege: Untold Ages",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 363,\n        "product_name": "A Plague Tale: Requiem",\n        "game_name": "A Plague Tale: Requiem",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 285,\n        "product_name": "Trailmakers",\n        "game_name": "Trailmakers",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 50,\n        "product_name": "Enshrouded",\n        "game_name": "Enshrouded",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 231,\n        "product_name": "Buckshot Roulette",\n        "game_name": "Buckshot Roulette",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 66,\n        "product_name": "Remnant II - Ultimate Edition",\n        "game_name": "Remnant II - Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 340,\n        "product_name": "Lay of the Land",\n        "game_name": "Lay of the Land",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 873,\n        "product_name": "Transport Fever 3 - Deluxe Edition",\n        "game_name": "Transport Fever 3 - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 356,\n        "product_name": "S.T.A.L.K.E.R. 2: Heart of Chornobyl - Ultimate Edition",\n        "game_name": "S.T.A.L.K.E.R. 2: Heart of Chornobyl - Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 13,\n        "product_name": "Terraria",\n        "game_name": "Terraria",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 391,\n        "product_name": "Anno 1800 - Definitive Annoversary",\n        "game_name": "Anno 1800 - Definitive Annoversary",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 368,\n        "product_name": "CODE VEIN II Ultimate Edition",\n        "game_name": "CODE VEIN II Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 75,\n        "product_name": "V Rising",\n        "game_name": "V Rising",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 246,\n        "product_name": "Green Hell",\n        "game_name": "Green Hell",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 166,\n        "product_name": "Project Zomboid",\n        "game_name": "Project Zomboid",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 344,\n        "product_name": "Esports Manager 2026",\n        "game_name": "Esports Manager 2026",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 906,\n        "product_name": "Deep Dish Dungeon",\n        "game_name": "Deep Dish Dungeon",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 142,\n        "product_name": "GTFO",\n        "game_name": "GTFO",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 1078,\n        "product_name": "Walk of Life",\n        "game_name": "Walk of Life",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 152,\n        "product_name": "ELDEN RING NIGHTREIGN - Deluxe Edition",\n        "game_name": "ELDEN RING NIGHTREIGN - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 872,\n        "product_name": "EA SPORTS FC 27",\n        "game_name": "EA SPORTS FC 27",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 15\n      },\n      {\n        "product_id": 355,\n        "product_name": "Ascend to ZERO - DELUXE EDITION",\n        "game_name": "Ascend to ZERO - DELUXE EDITION",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 792,\n        "product_name": "Corsair Cove",\n        "game_name": "Corsair Cove",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 222,\n        "product_name": "Deep Rock Galactic: Rogue Core",\n        "game_name": "Deep Rock Galactic: Rogue Core",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 896,\n        "product_name": "Gears of War: E-Day",\n        "game_name": "Gears of War: E-Day",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 38,\n        "product_name": "Factorio + Space Age (DLC)",\n        "game_name": "Factorio + Space Age (DLC)",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 359,\n        "product_name": "DEATH STRANDING 2: ON THE BEACH - Digital Deluxe Edition",\n        "game_name": "DEATH STRANDING 2: ON THE BEACH - Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 193,\n        "product_name": "Lords of the Fallen Deluxe Edition",\n        "game_name": "Lords of the Fallen Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 164,\n        "product_name": "Last Epoch",\n        "game_name": "Last Epoch",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 777,\n        "product_name": "DOOM: The Dark Ages - Premium Edition",\n        "game_name": "DOOM: The Dark Ages - Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 217,\n        "product_name": "Directive 8020 - Deluxe Edition",\n        "game_name": "Directive 8020 - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 787,\n        "product_name": "Machine Party",\n        "game_name": "Machine Party",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 29\n      },\n      {\n        "product_id": 1087,\n        "product_name": "Mass Effect™ Legendary Edition",\n        "game_name": "Mass Effect™ Legendary Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 186,\n        "product_name": "Age of Empires IV: Ultimate Bundle",\n        "game_name": "Age of Empires IV: Ultimate Bundle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 709,\n        "product_name": "ELDEN RING Shadow of the Erdtree Deluxe Edition",\n        "game_name": "ELDEN RING Shadow of the Erdtree Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 47,\n        "product_name": "Dead Island 2 - Ultimate Edition",\n        "game_name": "Dead Island 2 - Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 886,\n        "product_name": "Hood Warfare 2",\n        "game_name": "Hood Warfare 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 177,\n        "product_name": "Super Bunny Man",\n        "game_name": "Super Bunny Man",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 182,\n        "product_name": "Ultimate Chicken Horse",\n        "game_name": "Ultimate Chicken Horse",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 810,\n        "product_name": "GRAIN ROT",\n        "game_name": "GRAIN ROT",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 19\n      },\n      {\n        "product_id": 779,\n        "product_name": "Plants vs. Zombies™: Replanted",\n        "game_name": "Plants vs. Zombies™: Replanted",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 18,\n        "product_name": "Arma Reforger",\n        "game_name": "Arma Reforger",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 145,\n        "product_name": "Escape the Backrooms",\n        "game_name": "Escape the Backrooms",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 18\n      },\n      {\n        "product_id": 811,\n        "product_name": "Cast n Chill",\n        "game_name": "Cast n Chill",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 143,\n        "product_name": "We Were Here Forever",\n        "game_name": "We Were Here Forever",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 58,\n        "product_name": "MIMESIS",\n        "game_name": "MIMESIS",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 27\n      },\n      {\n        "product_id": 228,\n        "product_name": "Mortal Kombat 1 - Premium Edition",\n        "game_name": "Mortal Kombat 1 - Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 14\n      },\n      {\n        "product_id": 814,\n        "product_name": "BlazBlue Entropy Effect Deluxe Edition",\n        "game_name": "BlazBlue Entropy Effect Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 850,\n        "product_name": "Bus Simulator 27",\n        "game_name": "Bus Simulator 27",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 294,\n        "product_name": "Sonic Racing: CrossWorlds - Digital Deluxe Edition",\n        "game_name": "Sonic Racing: CrossWorlds - Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 1081,\n        "product_name": "Melvor Idle 2: A RuneScape Adventure",\n        "game_name": "Melvor Idle 2: A RuneScape Adventure",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 229,\n        "product_name": "Bread & Fred",\n        "game_name": "Bread & Fred",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 304,\n        "product_name": "Horizon Forbidden West™ Complete Edition",\n        "game_name": "Horizon Forbidden West™ Complete Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 788,\n        "product_name": "Sir, We Have an Orc Problem",\n        "game_name": "Sir, We Have an Orc Problem",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 52,\n        "product_name": "Ghost of Tsushima DIRECTOR\'S CUT",\n        "game_name": "Ghost of Tsushima DIRECTOR\'S CUT",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 258,\n        "product_name": "Assassin\'s Creed Shadows - Premium Edition",\n        "game_name": "Assassin\'s Creed Shadows - Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 853,\n        "product_name": "Mewgenics",\n        "game_name": "Mewgenics",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 341,\n        "product_name": "Storage Hunter",\n        "game_name": "Storage Hunter",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 1050,\n        "product_name": "Slotbound",\n        "game_name": "Slotbound",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 900,\n        "product_name": "Valor Mortis",\n        "game_name": "Valor Mortis",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 84,\n        "product_name": "Dying Light 2: Stay Human Digital Extras Edition",\n        "game_name": "Dying Light 2: Stay Human Digital Extras Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 170,\n        "product_name": "Monster Hunter Rise + Sunbreak",\n        "game_name": "Monster Hunter Rise + Sunbreak",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 712,\n        "product_name": "Clair Obscur: Expedition 33 Deluxe Edition",\n        "game_name": "Clair Obscur: Expedition 33 Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 799,\n        "product_name": "Lies of P: Overture Bundle",\n        "game_name": "Lies of P: Overture Bundle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 192,\n        "product_name": "FOR HONOR – Ultimate Edition",\n        "game_name": "FOR HONOR – Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 10\n      },\n      {\n        "product_id": 276,\n        "product_name": "Metro Exodus - Gold Edition",\n        "game_name": "Metro Exodus - Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 101,\n        "product_name": "The Midnight Walkers",\n        "game_name": "The Midnight Walkers",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 69,\n        "product_name": "Satisfactory",\n        "game_name": "Satisfactory",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 1059,\n        "product_name": "Sniper Elite 5",\n        "game_name": "Sniper Elite 5",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 878,\n        "product_name": "Sekiro: Shadows Die Twice",\n        "game_name": "Sekiro: Shadows Die Twice",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 1044,\n        "product_name": "Warhammer Survivors",\n        "game_name": "Warhammer Survivors",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 320,\n        "product_name": "RuneScape: Dragonwilds",\n        "game_name": "RuneScape: Dragonwilds",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 1062,\n        "product_name": "Tom Clancy\'s Ghost Recon® Wildlands",\n        "game_name": "Tom Clancy\'s Ghost Recon® Wildlands",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 942,\n        "product_name": "FINAL FANTASY RESONANCE Digital Deluxe Edition",\n        "game_name": "FINAL FANTASY RESONANCE Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 375,\n        "product_name": "Pathogenic",\n        "game_name": "Pathogenic",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 97,\n        "product_name": "Subnautica: Below Zero",\n        "game_name": "Subnautica: Below Zero",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 108,\n        "product_name": "Avatar: Frontiers of Pandora — Complete Edition",\n        "game_name": "Avatar: Frontiers of Pandora — Complete Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 59,\n        "product_name": "Mortal Kombat 11 - Ultimate",\n        "game_name": "Mortal Kombat 11 - Ultimate",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 782,\n        "product_name": "Marvel\'s Spider-Man 2 Digital Deluxe Edition",\n        "game_name": "Marvel\'s Spider-Man 2 Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 1079,\n        "product_name": "Stellar Blade™ Complete Edition",\n        "game_name": "Stellar Blade™ Complete Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 329,\n        "product_name": "Barony",\n        "game_name": "Barony",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 11,\n        "product_name": "Garry\'s Mod",\n        "game_name": "Garry\'s Mod",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 44,\n        "product_name": "BeamNG.drive",\n        "game_name": "BeamNG.drive",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 50\n      },\n      {\n        "product_id": 1152,\n        "product_name": "Hunger",\n        "game_name": "Hunger",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 22\n      },\n      {\n        "product_id": 821,\n        "product_name": "Shin Megami Tensei V: Vengeance Digital Deluxe Edition",\n        "game_name": "Shin Megami Tensei V: Vengeance Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 816,\n        "product_name": "Wolfenstein II: The New Colossus Digital Deluxe Edition",\n        "game_name": "Wolfenstein II: The New Colossus Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 153,\n        "product_name": "Teardown: Ultimate Edition",\n        "game_name": "Teardown: Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 10\n      },\n      {\n        "product_id": 778,\n        "product_name": "Dispatch",\n        "game_name": "Dispatch",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 1094,\n        "product_name": "DARK SOULS: REMASTERED",\n        "game_name": "DARK SOULS: REMASTERED",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 1022,\n        "product_name": "Football Manager 27",\n        "game_name": "Football Manager 27",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 279,\n        "product_name": "MECCHA CHAMELEON",\n        "game_name": "MECCHA CHAMELEON",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 236\n      },\n      {\n        "product_id": 214,\n        "product_name": "Need for Speed Heat",\n        "game_name": "Need for Speed Heat",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 847,\n        "product_name": "Twisted Party",\n        "game_name": "Twisted Party",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 9,\n        "product_name": "Valheim",\n        "game_name": "Valheim",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 59\n      },\n      {\n        "product_id": 903,\n        "product_name": "Castlevania: Belmont\'s Curse Midnight Edition",\n        "game_name": "Castlevania: Belmont\'s Curse Midnight Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 897,\n        "product_name": "over the hill",\n        "game_name": "over the hill",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 16\n      },\n      {\n        "product_id": 85,\n        "product_name": "Dying Light: Definitive 10th Anniversary Edition",\n        "game_name": "Dying Light: Definitive 10th Anniversary Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 945,\n        "product_name": "Moon Sweepers",\n        "game_name": "Moon Sweepers",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 948,\n        "product_name": "REKA",\n        "game_name": "REKA",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 95,\n        "product_name": "The Isle",\n        "game_name": "The Isle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 281,\n        "product_name": "Fears to Fathom - Scratch Creek",\n        "game_name": "Fears to Fathom - Scratch Creek",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 35\n      },\n      {\n        "product_id": 1041,\n        "product_name": "Find The Needle",\n        "game_name": "Find The Needle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 259,\n        "product_name": "Grounded",\n        "game_name": "Grounded",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 965,\n        "product_name": "FINALS WEEK",\n        "game_name": "FINALS WEEK",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 14\n      },\n      {\n        "product_id": 172,\n        "product_name": "Farming Simulator 25",\n        "game_name": "Farming Simulator 25",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 840,\n        "product_name": "STAR WARS Zero Company",\n        "game_name": "STAR WARS Zero Company",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 30,\n        "product_name": "R.E.P.O.",\n        "game_name": "R.E.P.O.",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 15\n      },\n      {\n        "product_id": 288,\n        "product_name": "Cities: Skylines II - Ultimate Edition",\n        "game_name": "Cities: Skylines II - Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 21,\n        "product_name": "StarRupture",\n        "game_name": "StarRupture",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 1038,\n        "product_name": "DREADMOOR",\n        "game_name": "DREADMOOR",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 3,\n        "product_name": "EA SPORTS FC 26",\n        "game_name": "EA SPORTS FC 26",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 39\n      },\n      {\n        "product_id": 936,\n        "product_name": "Wallpaper Engine",\n        "game_name": "Wallpaper Engine",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 324,\n        "product_name": "Cookie Clicker",\n        "game_name": "Cookie Clicker",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 249,\n        "product_name": "Ravenswatch",\n        "game_name": "Ravenswatch",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 255,\n        "product_name": "Gang Beasts",\n        "game_name": "Gang Beasts",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 165,\n        "product_name": "The Forest",\n        "game_name": "The Forest",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 20\n      },\n      {\n        "product_id": 56,\n        "product_name": "Kingdom Come: Deliverance II - Royal Edition",\n        "game_name": "Kingdom Come: Deliverance II - Royal Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 151,\n        "product_name": "Solo Leveling:ARISE OVERDRIVE - Deluxe Edition",\n        "game_name": "Solo Leveling:ARISE OVERDRIVE - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 209,\n        "product_name": "John Carpenter\'s Toxic Commando",\n        "game_name": "John Carpenter\'s Toxic Commando",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 296,\n        "product_name": "Jagged Alliance 3",\n        "game_name": "Jagged Alliance 3",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 74,\n        "product_name": "Titan Quest II",\n        "game_name": "Titan Quest II",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 937,\n        "product_name": "Vein",\n        "game_name": "Vein",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 894,\n        "product_name": "Neon Abyss 2",\n        "game_name": "Neon Abyss 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 868,\n        "product_name": "DISCIPLINE SIMULATOR",\n        "game_name": "DISCIPLINE SIMULATOR",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 245,\n        "product_name": "Ranch Simulator: Gold Edition",\n        "game_name": "Ranch Simulator: Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 205,\n        "product_name": "Barotrauma",\n        "game_name": "Barotrauma",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 947,\n        "product_name": "CRACK",\n        "game_name": "CRACK",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 12\n      },\n      {\n        "product_id": 67,\n        "product_name": "Ready or Not",\n        "game_name": "Ready or Not",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 41\n      },\n      {\n        "product_id": 1084,\n        "product_name": "Unravel Two",\n        "game_name": "Unravel Two",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 325,\n        "product_name": "Total War: WARHAMMER II",\n        "game_name": "Total War: WARHAMMER II",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 895,\n        "product_name": "Invokyr",\n        "game_name": "Invokyr",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 19\n      },\n      {\n        "product_id": 1060,\n        "product_name": "For The King II",\n        "game_name": "For The King II",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 904,\n        "product_name": "Chained Beasts",\n        "game_name": "Chained Beasts",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 387,\n        "product_name": "Halo: Campaign Evolved - Premium Edition",\n        "game_name": "Halo: Campaign Evolved - Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 783,\n        "product_name": "Marvel\'s Spider-Man: Miles Morales",\n        "game_name": "Marvel\'s Spider-Man: Miles Morales",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 1017,\n        "product_name": "Call of Duty®: Modern Warfare® III",\n        "game_name": "Call of Duty®: Modern Warfare® III",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 334,\n        "product_name": "Hollow Knight",\n        "game_name": "Hollow Knight",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 144,\n        "product_name": "Zombie Army 4: Dead War",\n        "game_name": "Zombie Army 4: Dead War",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 1071,\n        "product_name": "Call of Duty®: Modern Warfare® Remastered (2017)",\n        "game_name": "Call of Duty®: Modern Warfare® Remastered (2017)",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 39,\n        "product_name": "7 Days to Die",\n        "game_name": "7 Days to Die",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 168,\n        "product_name": "Monster Hunter World: Iceborne Master Edition",\n        "game_name": "Monster Hunter World: Iceborne Master Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 287,\n        "product_name": "DRAGON BALL: Sparking! ZERO - Ultimate Edition",\n        "game_name": "DRAGON BALL: Sparking! ZERO - Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 167,\n        "product_name": "Monster Hunter Wilds Premium Deluxe Edition",\n        "game_name": "Monster Hunter Wilds Premium Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 312,\n        "product_name": "Miside",\n        "game_name": "Miside",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 1151,\n        "product_name": "Warhammer 40,000: Dawn of War IV",\n        "game_name": "Warhammer 40,000: Dawn of War IV",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 862,\n        "product_name": "Happy Wheels",\n        "game_name": "Happy Wheels",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 277,\n        "product_name": "Metro 2033 Redux",\n        "game_name": "Metro 2033 Redux",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 300,\n        "product_name": "FINAL FANTASY XVI - COMPLETE EDITION",\n        "game_name": "FINAL FANTASY XVI - COMPLETE EDITION",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 317,\n        "product_name": "Titanfall 2",\n        "game_name": "Titanfall 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 284,\n        "product_name": "Dome Keeper",\n        "game_name": "Dome Keeper",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 793,\n        "product_name": "Crimson Desert Deluxe Edition",\n        "game_name": "Crimson Desert Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 194,\n        "product_name": "Far Far West",\n        "game_name": "Far Far West",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 360,\n        "product_name": "Funnel Runners",\n        "game_name": "Funnel Runners",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 16\n      },\n      {\n        "product_id": 99,\n        "product_name": "Bellwright",\n        "game_name": "Bellwright",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 1035,\n        "product_name": "Railway Empire 2",\n        "game_name": "Railway Empire 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 367,\n        "product_name": "Goat Simulator 3 – Starter Edition",\n        "game_name": "Goat Simulator 3 – Starter Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 883,\n        "product_name": "STAR WARS: Galactic Racer",\n        "game_name": "STAR WARS: Galactic Racer",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 374,\n        "product_name": "Pummel Party",\n        "game_name": "Pummel Party",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 1073,\n        "product_name": "Call to Arms - Gates of Hell: Ostfront",\n        "game_name": "Call to Arms - Gates of Hell: Ostfront",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 41,\n        "product_name": "Age of Darkness: Final Stand",\n        "game_name": "Age of Darkness: Final Stand",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 206,\n        "product_name": "Content Warning",\n        "game_name": "Content Warning",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 46,\n        "product_name": "Borderlands 4 - Super Deluxe Edition",\n        "game_name": "Borderlands 4 - Super Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 21\n      },\n      {\n        "product_id": 224,\n        "product_name": "PAYDAY 2",\n        "game_name": "PAYDAY 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 32,\n        "product_name": "RV There Yet?",\n        "game_name": "RV There Yet?",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 26\n      },\n      {\n        "product_id": 53,\n        "product_name": "Hearts of Iron IV - General Edition",\n        "game_name": "Hearts of Iron IV - General Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 15\n      },\n      {\n        "product_id": 336,\n        "product_name": "Oxygen Not Included",\n        "game_name": "Oxygen Not Included",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 318,\n        "product_name": "Scrap Mechanic",\n        "game_name": "Scrap Mechanic",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 275,\n        "product_name": "Atomic Heart - Ultimate Edition",\n        "game_name": "Atomic Heart - Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 247,\n        "product_name": "007 First Light",\n        "game_name": "007 First Light",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 260,\n        "product_name": "Forza Motorsport - Premium Edition",\n        "game_name": "Forza Motorsport - Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 354,\n        "product_name": "A Game About Chopping Trees",\n        "game_name": "A Game About Chopping Trees",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 139,\n        "product_name": "Desynced",\n        "game_name": "Desynced",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 12,\n        "product_name": "Sons Of The Forest",\n        "game_name": "Sons Of The Forest",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 33\n      },\n      {\n        "product_id": 293,\n        "product_name": "SONICSHADOW GENERATIONS - DIGITAL DELUXE EDITION",\n        "game_name": "SONICSHADOW GENERATIONS - DIGITAL DELUXE EDITION",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 869,\n        "product_name": "CONTROL Resonant",\n        "game_name": "CONTROL Resonant",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 864,\n        "product_name": "Graveyard Keeper 2",\n        "game_name": "Graveyard Keeper 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 154,\n        "product_name": "RimWorld",\n        "game_name": "RimWorld",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 825,\n        "product_name": "Metaphor: ReFantazio - Atlus 35th Digital Anniversary Edition",\n        "game_name": "Metaphor: ReFantazio - Atlus 35th Digital Anniversary Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 234,\n        "product_name": "Ember Knights",\n        "game_name": "Ember Knights",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 316,\n        "product_name": "Hard Truck 2: King of the Road",\n        "game_name": "Hard Truck 2: King of the Road",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 899,\n        "product_name": "Planet Zoo 2: Deluxe Edition",\n        "game_name": "Planet Zoo 2: Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 256,\n        "product_name": "ONE PIECE: PIRATE WARRIORS 4 Ultimate Edition",\n        "game_name": "ONE PIECE: PIRATE WARRIORS 4 Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 332,\n        "product_name": "Balatro",\n        "game_name": "Balatro",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 885,\n        "product_name": "Japanese Ramen Simulator",\n        "game_name": "Japanese Ramen Simulator",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 185,\n        "product_name": "Age of Empires II: Definitive Edition",\n        "game_name": "Age of Empires II: Definitive Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 264,\n        "product_name": "Resident Evil 3",\n        "game_name": "Resident Evil 3",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 215,\n        "product_name": "Farever",\n        "game_name": "Farever",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 270,\n        "product_name": "Megabonk",\n        "game_name": "Megabonk",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 898,\n        "product_name": "Scam With Your Friends",\n        "game_name": "Scam With Your Friends",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 72\n      },\n      {\n        "product_id": 384,\n        "product_name": "DragonSword : Awakening",\n        "game_name": "DragonSword : Awakening",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 1155,\n        "product_name": "The Elder Scrolls Online",\n        "game_name": "The Elder Scrolls Online",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 15\n      },\n      {\n        "product_id": 351,\n        "product_name": "The Forever Winter OST Bundle",\n        "game_name": "The Forever Winter OST Bundle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 887,\n        "product_name": "Voidling Bound",\n        "game_name": "Voidling Bound",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 837,\n        "product_name": "Project P.I.T.T.",\n        "game_name": "Project P.I.T.T.",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 959,\n        "product_name": "Queen\'s Domain",\n        "game_name": "Queen\'s Domain",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 314,\n        "product_name": "The Binding of Isaac: Rebirth Complete Bundle",\n        "game_name": "The Binding of Isaac: Rebirth Complete Bundle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 819,\n        "product_name": "The Lord of the Rings: War in the North™ - Legacy Edition",\n        "game_name": "The Lord of the Rings: War in the North™ - Legacy Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 817,\n        "product_name": "Persona 3 Reload Digital Premium Edition",\n        "game_name": "Persona 3 Reload Digital Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 826,\n        "product_name": "Assassin\'s Creed Valhalla - Complete Edition",\n        "game_name": "Assassin\'s Creed Valhalla - Complete Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 386,\n        "product_name": "Tears of Metal",\n        "game_name": "Tears of Metal",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 364,\n        "product_name": "Deadzone: Rogue - Deluxe Edition",\n        "game_name": "Deadzone: Rogue - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 877,\n        "product_name": "Minecraft Dungeons II",\n        "game_name": "Minecraft Dungeons II",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 911,\n        "product_name": "ELDEN RING",\n        "game_name": "ELDEN RING",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 299,\n        "product_name": "The Riftbreaker",\n        "game_name": "The Riftbreaker",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 169,\n        "product_name": "TEKKEN 8 — Ultimate Edition",\n        "game_name": "TEKKEN 8 — Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 855,\n        "product_name": "Anomaly Company",\n        "game_name": "Anomaly Company",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 345,\n        "product_name": "Echoes of Aincrad Ultimate Edition",\n        "game_name": "Echoes of Aincrad Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 92,\n        "product_name": "The Escapists 2 - Complete the Set (DLC)",\n        "game_name": "The Escapists 2 - Complete the Set (DLC)",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 180,\n        "product_name": "Cult of the Lamb: The One Who Waits",\n        "game_name": "Cult of the Lamb: The One Who Waits",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 870,\n        "product_name": "The Last of Us Part I Digital Deluxe Edition",\n        "game_name": "The Last of Us Part I Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 910,\n        "product_name": "Dune: Awakening",\n        "game_name": "Dune: Awakening",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 236,\n        "product_name": "Void Crew",\n        "game_name": "Void Crew",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 941,\n        "product_name": "Resident Evil Revelations 2 / Biohazard Revelations 2 Deluxe Edition",\n        "game_name": "Resident Evil Revelations 2 / Biohazard Revelations 2 Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 263,\n        "product_name": "Solarpunk",\n        "game_name": "Solarpunk",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 957,\n        "product_name": "Can \'Em All",\n        "game_name": "Can \'Em All",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 949,\n        "product_name": "The Walking Dead: The Telltale Definitive Series",\n        "game_name": "The Walking Dead: The Telltale Definitive Series",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 1065,\n        "product_name": "Call of Duty: Black Ops III - Zombies Chronicles Edition (RoW)",\n        "game_name": "Call of Duty: Black Ops III - Zombies Chronicles Edition (RoW)",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 836,\n        "product_name": "Yet Another Zombie Survivors",\n        "game_name": "Yet Another Zombie Survivors",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 784,\n        "product_name": "Golf With Your Friends - Ultimate Edition",\n        "game_name": "Golf With Your Friends - Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 780,\n        "product_name": "Borderlands 3 Ultimate Edition",\n        "game_name": "Borderlands 3 Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 879,\n        "product_name": "Scale the Depths",\n        "game_name": "Scale the Depths",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 227,\n        "product_name": "Warhammer 40,000: Rogue Trader",\n        "game_name": "Warhammer 40,000: Rogue Trader",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 838,\n        "product_name": "Hearth and Hamlet",\n        "game_name": "Hearth and Hamlet",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 1036,\n        "product_name": "Casualties: Unknown",\n        "game_name": "Casualties: Unknown",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 149,\n        "product_name": "Cuphead & The Delicious Last Course",\n        "game_name": "Cuphead & The Delicious Last Course",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 311,\n        "product_name": "Quarantine Zone: The Last Check",\n        "game_name": "Quarantine Zone: The Last Check",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 73,\n        "product_name": "Tabletop Simulator",\n        "game_name": "Tabletop Simulator",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 10\n      },\n      {\n        "product_id": 280,\n        "product_name": "Burglin Gnomes",\n        "game_name": "Burglin Gnomes",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 29\n      },\n      {\n        "product_id": 875,\n        "product_name": "Kingdom Rush 6: Genesis TD",\n        "game_name": "Kingdom Rush 6: Genesis TD",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 1085,\n        "product_name": "Riders Republic Premium Edition",\n        "game_name": "Riders Republic Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 121,\n        "product_name": "The Crew 2 - Gold Edition",\n        "game_name": "The Crew 2 - Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 239,\n        "product_name": "Company of Heroes 3",\n        "game_name": "Company of Heroes 3",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 88,\n        "product_name": "HumanitZ",\n        "game_name": "HumanitZ",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 188,\n        "product_name": "Microsoft Flight Simulator 2024 - Standard Edition",\n        "game_name": "Microsoft Flight Simulator 2024 - Standard Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 240,\n        "product_name": "Necesse",\n        "game_name": "Necesse",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 1057,\n        "product_name": "Annihilated",\n        "game_name": "Annihilated",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 328,\n        "product_name": "Persona 5 Royal",\n        "game_name": "Persona 5 Royal",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 1046,\n        "product_name": "ZED ZONE",\n        "game_name": "ZED ZONE",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 845,\n        "product_name": "Crimson Moon Deluxe Edition",\n        "game_name": "Crimson Moon Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 1031,\n        "product_name": "Worst Class Ever",\n        "game_name": "Worst Class Ever",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 196,\n        "product_name": "Heroes of Might and Magic: Olden Era",\n        "game_name": "Heroes of Might and Magic: Olden Era",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 291,\n        "product_name": "The Quarry - Deluxe Edition",\n        "game_name": "The Quarry - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 15,\n        "product_name": "ARC Raiders",\n        "game_name": "ARC Raiders",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 226,\n        "product_name": "NBA 2K26",\n        "game_name": "NBA 2K26",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 210,\n        "product_name": "Gamble With Your Friends",\n        "game_name": "Gamble With Your Friends",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 20\n      },\n      {\n        "product_id": 1069,\n        "product_name": "Call of Duty®: Black Ops Cold War - Standard Edition",\n        "game_name": "Call of Duty®: Black Ops Cold War - Standard Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 48,\n        "product_name": "Devil May Cry 5",\n        "game_name": "Devil May Cry 5",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 710,\n        "product_name": "Hades II",\n        "game_name": "Hades II",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 843,\n        "product_name": "Hogwarts Legacy: Digital Deluxe Edition",\n        "game_name": "Hogwarts Legacy: Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 1016,\n        "product_name": "Call of Duty: Modern Warfare II",\n        "game_name": "Call of Duty: Modern Warfare II",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 842,\n        "product_name": "Breathedge 2",\n        "game_name": "Breathedge 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 859,\n        "product_name": "Wanderburg",\n        "game_name": "Wanderburg",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 298,\n        "product_name": "Sifu - Deluxe Edition",\n        "game_name": "Sifu - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 81,\n        "product_name": "Broken Arrow",\n        "game_name": "Broken Arrow",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 61,\n        "product_name": "No Man\'s Sky",\n        "game_name": "No Man\'s Sky",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 244,\n        "product_name": "Teamfight Manager 2",\n        "game_name": "Teamfight Manager 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 1043,\n        "product_name": "Safari-TV",\n        "game_name": "Safari-TV",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 1015,\n        "product_name": "Hunt: Showdown 1896",\n        "game_name": "Hunt: Showdown 1896",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 1088,\n        "product_name": "DARK SOULS™ II: Scholar of the First Sin",\n        "game_name": "DARK SOULS™ II: Scholar of the First Sin",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 954,\n        "product_name": "Phantom Blade Zero Digital Deluxe Edition",\n        "game_name": "Phantom Blade Zero Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 800,\n        "product_name": "Quasimorph",\n        "game_name": "Quasimorph",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 251,\n        "product_name": "Grim Dawn",\n        "game_name": "Grim Dawn",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 204,\n        "product_name": "КЛЕТЬ",\n        "game_name": "КЛЕТЬ",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 104,\n        "product_name": "Core Keeper",\n        "game_name": "Core Keeper",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 5,\n        "product_name": "Dead by Daylight",\n        "game_name": "Dead by Daylight",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 1077,\n        "product_name": "God of War Ragnarök Digital Deluxe Edition",\n        "game_name": "God of War Ragnarök Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 960,\n        "product_name": "the cabin game",\n        "game_name": "the cabin game",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 171,\n        "product_name": "Lethal Company",\n        "game_name": "Lethal Company",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 13\n      },\n      {\n        "product_id": 796,\n        "product_name": "Big Walk",\n        "game_name": "Big Walk",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 26\n      },\n      {\n        "product_id": 786,\n        "product_name": "How Many Dudes?",\n        "game_name": "How Many Dudes?",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 347,\n        "product_name": "The Mound: Omen of Cthulhu - Deluxe Edition",\n        "game_name": "The Mound: Omen of Cthulhu - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 283,\n        "product_name": "Lost Castle 2",\n        "game_name": "Lost Castle 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 807,\n        "product_name": "ReStory: Chill Electronics Repairs",\n        "game_name": "ReStory: Chill Electronics Repairs",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 179,\n        "product_name": "Plague Inc: Evolved (All DLC)",\n        "game_name": "Plague Inc: Evolved (All DLC)",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 297,\n        "product_name": "Inscryption",\n        "game_name": "Inscryption",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 361,\n        "product_name": "The Thaumaturge: Deluxe Edition",\n        "game_name": "The Thaumaturge: Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 321,\n        "product_name": "Deep Rock Galactic",\n        "game_name": "Deep Rock Galactic",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 303,\n        "product_name": "Dead Cells: Medley of Pain Bundle",\n        "game_name": "Dead Cells: Medley of Pain Bundle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 105,\n        "product_name": "The Quinfall",\n        "game_name": "The Quinfall",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 829,\n        "product_name": "Mafia: The Old Country Definitive Edition",\n        "game_name": "Mafia: The Old Country Definitive Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 785,\n        "product_name": "The Witcher 2",\n        "game_name": "The Witcher 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 804,\n        "product_name": "HackHub - Ultimate Hacker Simulator",\n        "game_name": "HackHub - Ultimate Hacker Simulator",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 233,\n        "product_name": "Risk of Rain Returns",\n        "game_name": "Risk of Rain Returns",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 866,\n        "product_name": "ENDLESS Legend 2",\n        "game_name": "ENDLESS Legend 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 889,\n        "product_name": "Order of the Sinking Star",\n        "game_name": "Order of the Sinking Star",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 89,\n        "product_name": "Nioh 3 Digital Deluxe Edition",\n        "game_name": "Nioh 3 Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 93,\n        "product_name": "WolfQuest: Anniversary Edition + Tower Fall (DLC)",\n        "game_name": "WolfQuest: Anniversary Edition + Tower Fall (DLC)",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 373,\n        "product_name": "Cities: Skylines",\n        "game_name": "Cities: Skylines",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 252,\n        "product_name": "Cloudheim",\n        "game_name": "Cloudheim",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 343,\n        "product_name": "Assassin\'s Creed Black Flag Resynced",\n        "game_name": "Assassin\'s Creed Black Flag Resynced",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 31,\n        "product_name": "It Takes Two",\n        "game_name": "It Takes Two",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 28\n      },\n      {\n        "product_id": 776,\n        "product_name": "Timberborn",\n        "game_name": "Timberborn",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 327,\n        "product_name": "Mount & Blade II: Bannerlord",\n        "game_name": "Mount & Blade II: Bannerlord",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 253,\n        "product_name": "Fortune Mill",\n        "game_name": "Fortune Mill",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 14,\n        "product_name": "DayZ",\n        "game_name": "DayZ",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 109,\n        "product_name": "Far Cry 6 Game of the Year Edition",\n        "game_name": "Far Cry 6 Game of the Year Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 15\n      },\n      {\n        "product_id": 1086,\n        "product_name": "The Blood of Dawnwalker",\n        "game_name": "The Blood of Dawnwalker",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 155,\n        "product_name": "RESIDENT EVIL 2 / BIOHAZARD RE:2 Deluxe Edition",\n        "game_name": "RESIDENT EVIL 2 / BIOHAZARD RE:2 Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 10\n      },\n      {\n        "product_id": 884,\n        "product_name": "ForgeTax",\n        "game_name": "ForgeTax",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 953,\n        "product_name": "ShredDead",\n        "game_name": "ShredDead",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 195,\n        "product_name": "Left 4 Dead 2",\n        "game_name": "Left 4 Dead 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 1153,\n        "product_name": "Lost Bitcoin",\n        "game_name": "Lost Bitcoin",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 199,\n        "product_name": "Party Animals",\n        "game_name": "Party Animals",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 369,\n        "product_name": "Little Nightmares II Deluxe Edition",\n        "game_name": "Little Nightmares II Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 339,\n        "product_name": "Outbound",\n        "game_name": "Outbound",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 243,\n        "product_name": "The House Always Wins",\n        "game_name": "The House Always Wins",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 902,\n        "product_name": "Brick by Brick: Tidy Up the Small Town!",\n        "game_name": "Brick by Brick: Tidy Up the Small Town!",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 335,\n        "product_name": "Detroit: Become Human",\n        "game_name": "Detroit: Become Human",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 808,\n        "product_name": "DiRT Rally 2.0 Game of the Year Edition",\n        "game_name": "DiRT Rally 2.0 Game of the Year Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 892,\n        "product_name": "Duelist: Idle Expedition",\n        "game_name": "Duelist: Idle Expedition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 383,\n        "product_name": "Avatar Legends: The Fighting Game - Digital Deluxe Edition",\n        "game_name": "Avatar Legends: The Fighting Game - Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 856,\n        "product_name": "Batomon Showdown",\n        "game_name": "Batomon Showdown",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 1083,\n        "product_name": "Days Gone + Broken Road DLC Bundle",\n        "game_name": "Days Gone + Broken Road DLC Bundle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 230,\n        "product_name": "Skull and Bones - Deluxe Edition Year 2",\n        "game_name": "Skull and Bones - Deluxe Edition Year 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 7,\n        "product_name": "Path of Exile 2",\n        "game_name": "Path of Exile 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 301,\n        "product_name": "Horizon Zero Dawn™ Complete Edition",\n        "game_name": "Horizon Zero Dawn™ Complete Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 1011,\n        "product_name": "Loftia",\n        "game_name": "Loftia",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 827,\n        "product_name": "Assassin’s Creed Mirage Master Assassin Edition",\n        "game_name": "Assassin’s Creed Mirage Master Assassin Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 254,\n        "product_name": "Mina the Hollower",\n        "game_name": "Mina the Hollower",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 1154,\n        "product_name": "Dirt Town",\n        "game_name": "Dirt Town",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 377,\n        "product_name": "Shift At Midnight",\n        "game_name": "Shift At Midnight",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 38\n      },\n      {\n        "product_id": 952,\n        "product_name": "Flipping is Hard",\n        "game_name": "Flipping is Hard",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 78,\n        "product_name": "YAPYAP",\n        "game_name": "YAPYAP",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 159,\n        "product_name": "Resident Evil Resistance - Leon & Claire Survivor Costume 2-Pack",\n        "game_name": "Resident Evil Resistance - Leon & Claire Survivor Costume 2-Pack",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 250,\n        "product_name": "Painkiller",\n        "game_name": "Painkiller",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 852,\n        "product_name": "Dimraeth",\n        "game_name": "Dimraeth",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 857,\n        "product_name": "Onimusha: WotS - Premium Deluxe Edition",\n        "game_name": "Onimusha: WotS - Premium Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 890,\n        "product_name": "Permafrost",\n        "game_name": "Permafrost",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 20,\n        "product_name": "SnowRunner",\n        "game_name": "SnowRunner",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 21\n      },\n      {\n        "product_id": 865,\n        "product_name": "Shape of Dreams",\n        "game_name": "Shape of Dreams",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 1061,\n        "product_name": "Far Cry 4 Gold",\n        "game_name": "Far Cry 4 Gold",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 319,\n        "product_name": "DELTARUNE",\n        "game_name": "DELTARUNE",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 76,\n        "product_name": "Warhammer 40,000: Space Marine 2",\n        "game_name": "Warhammer 40,000: Space Marine 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 1074,\n        "product_name": "Battlefield™ 1",\n        "game_name": "Battlefield™ 1",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 962,\n        "product_name": "Benny\'s Backrooms",\n        "game_name": "Benny\'s Backrooms",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 106,\n        "product_name": "REANIMAL Deluxe Edition",\n        "game_name": "REANIMAL Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 16\n      },\n      {\n        "product_id": 178,\n        "product_name": "The Headliners",\n        "game_name": "The Headliners",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 1082,\n        "product_name": "Dead Space Deluxe",\n        "game_name": "Dead Space Deluxe",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 795,\n        "product_name": "Avowed Premium Edition",\n        "game_name": "Avowed Premium Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 203,\n        "product_name": "Pratfall",\n        "game_name": "Pratfall",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 809,\n        "product_name": "Dark Hours",\n        "game_name": "Dark Hours",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 908,\n        "product_name": "Euro Truck Simulator 2",\n        "game_name": "Euro Truck Simulator 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 708,\n        "product_name": "Hades",\n        "game_name": "Hades",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 370,\n        "product_name": "Ore Factory Squad",\n        "game_name": "Ore Factory Squad",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 71,\n        "product_name": "Sniper Elite: Resistance Deluxe Edition",\n        "game_name": "Sniper Elite: Resistance Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 267,\n        "product_name": "Resident Evil 4 - Gold Edition",\n        "game_name": "Resident Evil 4 - Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 12\n      },\n      {\n        "product_id": 68,\n        "product_name": "RoadCraft - Rebuild Edition",\n        "game_name": "RoadCraft - Rebuild Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 10\n      },\n      {\n        "product_id": 713,\n        "product_name": "Wuchang: Fallen Feathers",\n        "game_name": "Wuchang: Fallen Feathers",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 146,\n        "product_name": "Ship Graveyard Simulator 2",\n        "game_name": "Ship Graveyard Simulator 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 80,\n        "product_name": "Baldur\'s Gate 3 - Deluxe Edition",\n        "game_name": "Baldur\'s Gate 3 - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 23\n      },\n      {\n        "product_id": 861,\n        "product_name": "DEATH STRANDING DIRECTOR\'S CUT",\n        "game_name": "DEATH STRANDING DIRECTOR\'S CUT",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 162,\n        "product_name": "Don\'t Starve Together",\n        "game_name": "Don\'t Starve Together",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 1092,\n        "product_name": "Mafia: Definitive Edition",\n        "game_name": "Mafia: Definitive Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 797,\n        "product_name": "NINJA GAIDEN 4 Deluxe Edition",\n        "game_name": "NINJA GAIDEN 4 Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 322,\n        "product_name": "Librarian: Tidy Up the Arcane Library!",\n        "game_name": "Librarian: Tidy Up the Arcane Library!",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 854,\n        "product_name": "Shady job",\n        "game_name": "Shady job",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 1095,\n        "product_name": "Battlefield™ 2042",\n        "game_name": "Battlefield™ 2042",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 389,\n        "product_name": "Tainted Grail: The Fall of Avalon - Excalibur Edition",\n        "game_name": "Tainted Grail: The Fall of Avalon - Excalibur Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 943,\n        "product_name": "Among Us",\n        "game_name": "Among Us",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 330,\n        "product_name": "Paralives",\n        "game_name": "Paralives",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 1056,\n        "product_name": "Psycho-Sleuth",\n        "game_name": "Psycho-Sleuth",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 237,\n        "product_name": "CarX Street - Deluxe edition",\n        "game_name": "CarX Street - Deluxe edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 262,\n        "product_name": "Brotato + Abyssal Terrors DLC Bundle",\n        "game_name": "Brotato + Abyssal Terrors DLC Bundle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 323,\n        "product_name": "Bloons TD 6",\n        "game_name": "Bloons TD 6",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 863,\n        "product_name": "Diablo IV - Standard Edition",\n        "game_name": "Diablo IV - Standard Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 348,\n        "product_name": "SILENT HILL f - Digital Deluxe",\n        "game_name": "SILENT HILL f - Digital Deluxe",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 337,\n        "product_name": "Watch_Dogs2 - Gold Edition",\n        "game_name": "Watch_Dogs2 - Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 114,\n        "product_name": "The Planet Crafter - Deluxe Bundle",\n        "game_name": "The Planet Crafter - Deluxe Bundle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 60,\n        "product_name": "Mortal Kombat X + XL Pack (DLC)",\n        "game_name": "Mortal Kombat X + XL Pack (DLC)",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 112,\n        "product_name": "Far Cry 5 Gold Edition",\n        "game_name": "Far Cry 5 Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 818,\n        "product_name": "Persona 4 Golden - Digital Deluxe Edition",\n        "game_name": "Persona 4 Golden - Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 1042,\n        "product_name": "Needle In A Haystack",\n        "game_name": "Needle In A Haystack",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 289,\n        "product_name": "Castle Crashers",\n        "game_name": "Castle Crashers",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 268,\n        "product_name": "ICARUS",\n        "game_name": "ICARUS",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 65,\n        "product_name": "REMATCH",\n        "game_name": "REMATCH",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 50\n      },\n      {\n        "product_id": 124,\n        "product_name": "Tom Clancy\'s Ghost Recon® Breakpoint - Ultimate Edition",\n        "game_name": "Tom Clancy\'s Ghost Recon® Breakpoint - Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 798,\n        "product_name": "Assassin\'s Creed Odyssey - Ultimate Edition",\n        "game_name": "Assassin\'s Creed Odyssey - Ultimate Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 830,\n        "product_name": "Mortal Shell II",\n        "game_name": "Mortal Shell II",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 98,\n        "product_name": "Escape Simulator 2",\n        "game_name": "Escape Simulator 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 200,\n        "product_name": "女吊",\n        "game_name": "女吊",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 964,\n        "product_name": "Leaf it Alone",\n        "game_name": "Leaf it Alone",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 235,\n        "product_name": "Species: Unknown",\n        "game_name": "Species: Unknown",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 82,\n        "product_name": "Dying Light: The Beast - Deluxe Edition",\n        "game_name": "Dying Light: The Beast - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 12\n      },\n      {\n        "product_id": 306,\n        "product_name": "Dead as Disco",\n        "game_name": "Dead as Disco",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 286,\n        "product_name": "City Car Driving 2.0",\n        "game_name": "City Car Driving 2.0",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 376,\n        "product_name": "Dirty Business",\n        "game_name": "Dirty Business",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 12\n      },\n      {\n        "product_id": 147,\n        "product_name": "Lightyear Frontier",\n        "game_name": "Lightyear Frontier",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 860,\n        "product_name": "The Crust",\n        "game_name": "The Crust",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 338,\n        "product_name": "Stray",\n        "game_name": "Stray",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 202,\n        "product_name": "Medieval Dynasty - Complete the Set Bundle",\n        "game_name": "Medieval Dynasty - Complete the Set Bundle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 1066,\n        "product_name": "Call of Duty®: WWII",\n        "game_name": "Call of Duty®: WWII",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 905,\n        "product_name": "Realm of Taiwu",\n        "game_name": "Realm of Taiwu",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 358,\n        "product_name": "MENACE",\n        "game_name": "MENACE",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 79,\n        "product_name": "Fallout 76",\n        "game_name": "Fallout 76",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 950,\n        "product_name": "Tape to Tape",\n        "game_name": "Tape to Tape",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 72,\n        "product_name": "Split Fiction",\n        "game_name": "Split Fiction",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 14\n      },\n      {\n        "product_id": 812,\n        "product_name": "PRAGMATA",\n        "game_name": "PRAGMATA",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 77,\n        "product_name": "Raft",\n        "game_name": "Raft",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 23\n      },\n      {\n        "product_id": 232,\n        "product_name": "Abyssus",\n        "game_name": "Abyssus",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 198,\n        "product_name": "Overcooked! 2 - Gourmet Edition",\n        "game_name": "Overcooked! 2 - Gourmet Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 17,\n        "product_name": "EA SPORTS FC 25",\n        "game_name": "EA SPORTS FC 25",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 310,\n        "product_name": "Hell is Us",\n        "game_name": "Hell is Us",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 212,\n        "product_name": "Kerbal Space Program: Complete Edition",\n        "game_name": "Kerbal Space Program: Complete Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 832,\n        "product_name": "Scratch the Ticket",\n        "game_name": "Scratch the Ticket",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 1089,\n        "product_name": "Mafia",\n        "game_name": "Mafia",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 1070,\n        "product_name": "Call of Duty®: Vanguard",\n        "game_name": "Call of Duty®: Vanguard",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 1147,\n        "product_name": "Deadlock",\n        "game_name": "Deadlock",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 353,\n        "product_name": "Total War: THREE KINGDOMS - Warlord Edition",\n        "game_name": "Total War: THREE KINGDOMS - Warlord Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 806,\n        "product_name": "Black Myth: Wukong",\n        "game_name": "Black Myth: Wukong",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 939,\n        "product_name": "Call of Duty: Modern Warfare 4",\n        "game_name": "Call of Duty: Modern Warfare 4",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 16\n      },\n      {\n        "product_id": 834,\n        "product_name": "Crime Scene Cleaner",\n        "game_name": "Crime Scene Cleaner",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 831,\n        "product_name": "How to Fish",\n        "game_name": "How to Fish",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 66\n      },\n      {\n        "product_id": 813,\n        "product_name": "Mistfall Hunter",\n        "game_name": "Mistfall Hunter",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 1068,\n        "product_name": "FINAL FANTASY VII REBIRTH Digital Deluxe Edition",\n        "game_name": "FINAL FANTASY VII REBIRTH Digital Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 225,\n        "product_name": "Stranded Deep",\n        "game_name": "Stranded Deep",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 83,\n        "product_name": "Risk of Rain 2",\n        "game_name": "Risk of Rain 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 13\n      },\n      {\n        "product_id": 63,\n        "product_name": "Palworld",\n        "game_name": "Palworld",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 33\n      },\n      {\n        "product_id": 333,\n        "product_name": "The Elder Scrolls V: Skyrim Anniversary Edition",\n        "game_name": "The Elder Scrolls V: Skyrim Anniversary Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 7\n      },\n      {\n        "product_id": 45,\n        "product_name": "Fellowship",\n        "game_name": "Fellowship",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 216,\n        "product_name": "Sid Meier\'s Civilization VI",\n        "game_name": "Sid Meier\'s Civilization VI",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 174,\n        "product_name": "Roadside Research",\n        "game_name": "Roadside Research",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 10\n      },\n      {\n        "product_id": 882,\n        "product_name": "Dub Together",\n        "game_name": "Dub Together",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 15\n      },\n      {\n        "product_id": 295,\n        "product_name": "MechWarrior 5: Mercenaries",\n        "game_name": "MechWarrior 5: Mercenaries",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 958,\n        "product_name": "Nomad Drive",\n        "game_name": "Nomad Drive",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 213,\n        "product_name": "Human Fall Flat",\n        "game_name": "Human Fall Flat",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 10\n      },\n      {\n        "product_id": 891,\n        "product_name": "Silver Pines",\n        "game_name": "Silver Pines",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 955,\n        "product_name": "Probably Stolen",\n        "game_name": "Probably Stolen",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 274,\n        "product_name": "Metro: Last Light Redux",\n        "game_name": "Metro: Last Light Redux",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 801,\n        "product_name": "Divinity: Original Sin 2",\n        "game_name": "Divinity: Original Sin 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 163,\n        "product_name": "Scam Line",\n        "game_name": "Scam Line",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 833,\n        "product_name": "Low-Budget Repairs",\n        "game_name": "Low-Budget Repairs",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 223,\n        "product_name": "Crime Simulator",\n        "game_name": "Crime Simulator",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 848,\n        "product_name": "mimic party",\n        "game_name": "mimic party",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 24\n      },\n      {\n        "product_id": 362,\n        "product_name": "TEKKEN 7 - Definitive Edition",\n        "game_name": "TEKKEN 7 - Definitive Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 221,\n        "product_name": "Cyberpunk 2077",\n        "game_name": "Cyberpunk 2077",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 59\n      },\n      {\n        "product_id": 102,\n        "product_name": "Grounded 2",\n        "game_name": "Grounded 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 1013,\n        "product_name": "The Farmer Was Replaced + DLC",\n        "game_name": "The Farmer Was Replaced + DLC",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 158,\n        "product_name": "Resident Evil 6 Complete",\n        "game_name": "Resident Evil 6 Complete",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 265,\n        "product_name": "Resident Evil Village Gold Edition",\n        "game_name": "Resident Evil Village Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 11\n      },\n      {\n        "product_id": 851,\n        "product_name": "Halloween: The Game",\n        "game_name": "Halloween: The Game",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 15\n      },\n      {\n        "product_id": 1093,\n        "product_name": "DARK SOULS III Deluxe Edition",\n        "game_name": "DARK SOULS III Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 6\n      },\n      {\n        "product_id": 1076,\n        "product_name": "God of War",\n        "game_name": "God of War",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 16,\n        "product_name": "Battlefield 6",\n        "game_name": "Battlefield 6",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 207,\n        "product_name": "Street Fighter 6",\n        "game_name": "Street Fighter 6",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 62,\n        "product_name": "No Rest for the Wicked",\n        "game_name": "No Rest for the Wicked",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 15\n      },\n      {\n        "product_id": 893,\n        "product_name": "SpyParty",\n        "game_name": "SpyParty",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 871,\n        "product_name": "The Last of Us Part II Remastered",\n        "game_name": "The Last of Us Part II Remastered",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 881,\n        "product_name": "guilty as sock",\n        "game_name": "guilty as sock",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 326,\n        "product_name": "Warhammer 40,000: Darktide",\n        "game_name": "Warhammer 40,000: Darktide",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 385,\n        "product_name": "Pass the Fear",\n        "game_name": "Pass the Fear",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 371,\n        "product_name": "Cat Mail Co.",\n        "game_name": "Cat Mail Co.",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 805,\n        "product_name": "Resident Evil Requiem",\n        "game_name": "Resident Evil Requiem",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 365,\n        "product_name": "CODE VEIN Deluxe Edition",\n        "game_name": "CODE VEIN Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 157,\n        "product_name": "Resident Evil 5 Gold Edition",\n        "game_name": "Resident Evil 5 Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 8\n      },\n      {\n        "product_id": 308,\n        "product_name": "FINAL FANTASY XV EPISODE ARDYN COMPLETE EDITION",\n        "game_name": "FINAL FANTASY XV EPISODE ARDYN COMPLETE EDITION",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 880,\n        "product_name": "Colony Survival",\n        "game_name": "Colony Survival",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 100,\n        "product_name": "Abiotic Factor",\n        "game_name": "Abiotic Factor",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 183,\n        "product_name": "Windrose",\n        "game_name": "Windrose",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 45\n      },\n      {\n        "product_id": 313,\n        "product_name": "RESIDENT EVIL 7 biohazard - Gold Edition",\n        "game_name": "RESIDENT EVIL 7 biohazard - Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 0\n      },\n      {\n        "product_id": 1072,\n        "product_name": "Call of Duty: Advanced Warfare - Gold Edition",\n        "game_name": "Call of Duty: Advanced Warfare - Gold Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 150,\n        "product_name": "Everwind",\n        "game_name": "Everwind",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 23\n      },\n      {\n        "product_id": 1080,\n        "product_name": "Kingdom Come: Deliverance Royal Edition",\n        "game_name": "Kingdom Come: Deliverance Royal Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 10\n      },\n      {\n        "product_id": 140,\n        "product_name": "Voidtrain",\n        "game_name": "Voidtrain",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 9\n      },\n      {\n        "product_id": 248,\n        "product_name": "Romestead",\n        "game_name": "Romestead",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 208,\n        "product_name": "World War Z: Aftermath - Deluxe Edition",\n        "game_name": "World War Z: Aftermath - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 12\n      },\n      {\n        "product_id": 191,\n        "product_name": "Vampire Survivors: Game + All DLC + OST Bundle",\n        "game_name": "Vampire Survivors: Game + All DLC + OST Bundle",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 835,\n        "product_name": "VHOLUME",\n        "game_name": "VHOLUME",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 4\n      },\n      {\n        "product_id": 122,\n        "product_name": "Rain World - Deluxe Edition",\n        "game_name": "Rain World - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 94,\n        "product_name": "ARMORED CORE VI FIRES OF RUBICON - Deluxe Edition",\n        "game_name": "ARMORED CORE VI FIRES OF RUBICON - Deluxe Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 1\n      },\n      {\n        "product_id": 141,\n        "product_name": "Tropico 6 - El Prez Edition",\n        "game_name": "Tropico 6 - El Prez Edition",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      },\n      {\n        "product_id": 218,\n        "product_name": "Subnautica 2",\n        "game_name": "Subnautica 2",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 85\n      },\n      {\n        "product_id": 49,\n        "product_name": "Drive Beyond Horizons",\n        "game_name": "Drive Beyond Horizons",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 15\n      },\n      {\n        "product_id": 211,\n        "product_name": "Age of Wonders 4",\n        "game_name": "Age of Wonders 4",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 3\n      },\n      {\n        "product_id": 901,\n        "product_name": "Trash Day",\n        "game_name": "Trash Day",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 5\n      },\n      {\n        "product_id": 64,\n        "product_name": "PAYDAY 3",\n        "game_name": "PAYDAY 3",\n        "hours": 3,\n        "subcategory_id": 451,\n        "fields": {\n          "fields[type]": "Аренда"\n        },\n        "source": "backup-all",\n        "available_accounts": 2\n      }\n    ],\n    "rentals": {},\n    "hidden": {},\n    "handled_orders": [],\n    "stats": {\n      "events": []\n    },\n    "name_overrides": {},\n    "misc_games": {}\n  }\n}'
BACKUP_MAX_BYTES = 15 * 1024 * 1024
_BACKUP_PARTS = (
    ("settings", SETTINGS_FILE, (dict,)),
    ("mappings", MAPPINGS_FILE, (list,)),
    ("rentals", RENTALS_FILE, (dict,)),
    ("hidden", HIDDEN_FILE, (dict,)),
    ("handled_orders", HANDLED_FILE, (list,)),
    ("stats", STATS_FILE, (dict,)),
    ("name_overrides", NAME_OVERRIDES_FILE, (dict, list)),
    ("misc_games", MISC_GAMES_FILE, (dict, list)),
)
_import_pending: dict = {}


def _backup_build() -> dict:
    with _lock, _stats_lock:
        raw = {
            "settings": SETTINGS,
            "mappings": MAPPINGS,
            "rentals": RENTALS,
            "hidden": HIDDEN,
            "handled_orders": HANDLED,
            "stats": STATS,
        }
        data = json.loads(json.dumps(raw, ensure_ascii=False, default=str))
    data["name_overrides"] = _load_json(NAME_OVERRIDES_FILE, {})
    data["misc_games"] = _load_json(MISC_GAMES_FILE, {})
    return {
        "format": BACKUP_FORMAT,
        "schema": 1,
        "plugin_version": VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "data": data,
    }


def _backup_counts(data: dict) -> str:
    texts = (data.get("settings") or {}).get("texts") or {}
    events = (data.get("stats") or {}).get("events") or []
    lines = []
    if "mappings" in data:
        lines.append(f"🧩 Лотов: <b>{len(data['mappings'])}</b>")
    if "settings" in data:
        lines.append(f"⚙️ Настройки, текстов сообщений: <b>{len(texts)}</b>")
    if "rentals" in data:
        lines.append(f"🔑 Покупателей с арендами: <b>{len(data['rentals'])}</b>")
    if "hidden" in data:
        lines.append(f"🙈 Скрытых лотов: <b>{len(data['hidden'])}</b>")
    if "stats" in data:
        lines.append(f"📊 Событий статистики: <b>{len(events)}</b>")
    return "\n".join(lines)


def _backup_validate(obj):
    if not isinstance(obj, dict) or obj.get("format") != BACKUP_FORMAT:
        return None, "Это не файл выгрузки KOSell Rent."
    data = obj.get("data")
    if not isinstance(data, dict):
        return None, "В файле нет блока данных."
    clean = {}
    for key, _path, kinds in _BACKUP_PARTS:
        if key not in data:
            continue
        if not isinstance(data[key], kinds):
            return None, f"Раздел «{key}» повреждён."
        clean[key] = data[key]
    if "mappings" in clean and not all(isinstance(m, dict) for m in clean["mappings"]):
        return None, "Раздел «mappings» повреждён."
    if "stats" in clean and not isinstance(clean["stats"].get("events"), list):
        return None, "Раздел «stats» повреждён."
    if not clean:
        return None, "В файле нет данных."
    return clean, None


def _backup_apply(clean: dict) -> str:
    snap = os.path.join(PLUGIN_DIR, "backups", f"before_import_{datetime.now().strftime('%Y%m%d_%H%M%S')}")
    os.makedirs(snap, exist_ok=True)
    for _key, path, _kinds in _BACKUP_PARTS:
        if os.path.exists(path):
            try:
                shutil.copyfile(path, os.path.join(snap, os.path.basename(path)))
            except Exception:
                pass
    current_key = SETTINGS.get("api_key", "")
    for key, path, _kinds in _BACKUP_PARTS:
        if key not in clean:
            continue
        value = clean[key]
        if key == "settings":
            value = dict(value)
            if not _sanitize_key(value.get("api_key", "")) and current_key:
                value["api_key"] = current_key
        _save_json(path, value)
    load_all()
    _products_cache.update({"data": None, "ts": 0, "err": False})
    return snap


def _bk_show(chat_id, mid, text, kb=None):
    try:
        if mid:
            bot.edit_message_text(text, chat_id, mid, reply_markup=kb, parse_mode="HTML")
            return
    except Exception as e:
        if "not modified" in str(e).lower():
            return
    try:
        bot.send_message(chat_id, text, reply_markup=kb, parse_mode="HTML")
    except Exception as e:
        logger.error(f"{LP} backup message failed: {e}")


def tg_backup(call):
    tg.clear_state(call.message.chat.id, call.from_user.id, True)
    _import_pending.pop(call.from_user.id, None)
    kb = K()
    kb.row(B("📤 Выгрузка", callback_data=f"{P}_bk_export"), B("📥 Загрузка", callback_data=f"{P}_bk_import"))
    kb.row(_back_btn(f"{P}_func"))
    _edit(call, "<b>💾 Выгрузка и загрузка</b>\n\n"
                "Выгрузка собирает в один JSON-файл все лоты, настройки, тексты, аренды и статистику.\n"
                "Загрузка возвращает всё из такого файла: после переустановки или переезда на другой сервер.\n\n"
                f"Сейчас в плагине: лотов <b>{len(MAPPINGS)}</b>, покупателей с арендами <b>{len(RENTALS)}</b>, "
                f"событий статистики <b>{len(STATS.get('events', []))}</b>.", kb)


def tg_backup_export(call):
    try:
        bot.answer_callback_query(call.id, "⏳ Готовлю файл…")
    except Exception:
        pass
    chat_id = call.message.chat.id
    kb = K()
    kb.row(_back_btn(f"{P}_bk"))
    try:
        payload = _backup_build()
        raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    except Exception as e:
        logger.error(f"{LP} backup export failed: {e}", exc_info=True)
        bot.send_message(chat_id, "❌ Не удалось собрать выгрузку. Подробности в логах.", reply_markup=kb)
        return
    buf = io.BytesIO(raw)
    buf.name = f"kosell_rent_backup_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    caption = ("<b>💾 Выгрузка готова</b>\n\n" + _backup_counts(payload["data"])
               + "\n\n⚠️ В файле есть API-ключ KOSell и данные покупателей. "
                 "Сохраните его в надёжном месте и удалите это сообщение из чата.")
    try:
        bot.send_document(chat_id, buf, caption=caption, parse_mode="HTML", reply_markup=kb)
    except Exception as e:
        logger.error(f"{LP} backup send failed: {e}", exc_info=True)
        bot.send_message(chat_id, "❌ Не удалось отправить файл. Подробности в логах.", reply_markup=kb)


def tg_backup_import(call):
    if _ac_running.get("on"):
        bot.answer_callback_query(call.id, "Сейчас выполняется другой процесс", show_alert=True)
        return
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_bk_file")
    kb = K()
    kb.row(B("❌ Отмена", callback_data=f"{P}_bk"))
    _edit(call, "<b>📥 Загрузка</b>\n\n"
                "Отправьте JSON-файл, созданный кнопкой «Выгрузка».\n\n"
                "Лоты привязываются по ID на FunPay, поэтому переносите файл только на тот же аккаунт FunPay.", kb)


def tg_doc_dispatch(message):
    chat_id = message.chat.id
    user_id = message.from_user.id
    sd = tg.get_state(chat_id, user_id)
    state = sd.get("state", "") if isinstance(sd, dict) else ""
    # Состояние может потеряться при /restart или переключении меню — поэтому
    # принимаем любой документ, который реально является выгрузкой плагина.
    if state and state not in (f"{P}_bk_file",):
        return
    mid = sd.get("mid") or sd.get("message_id") if isinstance(sd, dict) else message.message_id
    back = K()
    back.row(B("◀️ Назад", callback_data=f"{P}_bk"))
    doc = message.document
    if doc.file_size and doc.file_size > BACKUP_MAX_BYTES:
        _bk_show(chat_id, mid, "❌ Файл слишком большой. Отправьте другой файл или вернитесь назад.", back)
        return
    try:
        info = bot.get_file(doc.file_id)
        obj = json.loads(bot.download_file(info.file_path).decode("utf-8-sig"))
    except Exception as e:
        logger.warning(f"{LP} backup read failed: {e}")
        _bk_show(chat_id, mid, "❌ Не удалось прочитать файл. Нужен JSON из кнопки «Выгрузка». "
                               "Отправьте другой файл или вернитесь назад.", back)
        return
    if not isinstance(obj, dict) or obj.get("format") != BACKUP_FORMAT:
        return  # не наш бэкап — документ просто игнорируем
    try:
        bot.delete_message(chat_id, message.message_id)
    except Exception:
        pass
    clean, err = _backup_validate(obj)
    if err:
        _bk_show(chat_id, mid, f"❌ {err} Отправьте другой файл или вернитесь назад.", back)
        return
    tg.clear_state(chat_id, user_id, True)
    _import_pending[user_id] = {"clean": clean, "ts": time.time()}
    kb = K()
    kb.row(B("✅ Применить", callback_data=f"{P}_bk_apply"), B("❌ Отмена", callback_data=f"{P}_bk"))
    created = _html.escape(str(obj.get("created_at") or "неизвестно"))
    ver = _html.escape(str(obj.get("plugin_version") or "?"))
    _bk_show(chat_id, mid,
             "<b>📥 Загрузка данных</b>\n\n"
             f"Файл создан: <code>{created}</code> (версия {ver})\n\n"
             f"{_backup_counts(clean)}\n\n"
             "⚠️ Текущие данные плагина будут заменены. Копия текущих файлов сохранится "
             "в папку <code>backups</code> плагина.", kb)


def tg_backup_apply(call):
    uid = call.from_user.id
    pending = _import_pending.get(uid)
    if not pending or time.time() - pending["ts"] > 1800:
        _import_pending.pop(uid, None)
        bot.answer_callback_query(call.id, "Файл не выбран или устарел. Загрузите его заново.", show_alert=True)
        return
    if _ac_running.get("on"):
        bot.answer_callback_query(call.id, "Сейчас выполняется другой процесс", show_alert=True)
        return
    _import_pending.pop(uid, None)
    kb = K()
    kb.row(_back_btn(f"{P}_func"))
    try:
        snap = _backup_apply(pending["clean"])
    except Exception as e:
        logger.error(f"{LP} backup apply failed: {e}", exc_info=True)
        _edit(call, "❌ <b>Не удалось применить данные.</b>\n\nПодробности в логах плагина.", kb)
        return
    try:
        bot.answer_callback_query(call.id, "✅ Загружено")
    except Exception:
        pass
    _edit(call, "✅ <b>Данные загружены</b>\n\n"
                f"{_backup_counts(pending['clean'])}\n\n"
                f"Копия прежних данных: <code>{_html.escape(snap)}</code>", kb)


def tg_functions(call):
    kb = K()
    for key, label in _FUNC_TOGGLES:
        kb.row(B(f"{_chk(key)} {label}", callback_data=f"{P}_toggle:{key}"))
    kb.row(B("🟢 Вкл лоты", callback_data=f"{P}_lots_on"), B("🔴 Выкл лоты", callback_data=f"{P}_lots_off"))
    kb.row(B("💾 Выгрузка / Загрузка", callback_data=f"{P}_bk"))
    kb.row(B("ℹ️ Справка", callback_data=f"{P}_info"), B("📌 О плагине", callback_data=f"{P}_about"))
    kb.row(_back_btn(f"{CBT.PLUGIN_SETTINGS}:{UUID}"))
    _edit(call, "<b>🧩 Функции</b>\n\n"
                "Включайте и выключайте возможности плагина.\n"
                f"Привязанных лотов: <b>{len([m for m in MAPPINGS if m.get('lot_id')])}</b>, "
                f"скрыто: <b>{len(HIDDEN)}</b>\n"
                "Проверка наличия игр на KOSell идёт раз в 15 минут: при 0 аккаунтов лот тихо отключается, "
                "при появлении аккаунтов — так же тихо включается.", kb)


def _nav(prefix: str, page: int, total: int, per: int):
    pages = max(1, (total + per - 1) // per)
    row = []
    if page > 0:
        row.append(B("‹", callback_data=f"{prefix}{page-1}"))
    row.append(B(f"{page+1}/{pages}", callback_data=f"{P}_noop"))
    if (page + 1) * per < total:
        row.append(B("›", callback_data=f"{prefix}{page+1}"))
    return (row if len(row) > 1 else []), pages


def tg_noop(call):
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass


def _chk(key) -> str:
    return "🟢" if SETTINGS.get(key) else "🔴"


def _edit(call, text, kb):
    try:
        bot.edit_message_text(text, call.message.chat.id, call.message.id, reply_markup=kb, parse_mode="HTML")
    except Exception as e:
        msg = str(e).lower()
        if "not modified" not in msg:
            try:
                bot.send_message(call.message.chat.id, text, reply_markup=kb, parse_mode="HTML")
            except Exception:
                pass
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass


def _wiz_msg(chat_id, uid, text, kb):
    w = _ac_wizard.setdefault(uid, {})
    mid = w.get("message_id")
    if mid:
        try:
            bot.edit_message_text(text, chat_id, mid, reply_markup=kb, parse_mode="HTML")
            return mid
        except Exception:
            pass
    m = bot.send_message(chat_id, text, reply_markup=kb, parse_mode="HTML")
    w["message_id"] = m.message_id
    return m.message_id


def tg_toggle(call):
    key = call.data.split(":", 1)[1]
    SETTINGS[key] = not SETTINGS.get(key, False)
    save_settings()
    if key in {k for k, _ in _FUNC_TOGGLES}:
        tg_functions(call)
    else:
        tg_main(call)


def tg_apikey(call):
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_set_apikey")
    cur = SETTINGS.get("api_key", "")
    masked = f"{cur[:10]}...{cur[-4:]}" if len(cur) > 16 else ("(не задан)" if not cur else cur)
    kb = K()
    kb.add(B("❌ Отмена", callback_data=f"{CBT.PLUGIN_SETTINGS}:{UUID}"))
    _edit(call, f"<b>🔑 API ключ KOSell</b>\n\nТекущий: <code>{_html.escape(masked)}</code>\n\nОтправьте новый ключ:", kb)


def tg_balance(call):
    api = _get_api()
    if not api:
        bot.answer_callback_query(call.id, "❌ API ключ не задан", show_alert=True)
        return
    bal = api.balance()
    if not bal:
        bot.answer_callback_query(call.id, "❌ Ошибка получения баланса", show_alert=True)
        return
    kb = K()
    kb.add(_back_btn(f"{CBT.PLUGIN_SETTINGS}:{UUID}"))
    text = (
        f"<b>💰 Баланс KOSell</b>\n\n"
        f"Пользователь: <b>{_html.escape(str(bal.get('username', '—')))}</b>\n"
        f"USD: <b>{bal.get('balance_usd', 0)}</b>\n"
        f"RUB: <b>{bal.get('balance_rub', 0)}</b>\n"
    )
    _edit(call, text, kb)


_ui_page: dict = {}


def _save_page(key: str, page):
    try:
        _ui_page[key] = max(0, int(page))
    except Exception:
        _ui_page[key] = 0


def _page_of(key: str) -> int:
    return _ui_page.get(key, 0)


def _lot_link(lot_id) -> str:
    return f"https://funpay.com/lots/offer?id={lot_id}" if lot_id else ""


def tg_maps(call):
    page = int(call.data.split(":")[1]) if ":" in call.data else 0
    if page * 6 >= len(MAPPINGS):
        page = max(0, (len(MAPPINGS) - 1) // 6)
    _save_page("maps", page)
    per = 6
    start = page * per
    chunk = MAPPINGS[start:start + per]
    kb = K()
    for i, m in enumerate(chunk):
        idx = start + i
        label = f"{m.get('product_name', '?')} · {m.get('hours', '?')}ч · {m.get('tag') or 'лот ' + str(m.get('lot_id', '?'))}"
        kb.row(B(label[:60], callback_data=f"{P}_map:{idx}"))
    nav, _ = _nav(f"{P}_maps:", page, len(MAPPINGS), per)
    if nav:
        kb.row(*nav)
    kb.row(B("➕ Добавить привязку", callback_data=f"{P}_addmap:0"))
    kb.row(_back_btn(f"{CBT.PLUGIN_SETTINGS}:{UUID}"))
    _edit(call, f"<b>🔗 Привязки лотов ({len(MAPPINGS)})</b>\n\n"
                f"Каждая привязка: лот FunPay → игра KOSell + часы за 1 шт. Заказ определяется по метке "
                f"<code>rent: XXXXX</code> в описании лота.\n"
                f"Один товар можно привязать к нескольким лотам — при отсутствии аккаунтов "
                f"скроются все эти лоты.", kb)


def tg_map_detail(call):
    idx = int(call.data.split(":")[1])
    if idx >= len(MAPPINGS):
        bot.answer_callback_query(call.id, "Не найдено", show_alert=True)
        return
    m = MAPPINGS[idx]
    link = _lot_link(m.get("lot_id"))
    kb = K()
    kb.row(B("⏱ Часы", callback_data=f"{P}_map_hours:{idx}"), B("💱 Валюта", callback_data=f"{P}_map_cur:{idx}"))
    kb.row(B("🏷 Записать метку в лот", callback_data=f"{P}_map_tag:{idx}"))
    kb.row(B("🗑 Удалить", callback_data=f"{P}_map_del:{idx}"))
    kb.row(_back_btn(f"{P}_maps:{_page_of('maps')}"))
    text = (
        f"<b>🔗 Привязка</b>\n\n"
        f"Товар KOSell: <b>{_html.escape(str(m.get('product_name', '?')))}</b> (id {m.get('product_id')})\n"
        f"Лот FunPay: <code>{m.get('lot_id', '—')}</code>"
        + (f" · <a href=\"{link}\">открыть</a>\n" if link else "\n")
        + f"Метка в описании: <code>{('rent: ' + m['tag']) if m.get('tag') else 'нет (старая привязка по ID лота)'}</code>\n"
        f"Подкатегория: <code>{m.get('subcategory_id', '—')}</code>\n"
        f"Ключевое слово: <code>{_html.escape(str(m.get('title_keyword', '—')))}</code>\n"
        f"Часов за 1 шт: <b>{m.get('hours', '?')}</b>\n"
        f"Валюта: <b>{m.get('currency') or SETTINGS.get('currency')}</b>\n"
    )
    _edit(call, text, kb)


def tg_map_tag(call):
    idx = int(call.data.split(":")[1])
    if idx >= len(MAPPINGS):
        bot.answer_callback_query(call.id, "Не найдено", show_alert=True)
        return
    m = MAPPINGS[idx]
    if not m.get("lot_id"):
        bot.answer_callback_query(call.id, "У привязки нет лота FunPay", show_alert=True)
        return
    if not m.get("tag"):
        m["tag"] = _gen_tag()
        save_mappings()
    ok, err = _write_tag_to_lot(m["lot_id"], m["tag"])
    try:
        bot.answer_callback_query(call.id, "✅ Метка записана в описание лота" if ok else f"❌ {err}"[:190],
                                  show_alert=not ok)
    except Exception:
        pass
    tg_map_detail(call)


def tg_map_hours(call):
    idx = int(call.data.split(":")[1])
    if idx >= len(MAPPINGS):
        bot.answer_callback_query(call.id, "Не найдено", show_alert=True)
        return
    m = MAPPINGS[idx]
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_set_hours:{idx}")
    kb = K()
    link = _lot_link(m.get("lot_id"))
    if link:
        kb.row(B("🔗 Открыть лот на FunPay", url=link))
    kb.add(B("❌ Отмена", callback_data=f"{P}_map:{idx}"))
    name = _html.escape(str(m.get("product_name", "?")))
    lot_line = f"<code>{m.get('lot_id', '—')}</code>" + (f" · <a href=\"{link}\">открыть</a>" if link else "")
    _edit(call, f"<b>⏱ Часы аренды</b>\n\n"
                f"Товар: <b>{name}</b>\n"
                f"Лот FunPay: {lot_line}\n"
                f"Текущее значение: <b>{m.get('hours', '?')} ч</b>\n\n"
                f"Сколько часов аренды выдавать за покупку 1 шт этого лота?\n"
                f"Введите число от 1 до 720:", kb)


def tg_map_cur(call):
    idx = int(call.data.split(":")[1])
    m = MAPPINGS[idx]
    m["currency"] = "USD" if (m.get("currency") or SETTINGS.get("currency")) == "RUB" else "RUB"
    save_mappings()
    tg_map_detail(call)


def tg_map_del(call):
    idx = int(call.data.split(":")[1])
    kb = K()
    kb.row(B("✅ Удалить", callback_data=f"{P}_map_dely:{idx}"), B("❌ Нет", callback_data=f"{P}_map:{idx}"))
    _edit(call, "Удалить эту привязку?", kb)


def tg_map_del_yes(call):
    idx = int(call.data.split(":")[1])
    if idx < len(MAPPINGS):
        MAPPINGS.pop(idx)
        save_mappings()
    bot.answer_callback_query(call.id, "✅ Удалено")
    call.data = f"{P}_maps:{_page_of('maps')}"
    tg_maps(call)


_addmap_tmp: dict = {}


def tg_addmap(call):
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_manual_lot")
    kb = K()
    kb.row(B("📋 Выбрать из списка моих лотов", callback_data=f"{P}_addmap_list:0"))
    kb.row(B("❌ Отмена", callback_data=f"{P}_maps:{_page_of('maps')}"))
    _edit(call, "<b>➕ Новая привязка — шаг 1/3: лот</b>\n\n"
                "Отправьте ссылку на лот FunPay или его ID\n"
                "(напр. <code>https://funpay.com/lots/offer?id=63635527</code> или <code>63635527</code>):", kb)


def tg_addmap_list(call):
    page = int(call.data.split(":")[1]) if ":" in call.data else 0
    lots = []
    try:
        if cardinal_instance and cardinal_instance.profile:
            lots = cardinal_instance.profile.get_lots()
    except Exception as e:
        logger.error(f"{LP} get_lots failed: {e}")
    per = 7
    start = page * per
    chunk = lots[start:start + per]
    kb = K()
    for lot in chunk:
        title = (lot.description or str(lot.id))[:45]
        kb.row(B(f"{title} (id {lot.id})"[:60], callback_data=f"{P}_picklot:{lot.id}:{page}"))
    nav, _ = _nav(f"{P}_addmap_list:", page, len(lots), per)
    if nav:
        kb.row(*nav)
    kb.row(B("✍️ Отправить ссылку / ID лота", callback_data=f"{P}_addmap:0"))
    kb.row(_back_btn(f"{P}_maps:{_page_of('maps')}"))
    if not lots:
        _edit(call, "Лоты FunPay не загружены. Нажмите «Отправить ссылку / ID лота».", kb)
    else:
        _edit(call, "<b>➕ Шаг 1/3 — лот FunPay</b>\nВыберите свой лот:", kb)


def _load_products_cache(user_id):
    api = _get_api()
    products = api.products() if api else None
    info = _addmap_tmp.setdefault(user_id, {})
    info["_all"] = products if products else []
    info.pop("_filtered", None)
    info.pop("_exact", None)
    return products


def _addmap_cancel_kb():
    kb = K()
    kb.add(B("❌ Отмена", callback_data=f"{P}_maps:{_page_of('maps')}"))
    return kb


def _hours_prompt(lot_id) -> str:
    return (f"<b>➕ Новая привязка — шаг 2/3: часы</b>\n\n"
            f"Лот: <code>{lot_id}</code>\n\n"
            f"Сколько часов аренды выдавать за <b>1 шт.</b> этого лота?\n"
            f"Например, 2 ч за 1 шт.: если покупатель оплатит 2 шт., получит 4 ч.\n"
            f"Введите число от 1 до 720:")


def _product_list_kb(user_id, page: int):
    info = _addmap_tmp.get(user_id, {})
    products = info.get("_filtered")
    if products is None:
        products = info.get("_all", [])
    per = 8
    start = page * per
    chunk = products[start:start + per]
    exact = bool(info.get("_exact"))
    kb = K()
    for p in chunk:
        kb.row(B(f"{'✅ ' if exact else ''}{p.get('name')} · {p.get('available_accounts', 0)} шт"[:60],
                 callback_data=f"{P}_pickprod:{p.get('id')}"))
    nav, _ = _nav(f"{P}_prodlist:", page, len(products), per)
    if nav:
        kb.row(*nav)
    kb.row(B("🔍 Искать снова", callback_data=f"{P}_prodsearch"))
    kb.row(B("✍️ Ввести ID товара вручную", callback_data=f"{P}_prodmanual"))
    kb.row(B("❌ Отмена", callback_data=f"{P}_maps:{_page_of('maps')}"))
    head = "<b>➕ Новая привязка — шаг 3/3: игра</b>\n\n"
    if not products:
        if info.get("_filtered") is not None:
            text = head + ("По запросу ничего не найдено. Нажмите «Искать снова» и напишите название иначе "
                           "или введите ID товара вручную.")
        else:
            text = head + ("Список игр пуст (проверьте API ключ) — можно ввести ID товара вручную.")
    elif exact:
        text = head + "Точное совпадение. Нажмите, чтобы привязать:"
    elif info.get("_filtered") is not None:
        text = head + f"Найдено совпадений: {len(products)}. Выберите игру:"
    else:
        text = head + "Выберите игру из списка:"
    return text, kb


def _ask_game_text() -> str:
    return ("<b>➕ Новая привязка — шаг 3/3: игра</b>\n\n"
            "Напишите название игры (можно часть названия), я найду её на KOSell:")


def tg_pick_lot(call):
    parts = call.data.split(":")
    lot_id = parts[1]
    lots = []
    try:
        lots = cardinal_instance.profile.get_lots()
    except Exception:
        pass
    subcat, kw = None, ""
    for lot in lots:
        if str(lot.id) == str(lot_id):
            subcat = getattr(getattr(lot, "subcategory", None), "id", None)
            kw = (lot.description or "")[:40]
            break
    _addmap_tmp[call.from_user.id] = {"lot_id": lot_id, "subcategory_id": subcat, "title_keyword": kw}
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_set_newhours")
    _edit(call, _hours_prompt(lot_id), _addmap_cancel_kb())


def tg_addmap_manual(call):
    tg_addmap(call)


def tg_prodlist(call):
    page = int(call.data.split(":")[1]) if ":" in call.data else 0
    text, kb = _product_list_kb(call.from_user.id, page)
    _edit(call, text, kb)


def tg_prodsearch(call):
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_prodsearch")
    kb = K()
    kb.add(B("❌ Отмена", callback_data=f"{P}_maps:{_page_of('maps')}"))
    _edit(call, "<b>🔍 Поиск товара KOSell</b>\n\nВведите часть названия игры (напр. <code>counter</code>):", kb)


def tg_prodmanual(call):
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_prodmanual")
    kb = K()
    kb.add(B("❌ Отмена", callback_data=f"{P}_maps:{_page_of('maps')}"))
    _edit(call, "<b>✍️ ID товара KOSell</b>\n\nОтправьте числовой ID товара (из каталога KOSell):", kb)


def _resolve_product_name(user_id, pid) -> str:
    for p in (_addmap_tmp.get(user_id, {}).get("_all") or []):
        if str(p.get("id")) == str(pid):
            return p.get("name") or f"#{pid}"
    return f"#{pid}"


def _finish_addmap(chat_id, user_id, call=None):
    info = _addmap_tmp.get(user_id) or {}
    back = K()
    back.row(B("◀️ К привязкам", callback_data=f"{P}_maps:{_page_of('maps')}"))
    if not info.get("lot_id") or "product_id" not in info or not info.get("hours"):
        text = "❌ Данные добавления потеряны. Начните заново через «➕ Добавить привязку»."
        if call:
            _edit(call, text, back)
        else:
            bot.send_message(chat_id, text, reply_markup=back)
        return
    lot_id = str(info["lot_id"])
    existing = next((m for m in MAPPINGS if str(m.get("lot_id")) == lot_id), None)
    if existing:
        m = existing
        m.update({"product_id": info["product_id"], "product_name": info.get("product_name", ""),
                  "hours": info["hours"]})
    else:
        m = {
            "lot_id": lot_id,
            "subcategory_id": info.get("subcategory_id"),
            "title_keyword": info.get("title_keyword", ""),
            "product_id": info["product_id"],
            "product_name": info.get("product_name", ""),
            "hours": info["hours"],
            "currency": SETTINGS.get("currency", "RUB"),
        }
        MAPPINGS.append(m)
    if not m.get("tag"):
        m["tag"] = _gen_tag()
    _store_lot_texts(m)
    save_mappings()
    ok, err = _write_tag_to_lot(lot_id, m["tag"])
    _addmap_tmp.pop(user_id, None)
    text = (f"<b>✅ Привязка создана</b>\n\n"
            f"Игра: <b>{_html.escape(str(m.get('product_name', '')))}</b>\n"
            f"Лот: <code>{lot_id}</code>\n"
            f"Часов за 1 шт.: <b>{m['hours']}</b>\n"
            f"Метка: <code>rent: {m['tag']}</code>\n\n")
    if ok:
        text += "Метка добавлена в конец описания лота."
    else:
        text += (f"⚠️ Не удалось записать метку автоматически ({_html.escape(str(err))}).\n"
                 f"Добавьте её вручную в конец подробного описания лота: <code>rent: {m['tag']}</code>")
    if call:
        _edit(call, text, back)
    else:
        bot.send_message(chat_id, text, reply_markup=back, parse_mode="HTML")


def tg_pick_product(call):
    pid = call.data.split(":")[1]
    info = _addmap_tmp.setdefault(call.from_user.id, {})
    info["product_id"] = int(pid) if str(pid).isdigit() else pid
    info["product_name"] = _resolve_product_name(call.from_user.id, pid)
    _finish_addmap(call.message.chat.id, call.from_user.id, call=call)


TEXT_LABELS = {
    "text_delivery": "Выдача аккаунта",
    "text_extension": "Продление аренды",
    "text_friend_activated": "Режим друга включён",
    "text_friend_already": "Режим друга уже активен",
    "text_code": "Steam Guard код",
    "text_code_ask_login": "Код: запрос логина",
    "text_code_not_found": "Код: не найдено",
    "text_ask_which_account": "Какой аккаунт продлить",
    "text_extend_applied": "Продление применено",
    "text_extend_no_pending": "Продление: нет ожидающих",
    "text_review_bonus": "Бонус за отзыв",
    "text_partial": "Частичная выдача (друг)",
    "text_problem": "Сообщение при сбое",
    "text_rental_ended": "Окончание аренды (отзыв)",
    "text_password_pending": "Выдача: пароль готовится",
}

PARAM_DESC = {
    "friend_minutes": "Сколько минут действует режим «Для друга» после команды !friend (по истечении — снова продление).",
    "review_bonus_hours": "Сколько часов аренды добавлять покупателю за оставленный отзыв (списывается с баланса KOSell).",
    "balance_threshold": "Минимальный баланс KOSell (в выбранной валюте), ниже которого лоты автоматически скрываются.",
    "poll_sec": "Как часто (в секундах) проверять наличие аккаунтов и баланс KOSell для авто-скрытия лотов.",
    "ac_min_price": "Минимальная цена авто-лота в рублях («пол»). Если себестоимость × наценка выходит дешевле — ставится это значение. Применяется при создании и пересчёте цен. Минимум на FunPay — 1₽; ниже 1₽ можно только после подтверждения (есть риск блокировки на FunPay).",
    "tz_offset_hours": "Часовой пояс для показа времени покупателям (смещение от UTC). 3 = МСК. Допустимы отрицательные (напр. -3). Влияет только на отображение «Действует до», расчёты идут в UTC.",
}


def tg_params(call):
    s = SETTINGS
    kb = K()
    kb.row(B(f"💱 Валюта оплаты KOSell: {s.get('currency')}", callback_data=f"{P}_p_cur"))
    kb.row(B(f"👥 Режим «друг», мин: {s.get('friend_minutes')}", callback_data=f"{P}_p_set:friend_minutes"))
    kb.row(B(f"🎁 Бонус за отзыв, ч: {s.get('review_bonus_hours')}", callback_data=f"{P}_p_set:review_bonus_hours"))
    kb.row(B(f"⭐ Мин. звёзд для бонуса: {s.get('review_bonus_min_stars')}", callback_data=f"{P}_p_stars"))
    kb.row(B(f"💸 Порог баланса: {_money(s.get('balance_threshold', 0))}", callback_data=f"{P}_p_set:balance_threshold"))
    kb.row(B(f"💰 Мин. цена лота, ₽: {_money(s.get('ac_min_price', 15))}", callback_data=f"{P}_p_set:ac_min_price"))
    kb.row(B(f"⏲ Проверка склада/баланса, сек: {s.get('poll_sec')}", callback_data=f"{P}_p_set:poll_sec"))
    kb.row(B(f"🕒 Часовой пояс ({_tz_label(int(s.get('tz_offset_hours', 3) or 0))}): {s.get('tz_offset_hours', 3)}",
             callback_data=f"{P}_p_set:tz_offset_hours"))
    kb.row(_back_btn(f"{CBT.PLUGIN_SETTINGS}:{UUID}"))
    _edit(call, "<b>⚙️ Параметры</b>\n\n"
                "💱 <b>Валюта</b> — в какой валюте списывать с вашего баланса KOSell за аренду.\n"
                "⭐ <b>Мин. звёзд</b> - минимальное количество звезд для получения бонуса за отзыв.\n"
                "Остальное — нажмите для ввода значения.", kb)


def tg_p_cur(call):
    SETTINGS["currency"] = "USD" if SETTINGS.get("currency") == "RUB" else "RUB"
    save_settings()
    tg_params(call)


def tg_p_stars(call):
    cur = int(SETTINGS.get("review_bonus_min_stars", 5) or 5)
    SETTINGS["review_bonus_min_stars"] = (cur % 5) + 1
    save_settings()
    tg_params(call)


_sub_min_pending: dict = {}


def tg_p_subok(call):
    uid = call.from_user.id
    val = _sub_min_pending.pop(uid, None)
    if val is None:
        bot.answer_callback_query(call.id, "Нечего подтверждать", show_alert=True)
        return
    SETTINGS["ac_min_price"] = val
    SETTINGS["ac_allow_sub_rub"] = True
    save_settings()
    t = _ac_tpl()
    if t:
        t["min_price"] = val
        SETTINGS["ac_template"] = t
        save_settings()
    _price_cache.clear()
    kb = K()
    kb.row(B("◀️ Назад", callback_data=f"{P}_params"))
    _edit(call, f"✅ Мин. цена лота: <b>{_money(val)}₽</b>", kb)


def tg_p_set(call):
    key = call.data.split(":")[1]
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_pset:{key}")
    kb = K()
    kb.add(B("❌ Отмена", callback_data=f"{P}_params"))
    desc = PARAM_DESC.get(key, "")
    cur = SETTINGS.get(key)
    _edit(call, f"<b>✏️ Изменение параметра</b>\n\n{desc}\n\nТекущее значение: <b>{cur}</b>\n\nОтправьте новое число:", kb)


def tg_texts(call):
    page = int(call.data.split(":")[1]) if ":" in call.data else 0
    keys = list(DEFAULT_TEXTS.keys())
    if page * 7 >= len(keys):
        page = max(0, (len(keys) - 1) // 7)
    _save_page("texts", page)
    per = 7
    start = page * per
    chunk = keys[start:start + per]
    kb = K()
    for key in chunk:
        kb.row(B(f"✏️ {TEXT_LABELS.get(key, key)}", callback_data=f"{P}_text:{key}"))
    nav, _ = _nav(f"{P}_texts:", page, len(keys), per)
    if nav:
        kb.row(*nav)
    kb.row(_back_btn(f"{CBT.PLUGIN_SETTINGS}:{UUID}"))
    _edit(call, "<b>✏️ Тексты для FunPay</b>\n\nВсе сообщения покупателям можно изменить.", kb)


def tg_text_edit(call):
    key = call.data.split(":", 1)[1]
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_settext:{key}")
    cur = get_text(key)
    placeholders = re.findall(r"\{(\w+)\}", DEFAULT_TEXTS.get(key, ""))
    ph = ", ".join(f"<code>{{{p}}}</code>" for p in dict.fromkeys(placeholders)) or "нет"
    kb = K()
    kb.row(B("♻️ Сбросить по умолчанию", callback_data=f"{P}_textreset:{key}"))
    kb.row(B("❌ Отмена", callback_data=f"{P}_texts:{_page_of('texts')}"))
    _edit(call, f"<b>✏️ {TEXT_LABELS.get(key, key)}</b>\n\n"
                f"Текущий текст:\n<code>{_html.escape(cur)}</code>\n\n"
                f"Доступные переменные: {ph}\n\nОтправьте новый текст:", kb)


def tg_text_reset(call):
    key = call.data.split(":", 1)[1]
    SETTINGS["texts"][key] = DEFAULT_TEXTS.get(key, "")
    save_settings()
    bot.answer_callback_query(call.id, "♻️ Сброшено")
    call.data = f"{P}_texts:{_page_of('texts')}"
    tg_texts(call)


def tg_msg_dispatch(message):
    chat_id = message.chat.id
    user_id = message.from_user.id
    text = (message.text or "").strip()
    sd = tg.get_state(chat_id, user_id)
    if not sd:
        return
    state = sd.get("state", "") if isinstance(sd, dict) else ""
    if not state.startswith(P):
        return

    try:
        bot.delete_message(chat_id, message.message_id)
    except Exception:
        pass

    def done_kb(cb):
        kb = K()
        kb.row(B("◀️ Назад", callback_data=cb))
        return kb

    if state == f"{P}_set_apikey":
        tg.clear_state(chat_id, user_id, True)
        key = _sanitize_key(text)
        back_kb = done_kb(f"{CBT.PLUGIN_SETTINGS}:{UUID}")
        if not key:
            try:
                bot.send_message(chat_id, "❌ Пустой ключ. Отправьте API-ключ ещё раз.", reply_markup=back_kb)
            except Exception:
                pass
            return
        SETTINGS["api_key"] = key
        save_settings()
        bal = None
        for _ in range(2):
            try:
                api = _get_api()
                bal = api.balance() if api else None
            except Exception as e:
                logger.warning(f"{LP} apikey balance check error: {e}")
                bal = None
            if bal:
                break
            time.sleep(1.5)
        if bal:
            extra = f"\nБаланс: {bal.get('balance_rub', 0)} RUB / {bal.get('balance_usd', 0)} USD"
        else:
            extra = ("\n⚠️ Ключ сохранён, но баланс получить не удалось. "
                     "Это может быть временный сбой сети/KOSell — проверьте позже. "
                     "Если повторяется — проверьте правильность ключа.")
        try:
            bot.send_message(chat_id, f"✅ API ключ сохранён (длина {len(key)}).{extra}", reply_markup=back_kb)
        except Exception as e:
            logger.error(f"{LP} apikey send_message error: {e}")

    elif state.startswith(f"{P}_set_hours:"):
        idx = int(state.split(":")[1])
        tg.clear_state(chat_id, user_id, True)
        if text.isdigit() and idx < len(MAPPINGS):
            MAPPINGS[idx]["hours"] = max(KOSELL_MIN_HOURS, min(720, int(text)))
            save_mappings()
            bot.send_message(chat_id, f"✅ Часы: {MAPPINGS[idx]['hours']}", reply_markup=done_kb(f"{P}_map:{idx}"))
        else:
            bot.send_message(chat_id, "❌ Нужно число 3-720.", reply_markup=done_kb(f"{P}_map:{idx}"))

    elif state in (f"{P}_stat_fee", f"{P}_stat_rate"):
        tg.clear_state(chat_id, user_id, True)
        is_fee = state == f"{P}_stat_fee"
        try:
            v = float(text.replace(",", ".").replace("%", "").strip())
        except Exception:
            v = None
        ok = v is not None and ((0 <= v <= 100) if is_fee else (0 < v <= 1000))
        if not ok:
            bot.send_message(chat_id, "❌ Неверное число. Откройте «Статистика» и попробуйте ещё раз.",
                             reply_markup=done_kb(f"{P}_stats:day"))
            return
        SETTINGS["fp_fee_percent" if is_fee else "usd_rub_rate"] = v
        save_settings()
        bot.send_message(chat_id, f"✅ {'Комиссия FunPay' if is_fee else 'Курс USD→RUB'}: {v:g}{'%' if is_fee else ''}",
                         reply_markup=done_kb(f"{P}_stats:day"))

    elif state == f"{P}_ac_fixpct":
        tg.clear_state(chat_id, user_id, True)
        try:
            v = round(float(text.replace(",", ".").replace("%", "").strip()), 2)
            if not (0 < v <= 500):
                raise ValueError
        except Exception:
            bot.send_message(chat_id, "❌ Нужно число больше 0 (процент). Откройте предпросмотр и попробуйте ещё раз.",
                             reply_markup=done_kb(f"{P}_ac_prev:0"))
            return
        SETTINGS["loss_fix_pct"] = v
        save_settings()
        bot.send_message(chat_id, f"✅ Процент наценки для убыточных цен: <b>{_pct(v)}%</b>",
                         reply_markup=done_kb(f"{P}_ac_prev:0"), parse_mode="HTML")

    elif state == f"{P}_manual_lot":
        tg.clear_state(chat_id, user_id, True)
        m = re.search(r"id=(\d+)", text) or re.search(r"(\d{4,})", text)
        if not m:
            bot.send_message(chat_id, "❌ Не нашёл ID. Отправьте число или ссылку вида .../offer?id=12345.",
                             reply_markup=done_kb(f"{P}_maps:{_page_of('maps')}"))
            return
        lot_id = m.group(1)
        _addmap_tmp[user_id] = {"lot_id": lot_id, "subcategory_id": None, "title_keyword": ""}
        msg = bot.send_message(chat_id, _hours_prompt(lot_id), reply_markup=_addmap_cancel_kb(), parse_mode="HTML")
        tg.set_state(chat_id, msg.message_id, user_id, f"{P}_set_newhours")

    elif state == f"{P}_set_newhours":
        tg.clear_state(chat_id, user_id, True)
        info = _addmap_tmp.get(user_id, {})
        if "lot_id" not in info:
            bot.send_message(chat_id, "❌ Данные добавления потеряны. Начните заново.",
                             reply_markup=done_kb(f"{P}_maps:{_page_of('maps')}"))
            return
        if not text.isdigit() or not (1 <= int(text) <= 720):
            msg = bot.send_message(chat_id, "❌ Нужно число от 1 до 720. Введите ещё раз:",
                                   reply_markup=_addmap_cancel_kb())
            tg.set_state(chat_id, msg.message_id, user_id, f"{P}_set_newhours")
            return
        info["hours"] = int(text)
        _load_products_cache(user_id)
        kb = K()
        kb.row(B("✍️ Ввести ID товара вручную", callback_data=f"{P}_prodmanual"))
        kb.row(B("❌ Отмена", callback_data=f"{P}_maps:{_page_of('maps')}"))
        msg = bot.send_message(chat_id, _ask_game_text(), reply_markup=kb, parse_mode="HTML")
        tg.set_state(chat_id, msg.message_id, user_id, f"{P}_prodsearch")

    elif state == f"{P}_prodsearch":
        tg.clear_state(chat_id, user_id, True)
        info = _addmap_tmp.setdefault(user_id, {})
        if "_all" not in info:
            _load_products_cache(user_id)
        allp = info.get("_all") or []

        def _nq(x):
            return re.sub(r"[\W_]+", " ", str(x or "").lower()).strip()

        q = _nq(text)
        exact = [p for p in allp if _nq(p.get("name")) == q]
        if exact:
            found = exact
        else:
            found = [p for p in allp if q and q in _nq(p.get("name"))]
            if not found and q:
                scored = sorted(((difflib.SequenceMatcher(None, q, _nq(p.get("name"))).ratio(), p) for p in allp),
                                key=lambda t: t[0], reverse=True)
                found = [p for sc, p in scored[:8] if sc >= 0.5]
        info["_filtered"] = found
        info["_exact"] = bool(exact) and len(exact) == 1
        text_pl, kb_pl = _product_list_kb(user_id, 0)
        bot.send_message(chat_id, text_pl, reply_markup=kb_pl, parse_mode="HTML")

    elif state == f"{P}_prodmanual":
        tg.clear_state(chat_id, user_id, True)
        info = _addmap_tmp.setdefault(user_id, {})
        m = re.search(r"\d+", text)
        if not m:
            bot.send_message(chat_id, "❌ Нужен числовой ID товара.", reply_markup=done_kb(f"{P}_maps:{_page_of('maps')}"))
            return
        pid = m.group()
        info["product_id"] = int(pid)
        info["product_name"] = _resolve_product_name(user_id, pid)
        _finish_addmap(chat_id, user_id)

    elif state.startswith(f"{P}_pset:"):
        key = state.split(":")[1]
        tg.clear_state(chat_id, user_id, True)
        cur_sym = {"USD": "$", "RUB": "₽"}.get(SETTINGS.get("currency", "RUB"), SETTINGS.get("currency", ""))
        labels = {
            "friend_minutes": "Окно режима «друг» (мин)",
            "review_bonus_hours": "Бонус за отзыв (ч)",
            "balance_threshold": f"Порог баланса ({cur_sym})",
            "poll_sec": "Проверка склада/баланса (сек)",
            "ac_min_price": "Мин. цена лота (₽)",
            "tz_offset_hours": "Часовой пояс (ч)",
        }
        nice = labels.get(key, key)
        float_keys = {"balance_threshold", "ac_min_price"}
        try:
            num = float(text.replace(",", "."))
            if key in float_keys:
                val = round(num, 2)
                if key == "ac_min_price" and val <= 0:
                    raise ValueError("positive")
                if key == "ac_min_price" and val < 1:
                    _sub_min_pending[user_id] = val
                    kb = K()
                    kb.row(B("✅ Да, уверен", callback_data=f"{P}_p_subok"))
                    kb.row(B("❌ Отмена", callback_data=f"{P}_params"))
                    bot.send_message(chat_id,
                                     f"⚠️ <b>Минимальная цена {_money(val)}₽ ниже минимальной на FunPay (1₽)</b>\n\n"
                                     "Лоты дешевле 1₽ могут привести к <b>блокировке вашего аккаунта на FunPay</b>.\n\n"
                                     "Вы уверены?", reply_markup=kb, parse_mode="HTML")
                    return
            else:
                val = int(num)
                if num != val:
                    raise ValueError("only_int")
                if key == "tz_offset_hours":
                    val = max(-12, min(14, val))
            SETTINGS[key] = val
            if key == "ac_min_price":
                SETTINGS["ac_allow_sub_rub"] = False
            save_settings()
            if key == "ac_min_price":
                t = _ac_tpl()
                if t:
                    t["min_price"] = val
                    SETTINGS["ac_template"] = t
                    save_settings()
                try:
                    _price_cache.clear()
                except Exception:
                    pass
            bot.send_message(chat_id, f"✅ <b>{nice}</b>: {_money(val)}",
                             reply_markup=done_kb(f"{P}_params"), parse_mode="HTML")
        except ValueError as ve:
            if str(ve) == "positive":
                bot.send_message(chat_id, "❌ Цена должна быть больше 0.", reply_markup=done_kb(f"{P}_params"))
            elif str(ve) == "only_int":
                bot.send_message(chat_id, "❌ Здесь нужно целое число.", reply_markup=done_kb(f"{P}_params"))
            else:
                bot.send_message(chat_id, "❌ Нужно число.", reply_markup=done_kb(f"{P}_params"))
        except Exception:
            bot.send_message(chat_id, "❌ Нужно число.", reply_markup=done_kb(f"{P}_params"))

    elif state.startswith(f"{P}_settext:"):
        key = state.split(":", 1)[1]
        tg.clear_state(chat_id, user_id, True)
        SETTINGS["texts"][key] = text
        save_settings()
        bot.send_message(chat_id, f"✅ Текст «{key}» обновлён.", reply_markup=done_kb(f"{P}_texts:{_page_of('texts')}"))

    elif state == f"{P}_ac_w_dcustom":
        tg.clear_state(chat_id, user_id, True)
        hrs = []
        for tok in re.split(r"[,\s]+", text.strip()):
            if tok.isdigit():
                h = max(KOSELL_MIN_HOURS, min(720, int(tok)))
                if h not in hrs:
                    hrs.append(h)
        if hrs:
            _ac_wizard.setdefault(user_id, {})["durations"] = sorted(hrs)
            _ac_w_goto(chat_id, user_id, f"{P}_ac_w_sum_ru",
                       f"<b>Шаг 2/6 — краткое описание (RU)</b>\n\n{AC_PLACEHOLDER_HINT}\n\n"
                       f"Пример:\n<code>🟩 АВТОВЫДАЧА {PH_GAME} STEAM {PH_TIME}</code>")
        else:
            _wiz_msg(chat_id, user_id, "❌ Пример: 3, 24, 72, 168\nОтправьте часы ещё раз.",
                     done_kb(f"{P}_ac"))
            tg.set_state(chat_id, _ac_wizard.get(user_id, {}).get("message_id", message.message_id),
                         user_id, f"{P}_ac_w_dcustom")

    elif state == f"{P}_ac_w_sum_ru":
        tg.clear_state(chat_id, user_id, True)
        _ac_wizard.setdefault(user_id, {})["summary_ru"] = text
        _ac_w_goto(chat_id, user_id, f"{P}_ac_w_sum_en",
                   "<b>Шаг 3/6 — краткое описание (EN)</b>\n\n"
                   f"Тот же смысл на английском. {PH_TIME} / {PH_GAME} работают так же.\n"
                   f"До ~70 символов.")

    elif state == f"{P}_ac_w_sum_en":
        tg.clear_state(chat_id, user_id, True)
        _ac_wizard.setdefault(user_id, {})["summary_en"] = text
        _ac_w_goto(chat_id, user_id, f"{P}_ac_w_desc_ru",
                   f"<b>Шаг 4/6 — подробное описание (RU)</b>\n\n{AC_PLACEHOLDER_HINT}")

    elif state == f"{P}_ac_w_desc_ru":
        tg.clear_state(chat_id, user_id, True)
        _ac_wizard.setdefault(user_id, {})["desc_ru"] = text
        _ac_w_goto(chat_id, user_id, f"{P}_ac_w_desc_en",
                   "<b>Шаг 5/6 — подробное описание (EN)</b>\n\nАнглийская версия описания.")

    elif state == f"{P}_ac_w_desc_en":
        tg.clear_state(chat_id, user_id, True)
        _ac_wizard.setdefault(user_id, {})["desc_en"] = text
        kb = K()
        kb.row(B("📈 Наценка % от себестоимости KOSell", callback_data=f"{P}_ac_w_pmode:markup"))
        kb.row(B("💰 Своя цена ₽ на каждое время", callback_data=f"{P}_ac_w_pmode:fixed"))
        kb.row(B("❌ Отмена", callback_data=f"{P}_ac"))
        _wiz_msg(chat_id, user_id,
                 "<b>Шаг 6/6 — цены</b>\n\n"
                 "• <b>Наценка</b> — берём себестоимость KOSell по каждому времени и добавляем ваш %.\n"
                 "• <b>Своя цена</b> — вы вручную вписываете цену в ₽ для покупателя отдельно "
                 "на каждое время (3 часа, 1 день, …).\n\n"
                 "Цена ставится в лот ровно такая, как рассчитана или указана вами — "
                 "комиссия FunPay не пересчитывается. Минимальная цена на FunPay — 1₽.", kb)

    elif state == f"{P}_ac_w_markup":
        tg.clear_state(chat_id, user_id, True)
        try:
            _ac_wizard.setdefault(user_id, {})["markup_percent"] = round(float(text.replace(",", ".")), 2)
        except Exception:
            _wiz_msg(chat_id, user_id, "❌ Нужно число (процент). Отправьте ещё раз, напр. <code>50</code>.",
                     done_kb(f"{P}_ac"))
            tg.set_state(chat_id, _ac_wizard.get(user_id, {}).get("message_id", message.message_id),
                         user_id, f"{P}_ac_w_markup")
            return
        _ac_finish(chat_id, user_id)

    elif state == f"{P}_ac_reprice_pct":
        tg.clear_state(chat_id, user_id, True)
        try:
            pct = round(float(text.replace(",", ".")), 2)
        except Exception:
            _wiz_msg(chat_id, user_id, "❌ Нужно число (процент). Напр. <code>8</code>.", done_kb(f"{P}_ac"))
            tg.set_state(chat_id, _ac_wizard.get(user_id, {}).get("message_id", message.message_id),
                         user_id, f"{P}_ac_reprice_pct")
            return
        t = _ac_tpl()
        t["price_mode"] = "markup"
        t["markup_percent"] = pct
        SETTINGS["ac_template"] = t
        save_settings()
        _price_cache.clear()
        mid = _ac_wizard.get(user_id, {}).get("message_id", message.message_id)
        if not _ac_begin("Пересчёт цен…"):
            _wiz_msg(chat_id, user_id, "Уже идёт другой процесс — дождитесь завершения.", done_kb(f"{P}_ac"))
            return
        _wiz_msg(chat_id, user_id,
                 f"♻️ Запускаю пересчёт по наценке <b>{_pct(pct)}%</b>…\n\n<code>{_bar(0, 1)}</code>", None)
        threading.Thread(target=_reprice_run, args=(user_id, chat_id, mid), daemon=True).start()

    elif state == f"{P}_ac_e_markup":
        tg.clear_state(chat_id, user_id, True)
        try:
            pct = round(float(text.replace(",", ".")), 2)
        except Exception:
            _wiz_msg(chat_id, user_id, "❌ Нужно число (процент). Напр. <code>5</code>.", done_kb(f"{P}_ac_edit"))
            tg.set_state(chat_id, _ac_wizard.get(user_id, {}).get("message_id", message.message_id),
                         user_id, f"{P}_ac_e_markup")
            return
        t = _ac_tpl()
        t["price_mode"] = "markup"
        t["markup_percent"] = pct
        SETTINGS["ac_template"] = t
        save_settings()
        _price_cache.clear()
        _wiz_msg(chat_id, user_id,
                 f"✅ Наценка обновлена: <b>{_pct(pct)}%</b>.\n\nДля уже созданных лотов нажмите "
                 f"«♻️ Пересчитать цены».", done_kb(f"{P}_ac_edit"))

    elif state == f"{P}_ac_e_title":
        tg.clear_state(chat_id, user_id, True)
        ru, en = (text.split("|||", 1) + [""])[:2]
        ru = ru.strip()
        en = en.strip() or _ascii(ru)
        t = _ac_tpl()
        t["summary_ru"] = ru
        t["summary_en"] = en
        SETTINGS["ac_template"] = t
        save_settings()
        _wiz_msg(chat_id, user_id,
                 f"✅ Название обновлено.\n\nRU: <code>{_html.escape(ru)}</code>\n"
                 f"EN: <code>{_html.escape(en)}</code>", done_kb(f"{P}_ac_edit"))

    elif state == f"{P}_ac_e_desc":
        tg.clear_state(chat_id, user_id, True)
        ru, en = (text.split("|||", 1) + [""])[:2]
        ru = ru.strip()
        en = en.strip() or _ascii(ru)
        t = _ac_tpl()
        t["desc_ru"] = ru
        t["desc_en"] = en
        SETTINGS["ac_template"] = t
        save_settings()
        _wiz_msg(chat_id, user_id, "✅ Описание обновлено.", done_kb(f"{P}_ac_edit"))

    elif state == f"{P}_ac_w_fixprice":
        tg.clear_state(chat_id, user_id, True)
        w = _ac_wizard.setdefault(user_id, {})
        durs = w.get("durations") or [3, 24, 72, 168]
        idx = int(w.get("fix_idx", 0))
        try:
            price = float(text.replace(",", "."))
        except Exception:
            _wiz_msg(chat_id, user_id,
                     f"❌ Нужно число. Цена для <b>{_format_kostime(durs[idx])}</b> (₽):",
                     done_kb(f"{P}_ac"))
            tg.set_state(chat_id, w.get("message_id", message.message_id), user_id, f"{P}_ac_w_fixprice")
            return
        if price <= 0:
            _wiz_msg(chat_id, user_id,
                     f"❌ Цена должна быть больше 0. Цена для <b>{_format_kostime(durs[idx])}</b> (₽):",
                     done_kb(f"{P}_ac"))
            tg.set_state(chat_id, w.get("message_id", message.message_id), user_id, f"{P}_ac_w_fixprice")
            return
        if price < 1:
            w["sub_pending"] = {"idx": idx, "price": price}
            kb = K()
            kb.row(B("✅ Да, уверен", callback_data=f"{P}_ac_w_subok"))
            kb.row(B("✏️ Ввести другую цену", callback_data=f"{P}_ac_w_subno"))
            kb.row(B("❌ Отмена", callback_data=f"{P}_ac"))
            _wiz_msg(chat_id, user_id,
                     f"⚠️ <b>Цена {_money(price)}₽ ниже минимальной на FunPay (1₽)</b>\n\n"
                     "Лоты дешевле 1₽ могут привести к <b>блокировке вашего аккаунта на FunPay</b>.\n\n"
                     "Вы уверены, что хотите поставить такую цену?", kb)
            return
        w.setdefault("fixed_prices", {})[str(durs[idx])] = price
        w["fix_idx"] = idx + 1
        _ac_ask_fixprice(chat_id, user_id)

    elif state == f"{P}_ac_w_usd":
        tg.clear_state(chat_id, user_id, True)
        try:
            rate = float(text.replace(",", "."))
        except Exception:
            _wiz_msg(chat_id, user_id, "❌ Нужно число (курс). Напр. <code>95</code>.", done_kb(f"{P}_ac"))
            tg.set_state(chat_id, _ac_wizard.get(user_id, {}).get("message_id", message.message_id),
                         user_id, f"{P}_ac_w_usd")
            return
        _ac_wizard.setdefault(user_id, {})["usd_rub"] = rate
        SETTINGS["ac_usd_rub"] = rate
        save_settings()
        _ac_finish(chat_id, user_id)


AC_PLACEHOLDER_HINT = (
    f"<b>Плейсхолдеры</b> (подставляются в каждый лот автоматически):\n"
    f"• <code>{PH_TIME}</code> — время аренды со склонением (3 часа, 1 день, 2 дня…)\n"
    f"• <code>{PH_GAME}</code> — название игры\n\n"
    f"Не указывайте игру и время вручную — только плейсхолдеры.\n\n"
    f"<b>Команды покупателя</b> (добавьте их в подробное описание):\n"
    f"• <code>!код логин</code> — прислать актуальный код Steam Guard для выданного аккаунта.\n"
    f"• <code>!прод логин</code> — продлить аренду этого же аккаунта (после повторной оплаты лота).\n"
    f"• <code>!friend</code> — режим «для друга»: см. ниже.\n\n"
    f"<b>Как работает <code>!friend</code></b> (объясните это покупателю):\n"
    f"По умолчанию, если покупатель оплачивает лот повторно, бот <b>продлевает</b> его текущий "
    f"аккаунт (то же время на том же аккаунте). Команда <code>!friend</code> включает на несколько "
    f"минут режим, при котором следующая оплата выдаёт <b>новый отдельный аккаунт</b>, а не продлевает "
    f"старый. Нужна, когда хотят играть вдвоём (себе и другу) или взять второй аккаунт параллельно.\n"
    f"Порядок: написать <code>!friend</code> → оплатить лот ещё раз в течение окна (по умолчанию "
    f"~10 мин) → бот выдаст второй аккаунт. Окно настраивается в параметрах плагина.\n\n"
    f"<i>{FP_LIMITS_HINT}</i>"
)


def _ac_durations_label(tpl: "dict | None" = None) -> str:
    t = tpl or _ac_tpl()
    ds = t.get("durations") or []
    return ", ".join(f"{h}ч" if h < 48 else f"{h//24}д" for h in ds) or "—"


def _ac_price_label(tpl: "dict | None" = None) -> str:
    t = tpl or _ac_tpl()
    if t.get("price_mode") == "fixed":
        fp = t.get("fixed_prices") or {}
        if fp:
            parts = []
            for h in (t.get("durations") or []):
                v = fp.get(str(h), fp.get(h))
                if v is not None:
                    lbl = f"{h}ч" if h < 48 else f"{h//24}д"
                    parts.append(f"{lbl}={int(v)}₽")
            return "фикс. " + ", ".join(parts) if parts else "фикс."
        return f"фикс. {int(t.get('fixed_public_rub') or 0)}₽"
    return f"наценка {_pct(t.get('markup_percent', 0))}%"


def _ac_count_missing() -> int:
    api = _get_api()
    if not api or not _ac_has_template():
        return 0
    tpl = _ac_tpl()
    have = _existing_lot_keys()
    n = 0
    prods = {int(p["id"]): p for p in (_products(api) or [])}
    for sg in _all_sellable_games(api):
        prod = prods.get(sg["product_id"])
        if not prod:
            continue
        for h in _durations_for(prod, tpl):
            if (sg["product_id"], h) not in have:
                n += 1
    return n


def tg_ac_menu(call):
    try:
        bot.answer_callback_query(call.id, "⏳ Загружаю каталог…")
    except Exception:
        pass
    api = _get_api()
    mp = _fetch_map()
    api_err = ""
    sellable = 0
    if not api:
        api_err = "🔑 <b>API-ключ KOSell не задан.</b> Откройте «🔑 API ключ» и вставьте ключ."
    else:
        prods = _products(api)
        if prods is None:
            api_err = ("⛔️ <b>KOSell API не отвечает или ключ неверный</b> (401 invalid_api_key).\n"
                       "Проверьте ключ в «🔑 API ключ» — без него список игр пуст.")
        else:
            sellable = len(_all_sellable_games(api))
    missing = _ac_count_missing() if (_ac_has_template() and not api_err) else 0
    run_banner = ""
    if _ac_running.get("on"):
        rt = _ac_running.get("title", "Процесс")
        rd, rtot = _ac_running.get("done", 0), _ac_running.get("total", 0)
        rv, rc = _ac_running.get("verb", "Готово"), _ac_running.get("created", 0)
        eta = ""
        st = _ac_running.get("started")
        if st and rd and rd < rtot:
            rem = max(0.0, (time.time() - st) / rd * (rtot - rd))
            eta = f" · осталось {_fmt_eta(rem)}"
        run_banner = (f"⏳ <b>Идёт: {rt}</b>\n<code>{_bar(rd, rtot)}</code>\n"
                      f"{rv}: {rc} из {rtot}{eta}\n\n")
    kb = K()
    if _ac_running.get("on"):
        kb.row(B("🔄 Обновить статус", callback_data=f"{P}_ac"))
    if _ac_has_template():
        tpl = _ac_tpl()
        kb.row(B(f"➕ Создать недостающие ({missing})", callback_data=f"{P}_ac_miss"))
        kb.row(B("✏️ Изменить шаблон", callback_data=f"{P}_ac_edit"),
               B("⚙️ Заново", callback_data=f"{P}_ac_w_start"))
        kb.row(B("👁 Предпросмотр цен", callback_data=f"{P}_ac_prev:0"),
               B("♻️ Пересчитать цены", callback_data=f"{P}_ac_reprice"))
        text = (
            f"<b>📦 Создание лотов KOSell</b>\n\n"
            + (api_err + "\n\n" if api_err else "")
            + f"Шаблон сохранён. Длительности: <b>{_ac_durations_label(tpl)}</b>\n"
            f"Цены: <b>{_ac_price_label(tpl)}</b>\n\n"
            f"Игр на KOSell (карта + «Прочие»): <b>{sellable}</b>\n"
            f"Недостающих лотов: <b>{missing}</b>\n\n"
            f"Повторный запуск создаёт только то, чего ещё нет в привязках."
        )
    else:
        kb.row(B("▶️ Начать мастер настройки", callback_data=f"{P}_ac_w_start"))
        text = (
            f"<b>📦 Создание лотов KOSell</b>\n\n"
            + (api_err + "\n\n" if api_err else "")
            + f"Разовый мастер: задаёте шаблон текстов ({PH_TIME}, {PH_GAME}), "
            f"длительности и цены — затем бот создаёт лоты на FunPay.\n\n"
            f"Игр доступно: <b>{sellable}</b> (своя категория + «Прочие игры»)\n"
            f"Карта игр: <b>{len((mp or {}).get('games', []))}</b> записей"
        )
    dbg = "🟢" if SETTINGS.get("ac_debug") else "⚪️"
    kb.row(B("🔄 Обновить карту", callback_data=f"{P}_ac_refresh"),
           B(f"{dbg} Debug", callback_data=f"{P}_ac_dbg"))
    kb.row(B("🗑 Удалить ВСЕ лоты", callback_data=f"{P}_ac_delall"))
    kb.row(_back_btn(f"{CBT.PLUGIN_SETTINGS}:{UUID}"))
    text = run_banner + text
    text += "\n\n<i>Данные кэшируются на 15 мин — после «Обновить карту» первый расчёт дольше.</i>"
    _edit(call, text, kb)


def tg_ac_dbg(call):
    SETTINGS["ac_debug"] = not SETTINGS.get("ac_debug")
    save_settings()
    state = "включён" if SETTINGS["ac_debug"] else "выключен"
    bot.answer_callback_query(call.id, f"Debug-режим {state}")
    tg_ac_menu(call)


def tg_ac_w_start(call):
    uid = call.from_user.id
    _ac_wizard[uid] = {"message_id": call.message.message_id}
    tg_ac_w_dur(call)


def tg_ac_w_dur(call):
    kb = K()
    for name, ds in DURATION_PRESETS.items():
        lbl = ", ".join(f"{h}ч" if h < 48 else f"{h//24}д" for h in ds)
        kb.row(B(f"{name}: {lbl}", callback_data=f"{P}_ac_w_dpre:{name}"))
    kb.row(B("✍️ Свой список", callback_data=f"{P}_ac_w_dcustom"))
    kb.row(_back_btn(f"{P}_ac"))
    _edit(call, "<b>Шаг 1/6 — длительности</b>\n\nСколько лотов на одну игру (по одному на каждое время):\n"
                "выберите пресет или введите часы через запятую.", kb)


def tg_ac_w_dpre(call):
    uid = call.from_user.id
    name = call.data.split(":", 1)[1]
    if name in DURATION_PRESETS:
        _ac_wizard.setdefault(uid, {})["durations"] = list(DURATION_PRESETS[name])
    tg.set_state(call.message.chat.id, call.message.message_id, uid, f"{P}_ac_w_sum_ru")
    kb = K()
    kb.add(B("❌ Отмена", callback_data=f"{P}_ac"))
    _edit(call, f"<b>Шаг 2/6 — краткое описание (RU)</b>\n\n{AC_PLACEHOLDER_HINT}\n\n"
                f"Пример:\n<code>🟩 АВТОВЫДАЧА 🌿 АРЕНДА {PH_GAME} STEAM 🌿 {PH_TIME}</code>", kb)


def tg_ac_w_dcustom(call):
    tg.set_state(call.message.chat.id, call.message.message_id, call.from_user.id, f"{P}_ac_w_dcustom")
    kb = K()
    kb.add(B("❌ Отмена", callback_data=f"{P}_ac"))
    _edit(call, "<b>✍️ Свой список длительностей</b>\n\nЧасы через запятую: <code>3, 24, 72, 168</code>", kb)


def _ac_w_goto(chat_id, uid, state, text):
    kb = K()
    kb.row(B("❌ Отмена", callback_data=f"{P}_ac"))
    mid = _wiz_msg(chat_id, uid, text, kb)
    tg.set_state(chat_id, mid, uid, state)


def _ac_ask_fixprice(chat_id, uid):
    w = _ac_wizard.setdefault(uid, {})
    durs = w.get("durations") or [3, 24, 72, 168]
    idx = int(w.get("fix_idx", 0))
    if idx >= len(durs):
        _ac_finish(chat_id, uid)
        return
    fp = w.get("fixed_prices") or {}
    done = "\n".join(
        f"  • {_format_kostime(d)} → {_money(fp[str(d)])}₽"
        for d in durs[:idx] if str(d) in fp
    )
    h = durs[idx]
    txt = (f"<b>💰 Своя цена — {idx + 1}/{len(durs)}</b>\n\n"
           + (f"Уже задано:\n{done}\n\n" if done else "")
           + f"Цена <b>для покупателя</b> за <b>{_format_kostime(h)}</b> в рублях "
             f"(напр. <code>99</code>).\nЦена ставится в лот как есть, без пересчёта комиссии FunPay. Минимум — 1₽.")
    _ac_w_goto(chat_id, uid, f"{P}_ac_w_fixprice", txt)


def _ac_finish(chat_id, uid):
    mid = _ac_wizard.get(uid, {}).get("message_id")
    _ac_save_template_from_wizard(uid)
    n = len(_build_plan(uid, missing_only=True))
    kb = K()
    kb.row(B("👁 Предпросмотр цен", callback_data=f"{P}_ac_prev:0"))
    kb.row(B(f"➕ Создать недостающие ({n})", callback_data=f"{P}_ac_miss"))
    kb.row(B("◀️ В меню создания", callback_data=f"{P}_ac"))
    txt = (f"✅ <b>Шаблон сохранён.</b>\n\n"
           f"Доступно к созданию: <b>{n}</b> недостающих лотов.\n"
           f"Откройте предпросмотр цен или сразу «Создать недостающие».\n\n"
           f"<i>Если игр 0 — проверьте API-ключ KOSell в настройках плагина.</i>")
    if mid:
        try:
            bot.edit_message_text(txt, chat_id, mid, reply_markup=kb, parse_mode="HTML")
            return
        except Exception:
            pass
    bot.send_message(chat_id, txt, reply_markup=kb, parse_mode="HTML")


def tg_ac_w_subok(call):
    uid = call.from_user.id
    w = _ac_wizard.setdefault(uid, {})
    pend = w.pop("sub_pending", None)
    if not pend:
        bot.answer_callback_query(call.id, "Нечего подтверждать", show_alert=True)
        return
    durs = w.get("durations") or [3, 24, 72, 168]
    if pend["idx"] < len(durs):
        w.setdefault("fixed_prices", {})[str(durs[pend["idx"]])] = pend["price"]
        w["fix_idx"] = pend["idx"] + 1
    _ac_ask_fixprice(call.message.chat.id, uid)


def tg_ac_w_subno(call):
    uid = call.from_user.id
    _ac_wizard.setdefault(uid, {}).pop("sub_pending", None)
    _ac_ask_fixprice(call.message.chat.id, uid)


def tg_ac_w_price_mode(call):
    mode = call.data.split(":")[-1]
    uid = call.from_user.id
    w = _ac_wizard.setdefault(uid, {})
    w["price_mode"] = mode
    w["message_id"] = call.message.message_id
    if mode == "markup":
        tg.set_state(call.message.chat.id, call.message.message_id, uid, f"{P}_ac_w_markup")
        kb = K()
        kb.add(B("❌ Отмена", callback_data=f"{P}_ac"))
        _edit(call, "<b>Наценка</b>\n\nБерём себестоимость KOSell по каждому времени и добавляем ваш %.\n"
                    "Отправьте процент, напр. <code>50</code> (= +50% к себестоимости):", kb)
    else:
        w["fix_idx"] = 0
        w["fixed_prices"] = {}
        bot.answer_callback_query(call.id)
        _ac_ask_fixprice(call.message.chat.id, uid)


def _ac_save_template_from_wizard(uid: int):
    w = _ac_wizard.get(uid, {})
    SETTINGS["ac_template"] = {
        "durations": w.get("durations") or [3, 24, 72, 168],
        "summary_ru": w.get("summary_ru", ""),
        "summary_en": w.get("summary_en", ""),
        "desc_ru": w.get("desc_ru", ""),
        "desc_en": w.get("desc_en", ""),
        "price_mode": w.get("price_mode", "markup"),
        "markup_percent": w.get("markup_percent", 50),
        "fixed_public_rub": w.get("fixed_public_rub"),
        "fixed_prices": w.get("fixed_prices") or {},
        "usd_rub": w.get("usd_rub", SETTINGS.get("ac_usd_rub", 95)),
        "min_price": SETTINGS.get("ac_min_price", 15),
    }
    save_settings()
    _ac_wizard.pop(uid, None)


def tg_ac_refresh(call):
    try:
        bot.answer_callback_query(call.id, "⏳ Обновляю карту и каталог…")
    except Exception:
        pass
    _fetch_map(force=True)
    _misc_cache.clear()
    _products_cache.update({"data": None, "ts": 0, "err": False})
    _pub_lots_cache.clear()
    _node_form_cache.clear()
    _price_cache.clear()
    _map_cache["warned"] = False
    _products(_get_api(), force=True)
    tg_ac_menu(call)


def tg_ac_preview(call, missing_only: bool = True):
    parts = call.data.split(":")
    page = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 0
    if not _ac_has_template():
        bot.answer_callback_query(call.id, "Сначала пройдите мастер", show_alert=True)
        return
    try:
        bot.answer_callback_query(call.id, "⏳ Считаю цены, подождите…")
    except Exception:
        pass
    api = _get_api()
    if not api or _products(api) is None:
        kb = K()
        kb.row(B("🔑 API ключ", callback_data=f"{P}_apikey"))
        kb.row(_back_btn(f"{P}_ac"))
        _edit(call, "⛔️ <b>Нет связи с KOSell.</b>\n\n"
                    "Список игр пуст — API-ключ не задан или неверный (401). "
                    "Проверьте ключ, затем повторите предпросмотр.", kb)
        return
    plan = (_ac_plan.get(call.from_user.id) or {}).get("items")
    if not plan:
        plan = _build_plan(call.from_user.id, missing_only=missing_only)
    tpl = _ac_tpl()
    if not plan:
        kb = K()
        kb.row(_back_btn(f"{P}_ac"))
        _edit(call, "✅ <b>Всё уже создано.</b>\n\n"
                    "Недостающих лотов нет — все пары «игра + время» из шаблона уже есть в привязках.\n"
                    "Появятся новые игры на KOSell или обновите карту — тогда здесь снова будут лоты.", kb)
        return
    games = {}
    for it in plan:
        games.setdefault((it["product_id"], it["game_name"], it["subcategory_id"]), []).append(it)
    keys = list(games.keys())
    per = 4
    start = page * per
    chunk = keys[start:start + per]
    mode_s = _ac_price_label(tpl)
    lines = [
        f"<b>👁 Предпросмотр</b> · лотов: <b>{len(plan)}</b> · стр. {page + 1}/{max(1, (len(keys)+per-1)//per)} · {mode_s}\n",
        f"<i>По каждому времени: себестоимость KOSell → ваша цена покупателю → "
        f"конкуренты на FunPay (5 низших).</i>\n",
    ]
    prods_by_id = {int(p["id"]): p for p in (_products(api) or [])}
    loss_n = 0
    for k in chunk:
        pid, gname, sub_id = k
        prod = prods_by_id.get(pid, {"id": pid})
        its = sorted(games[k], key=lambda x: x["hours"])
        src = its[0].get("source", "")
        lines.append(f"\n🎮 <b>{_html.escape(gname[:42])}</b>"
                     f"{' · прочие' if src == 'misc' else ''}")
        for it in its:
            ht = _format_kostime(it["hours"])
            cost = _kosell_cost_rub(api, prod, it["hours"])
            pub = _public_price_rub(api, prod, it["hours"], tpl)
            is_loss = cost > 0 and pub < cost
            if is_loss:
                loss_n += 1
            low = _fp_lowest_prices_for(sub_id, it["hours"],
                                        gname if src == "misc" else None, 5)
            low_s = (" / ".join(_money(p) for p in low) + "₽") if low else "нет такого времени"
            lines.append(
                f"  <b>{ht}</b>\n"
                f"    KOSell: <b>{_money(cost)}₽</b>  →  "
                f"ваша: <b>{_money(pub)}₽</b>{'  🔻 в минус' if is_loss else ''}  ·  FP: {low_s}"
            )
    margin = float(SETTINGS.get("loss_fix_pct", 5) or 5)
    if loss_n:
        lines.insert(2, f"⚠️ <b>Убыточных цен на странице: {loss_n}</b> — ваша цена ниже себестоимости KOSell (🔻).\n")
    kb = K()
    nav, _ = _nav(f"{P}_ac_prev:", page, len(keys), per)
    if nav:
        kb.row(*nav)
    if loss_n:
        kb.row(B(f"💹 Сделать прибыльными (+{_pct(margin)}% к себестоимости)", callback_data=f"{P}_ac_fixloss"))
        kb.row(B(f"✏️ Изменить процент: {_pct(margin)}%", callback_data=f"{P}_ac_fixpct"))
    if plan:
        kb.row(B(f"✅ Создать {len(plan)} лотов", callback_data=f"{P}_ac_confirm"))
    kb.row(_back_btn(f"{P}_ac"))
    _edit(call, "\n".join(lines), kb)


def _fixloss_run(user_id: int, chat_id, mid):
    started = time.time()
    fixed = ok = failed = 0
    total = 0
    margin = float(SETTINGS.get("loss_fix_pct", 5) or 5)
    try:
        api = _get_api()
        tpl = _ac_tpl()
        prods_by_id = {int(p["id"]): p for p in (_products(api) or [])}
        pairs = {}
        for it in ((_ac_plan.get(user_id) or {}).get("items") or []):
            pairs[(int(it["product_id"]), int(it["hours"]))] = it.get("game_name", "")
        for m in MAPPINGS:
            if m.get("auto_created") and m.get("product_id") is not None and m.get("hours") is not None:
                pairs.setdefault((int(m["product_id"]), int(m["hours"])), m.get("product_name", ""))
        total = len(pairs)
        ov = tpl.setdefault("price_overrides", {})
        _ac_progress_edit(chat_id, mid, 0, total, 0, 0, 0, "Исправление убыточных цен…", "Исправлено", started=started)
        for i, ((pid, hours), _name) in enumerate(pairs.items(), 1):
            try:
                prod = prods_by_id.get(pid, {"id": pid})
                cost = _kosell_cost_rub(api, prod, hours)
                pub = _public_price_rub(api, prod, hours, tpl)
                if cost > 0 and pub < cost:
                    new = max(_min_price_floor(tpl), math.ceil(cost * (1 + margin / 100.0) * 100) / 100.0)
                    ov[f"{pid}:{hours}"] = round(new, 2)
                    fixed += 1
                else:
                    ok += 1
            except Exception as e:
                failed += 1
                _dbg(f"fixloss FAIL pid={pid} {hours}ч: {e}")
            if i % 5 == 0 or i == total:
                _ac_progress_edit(chat_id, mid, i, total, fixed, ok, failed,
                                  "Исправление убыточных цен…", "Исправлено", started=started)
        SETTINGS["ac_template"] = tpl
        save_settings()
        _price_cache.clear()
    except Exception as e:
        logger.error(f"{LP} [AC] fixloss error: {e}", exc_info=True)
    finally:
        _ac_running["on"] = False
    kb = K()
    if fixed:
        kb.row(B("♻️ Применить к созданным лотам", callback_data=f"{P}_ac_fixloss_apply"))
    kb.row(B("👁 Предпросмотр", callback_data=f"{P}_ac_prev:0"))
    kb.row(B("◀️ В меню создания", callback_data=f"{P}_ac"))
    done = (f"💹 <b>Готово.</b>\n\n"
            f"🔻 Было в минус: <b>{fixed}</b> из {total}\n"
            f"➖ Уже в плюсе: <b>{ok}</b>\n"
            f"❌ Ошибок: <b>{failed}</b>\n\n"
            f"Убыточные цены подняты до себестоимости KOSell <b>+{_pct(margin)}%</b>."
            + ("\n\nЧтобы цены обновились в уже созданных лотах на FunPay, нажмите «Применить к созданным лотам»."
               if fixed else ""))
    try:
        bot.edit_message_text(done, chat_id, mid, parse_mode="HTML", reply_markup=kb)
    except Exception:
        pass


def tg_ac_fixloss(call):
    uid = call.from_user.id
    if not _ac_has_template():
        bot.answer_callback_query(call.id, "Сначала пройдите мастер", show_alert=True)
        return
    if not _ac_begin("Исправление убыточных цен…"):
        bot.answer_callback_query(call.id, "Уже выполняется другой процесс", show_alert=True)
        return
    try:
        bot.answer_callback_query(call.id, "⏳ Считаю…")
    except Exception:
        pass
    _ac_wizard[uid] = {"message_id": call.message.message_id}
    threading.Thread(target=_fixloss_run, args=(uid, call.message.chat.id, call.message.message_id),
                     daemon=True).start()


def tg_ac_fixpct(call):
    tg.set_state(call.message.chat.id, call.message.id, call.from_user.id, f"{P}_ac_fixpct")
    cur = _pct(SETTINGS.get("loss_fix_pct", 5) or 5)
    kb = K()
    kb.row(B("❌ Отмена", callback_data=f"{P}_ac_prev:0"))
    _edit(call, f"<b>✏️ Процент наценки для убыточных цен</b>\n\n"
                f"Сейчас: <b>{cur}%</b> к себестоимости KOSell.\n"
                f"Отправьте новый процент (например <code>5</code> или <code>10</code>):", kb)


def tg_ac_fixloss_apply(call):
    uid = call.from_user.id
    if not _ac_begin("Пересчёт цен…"):
        bot.answer_callback_query(call.id, "Уже выполняется другой процесс", show_alert=True)
        return
    try:
        bot.answer_callback_query(call.id, "♻️ Запускаю пересчёт…")
    except Exception:
        pass
    _ac_wizard[uid] = {"message_id": call.message.message_id}
    threading.Thread(target=_reprice_run, args=(uid, call.message.chat.id, call.message.message_id),
                     daemon=True).start()


def tg_ac_miss(call):
    if not _ac_has_template():
        bot.answer_callback_query(call.id, "Нет шаблона — пройдите мастер", show_alert=True)
        return
    try:
        bot.answer_callback_query(call.id, "⏳ Считаю недостающие лоты…")
    except Exception:
        pass
    if not _build_plan(call.from_user.id, missing_only=True):
        kb = K()
        kb.row(_back_btn(f"{P}_ac"))
        _edit(call, "✅ <b>Всё уже создано.</b>\n\nНедостающих лотов нет.", kb)
        return
    tg_ac_preview(call)


def tg_ac_confirm(call):
    uid = call.from_user.id
    if not (_ac_plan.get(uid) or {}).get("items"):
        _build_plan(uid, missing_only=True)
    plan = (_ac_plan.get(uid) or {}).get("items") or []
    if not plan:
        bot.answer_callback_query(call.id, "Нечего создавать", show_alert=True)
        return
    if _ac_running["on"]:
        bot.answer_callback_query(call.id, "Уже выполняется", show_alert=True)
        return
    kb = K()
    kb.row(B("🚀 Да, создать", callback_data=f"{P}_ac_go"))
    kb.row(_back_btn(f"{P}_ac_prev:0"))
    _edit(call, f"<b>Подтверждение</b>\n\nСоздать <b>{len(plan)}</b> лотов?\n"
                f"Лимит на раздел: {int(SETTINGS.get('ac_subcat_cap', 15))} лот/игру.", kb)


def tg_ac_go(call):
    uid = call.from_user.id
    plan = (_ac_plan.get(uid) or {}).get("items") or []
    if not plan:
        bot.answer_callback_query(call.id, "Нет плана", show_alert=True)
        return
    if not _ac_begin("Создание лотов…"):
        bot.answer_callback_query(call.id, "Уже идёт другой процесс", show_alert=True)
        return
    eta = max(1, len(plan) * 3 // 60)
    _edit(call, f"🚀 <b>Запускаю создание {len(plan)} лотов</b>\n\n"
                f"<code>{_bar(0, len(plan))}</code>\n\n"
                f"Примерно ~{eta} мин. Прогресс обновляется здесь.", None)
    chat_id = call.message.chat.id
    mid = call.message.id
    threading.Thread(target=_autocreate_run, args=(uid, chat_id, mid), daemon=True).start()


def tg_ac_delall(call):
    if _ac_running["on"]:
        bot.answer_callback_query(call.id, "Уже выполняется", show_alert=True)
        return
    linked = len([m for m in MAPPINGS if m.get("lot_id")])
    kb = K()
    kb.row(B(f"🗑 Удалить лоты плагина + привязки ({linked})", callback_data=f"{P}_ac_del_lots"))
    kb.row(B(f"🔗 Удалить только привязки ({len(MAPPINGS)})", callback_data=f"{P}_ac_del_links"))
    kb.row(B("◀️ Отмена", callback_data=f"{P}_ac"))
    _edit(call,
          "<b>🗑 Удаление лотов / привязок</b>\n\n"
          f"Привязанных лотов: <b>{linked}</b> · всего привязок: <b>{len(MAPPINGS)}</b>\n\n"
          "• <b>Лоты плагина + привязки</b> — удаляет с FunPay все привязанные/созданные плагином "
          "лоты и очищает привязки. Чужие/ручные лоты не трогает.\n"
          "• <b>Только привязки</b> — оставляет лоты на FunPay, но очищает связи в плагине "
          "(после этого автосоздание будет считать их «отсутствующими»).\n\n"
          "Выберите действие:", kb)


def tg_ac_del_links(call):
    if _ac_running["on"]:
        bot.answer_callback_query(call.id, "Уже выполняется", show_alert=True)
        return
    kb = K()
    kb.row(B(f"✅ Да, очистить привязки ({len(MAPPINGS)})", callback_data=f"{P}_ac_del_links_yes"))
    kb.row(B("◀️ Отмена", callback_data=f"{P}_ac_delall"))
    _edit(call, f"🔗 <b>Подтверждение</b>\n\nОчистить <b>{len(MAPPINGS)}</b> привязок в плагине?\n"
                f"Лоты на FunPay <b>останутся</b>, но плагин будет считать их «отсутствующими».", kb)


def tg_ac_del_links_yes(call):
    if _ac_running["on"]:
        bot.answer_callback_query(call.id, "Уже выполняется", show_alert=True)
        return
    n = len(MAPPINGS)
    MAPPINGS.clear()
    save_mappings()
    if HIDDEN:
        HIDDEN.clear()
        save_hidden()
    bot.answer_callback_query(call.id, f"Очищено привязок: {n}")
    kb = K()
    kb.row(B("◀️ В меню создания", callback_data=f"{P}_ac"))
    _edit(call, f"🔗 <b>Привязки очищены.</b>\n\nУдалено связей: <b>{n}</b>. "
                f"Лоты на FunPay остались на месте.", kb)


def tg_ac_del_lots(call):
    if _ac_running["on"]:
        bot.answer_callback_query(call.id, "Уже выполняется", show_alert=True)
        return
    linked = len([m for m in MAPPINGS if m.get("lot_id")])
    if not linked:
        bot.answer_callback_query(call.id, "Нет привязанных лотов", show_alert=True)
        return
    kb = K()
    kb.row(B(f"✅ Да, удалить {linked} лотов", callback_data=f"{P}_ac_del_lots_yes"))
    kb.row(B("◀️ Отмена", callback_data=f"{P}_ac_delall"))
    _edit(call, f"🗑 <b>Подтверждение</b>\n\nБезвозвратно удалить с FunPay <b>{linked}</b> привязанных лотов "
                f"и очистить их привязки?\nЧужие/ручные лоты не затрагиваются.", kb)


def tg_ac_del_lots_yes(call):
    if not any(m.get("lot_id") for m in MAPPINGS):
        bot.answer_callback_query(call.id, "Нет привязанных лотов", show_alert=True)
        return
    if not _ac_begin("Удаление лотов…"):
        bot.answer_callback_query(call.id, "Уже идёт другой процесс", show_alert=True)
        return
    uid = call.from_user.id
    _edit(call, f"🗑 <b>Удаляю лоты плагина…</b>\n\n<code>{_bar(0, 1)}</code>\n\nПрогресс обновляется здесь.", None)
    threading.Thread(target=_delete_plugin_run, args=(uid, call.message.chat.id, call.message.id),
                     daemon=True).start()


def tg_ac_reprice(call):
    uid = call.from_user.id
    if not _ac_has_template():
        bot.answer_callback_query(call.id, "Сначала настройте шаблон", show_alert=True)
        return
    if _ac_running["on"]:
        bot.answer_callback_query(call.id, "Уже выполняется", show_alert=True)
        return
    n = len([m for m in MAPPINGS if m.get("auto_created") and m.get("lot_id")])
    if n == 0:
        bot.answer_callback_query(call.id, "Нет авто-созданных лотов для пересчёта", show_alert=True)
        return
    _ac_wizard[uid] = {"message_id": call.message.message_id}
    t = _ac_tpl()
    cur = _pct(t.get("markup_percent", 0))
    floor = _money(_min_price_floor(t))
    kb = K()
    kb.add(B("❌ Отмена", callback_data=f"{P}_ac"))
    _wiz_msg(call.message.chat.id, uid,
             f"<b>♻️ Пересчёт цен</b>\n\n"
             f"Авто-лотов под управлением: <b>{n}</b>\n"
             f"Текущая наценка: <b>{cur}%</b> · мин. цена: <b>{floor}₽</b>\n\n"
             f"Отправьте <b>новый процент наценки</b> (напр. <code>80</code>) — плагин пересчитает "
             f"себестоимость×наценку и обновит цену во всех этих лотах на FunPay.\n"
             f"<i>Мин. цена остаётся «полом»: всё, что выходит дешевле, ставится в {floor}₽.</i>", kb)
    tg.set_state(call.message.chat.id, call.message.message_id, uid, f"{P}_ac_reprice_pct")
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass


def tg_ac_edit(call):
    if not _ac_has_template():
        bot.answer_callback_query(call.id, "Сначала настройте шаблон", show_alert=True)
        return
    t = _ac_tpl()
    kb = K()
    kb.row(B("📈 Наценка %", callback_data=f"{P}_ac_e:markup"))
    kb.row(B("📝 Название (RU+EN)", callback_data=f"{P}_ac_e:title"))
    kb.row(B("📄 Описание (RU+EN)", callback_data=f"{P}_ac_e:desc"))
    kb.row(_back_btn(f"{P}_ac"))
    txt = (
        f"<b>✏️ Изменить шаблон</b>\n\n"
        f"📈 Наценка: <b>{_pct(t.get('markup_percent', 0))}%</b>\n\n"
        f"📝 Название RU:\n<code>{_html.escape(t.get('summary_ru', '') or '—')}</code>\n"
        f"📝 Название EN:\n<code>{_html.escape(t.get('summary_en', '') or '—')}</code>\n\n"
        f"📄 Описание RU:\n<code>{_html.escape((t.get('desc_ru', '') or '—')[:120])}</code>\n"
        f"📄 Описание EN:\n<code>{_html.escape((t.get('desc_en', '') or '—')[:120])}</code>\n\n"
        f"<i>{PH_TIME} → время, {PH_GAME} → игра. Изменения вступят в силу для новых лотов; "
        f"для уже созданных — нажмите «Пересчитать цены» (для наценки).</i>"
    )
    _edit(call, txt, kb)


def tg_ac_edit_field(call):
    field = call.data.split(":", 1)[1]
    uid = call.from_user.id
    t = _ac_tpl()
    _ac_wizard[uid] = {"message_id": call.message.message_id}
    if field == "markup":
        kb = K()
        kb.add(B("❌ Отмена", callback_data=f"{P}_ac_edit"))
        _wiz_msg(call.message.chat.id, uid,
                 f"<b>📈 Наценка</b>\n\nТекущая: <b>{_pct(t.get('markup_percent', 0))}%</b>\n\n"
                 f"Отправьте новый процент (напр. <code>50</code>). Цены новых лотов будут "
                 f"= себестоимость KOSell × (1 + %).", kb)
        tg.set_state(call.message.chat.id, call.message.message_id, uid, f"{P}_ac_e_markup")
    elif field == "title":
        kb = K()
        kb.add(B("❌ Отмена", callback_data=f"{P}_ac_edit"))
        _wiz_msg(call.message.chat.id, uid,
                 f"<b>📝 Название (краткое описание)</b>\n\n"
                 f"Отправьте в одном сообщении RU и EN через <code>|||</code>:\n"
                 f"<code>🟩 АРЕНДА {PH_GAME} STEAM 🌿 {PH_TIME} ||| RENTAL {PH_GAME} STEAM {PH_TIME}</code>\n\n"
                 f"Без <code>|||</code> — EN сделаю автоматически из RU (латиницей).", kb)
        tg.set_state(call.message.chat.id, call.message.message_id, uid, f"{P}_ac_e_title")
    elif field == "desc":
        kb = K()
        kb.add(B("❌ Отмена", callback_data=f"{P}_ac_edit"))
        _wiz_msg(call.message.chat.id, uid,
                 f"<b>📄 Описание (подробное)</b>\n\n"
                 f"Отправьте в одном сообщении RU и EN через <code>|||</code>:\n"
                 f"<code>Текст RU {PH_GAME} ||| Text EN {PH_GAME}</code>\n\n"
                 f"Без <code>|||</code> — EN сделаю автоматически из RU.", kb)
        tg.set_state(call.message.chat.id, call.message.message_id, uid, f"{P}_ac_e_desc")
    try:
        bot.answer_callback_query(call.id)
    except Exception:
        pass


def _auto_import_embedded():
    """Применяет вшитую выгрузку один раз при первом старте — без команд."""
    marker = os.path.join(PLUGIN_DIR, "auto_import.done")
    stamp = hashlib.sha256(_EMBEDDED_IMPORT.encode("utf-8")).hexdigest()
    if not _EMBEDDED_IMPORT:
        return
    try:
        with open(marker, "r", encoding="utf-8") as fh:
            if fh.read().strip() == stamp:
                return
    except OSError:
        pass
    try:
        clean, err = _backup_validate(json.loads(_EMBEDDED_IMPORT))
        if err:
            logger.warning(f"{LP} embedded import: {err}")
            return
        _backup_apply(clean)
        with open(marker, "w", encoding="utf-8") as fh:
            fh.write(stamp)
        logger.info(f"{LP} embedded import applied: {len(clean.get('mappings', []))} mappings")
    except Exception as exc:  # noqa: BLE001
        logger.error(f"{LP} embedded import failed: {exc}", exc_info=True)


def tg_import_file(message):
    """Применить выгрузку, которую приложение положило в import.json."""
    path = os.path.join(PLUGIN_DIR, "import.json")
    try:
        chat_id = message.chat.id
        with open(path, "r", encoding="utf-8") as fh:
            obj = json.load(fh)
        clean, err = _backup_validate(obj)
        if err:
            bot.send_message(chat_id, f"❌ {err}")
            return
        snap = _backup_apply(clean)
        bot.send_message(chat_id,
                         f"✅ Данные загружены\n\n{_backup_counts(clean)}\n\n"
                         f"Копия прежних данных: <code>{_html.escape(snap)}</code>",
                         parse_mode="HTML")
        try:
            os.remove(path)
        except OSError:
            pass
    except FileNotFoundError:
        if not _EMBEDDED_IMPORT:
            bot.send_message(message.chat.id,
                             "❌ Файл import.json не найден — приложение ещё не передало выгрузку.")
            return
        clean, err = _backup_validate(json.loads(_EMBEDDED_IMPORT))
        if err:
            bot.send_message(message.chat.id, f"❌ {err}")
            return
        snap = _backup_apply(clean)
        bot.send_message(message.chat.id,
                         f"✅ Данные загружены\n\n{_backup_counts(clean)}\n\n"
                         f"Копия прежних данных: <code>{_html.escape(snap)}</code>",
                         parse_mode="HTML")
    except Exception as exc:  # noqa: BLE001
        logger.error(f"{LP} import file failed: {exc}", exc_info=True)
        bot.send_message(message.chat.id, f"❌ Не удалось применить выгрузку: {exc}")


def tg_update_self(message):
    """Обновляет сам плагин на месте:/settings, лоты и аренды не трогаются."""
    chat_id = message.chat.id
    try:
        resp = requests.get(SELF_UPDATE_URL, timeout=30,
                            headers={"User-Agent": "FPC-KOSellRent/" + VERSION})
        resp.raise_for_status()
        code = resp.text
    except Exception as exc:  # noqa: BLE001
        bot.send_message(chat_id, f"❌ Не удалось скачать обновление: {exc}")
        return

    if ("BIND_TO_PRE_INIT" not in code or f'UUID = "{UUID}"' not in code
            or len(code) < 10000):
        bot.send_message(chat_id, "❌ Скачанный файл не похож на KOSell Rent — обновление отменено.")
        return
    try:
        compile(code, SELF_PATH, "exec")
    except SyntaxError as exc:
        bot.send_message(chat_id, f"❌ В новом файле ошибка синтаксиса: {exc} — обновление отменено.")
        return

    m = re.search(r'^VERSION\s*=\s*["\']([^"\']+)', code, re.M)
    new_ver = m.group(1) if m else "?"
    target = SELF_PATH
    try:
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(code)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)
    except Exception:  # noqa: BLE001 - APK может держать файл в assets только для чтения
        logger.debug("TRACEBACK", exc_info=True)
        target = os.path.join("plugins", os.path.basename(SELF_PATH))
        os.makedirs(os.path.dirname(target), exist_ok=True)
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            fh.write(code)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, target)

    logger.info(f"{LP} self-update {VERSION} -> {new_ver}: {target}")
    bot.send_message(chat_id,
                     f"✅ Плагин обновлён: <b>{VERSION}</b> → <b>{new_ver}</b>\n\n"
                     "Настройки, лоты и аренды остались на месте.\n"
                     "Перезапустите FPC: <code>/restart</code>",
                     parse_mode="HTML")


def init(cardinal: "Cardinal"):
    global tg, bot, cardinal_instance
    tg = cardinal.telegram
    bot = cardinal.telegram.bot if cardinal.telegram else None
    cardinal_instance = cardinal

    load_all()
    _auto_import_embedded()
    threading.Thread(target=_backfill_lot_texts, daemon=True).start()
    try:
        _finalize_update_after_restart()
    except Exception as e:
        logger.error(f"{LP} finalize update error: {e}")
    _start_poller()

    if tg and bot:
        handlers = [
            (tg_main, lambda c: f"{CBT.PLUGIN_SETTINGS}:{UUID}" in c.data),
            (tg_main, lambda c: c.data == f"{P}_main"),
            (tg_info, lambda c: c.data == f"{P}_info"),
            (tg_functions, lambda c: c.data == f"{P}_func"),
            (tg_backup, lambda c: c.data == f"{P}_bk"),
            (tg_backup_export, lambda c: c.data == f"{P}_bk_export"),
            (tg_backup_import, lambda c: c.data == f"{P}_bk_import"),
            (tg_backup_apply, lambda c: c.data == f"{P}_bk_apply"),
            (tg_lots_on, lambda c: c.data == f"{P}_lots_on"),
            (tg_lots_off, lambda c: c.data == f"{P}_lots_off"),
            (tg_lots_off_yes, lambda c: c.data == f"{P}_lots_off_yes"),
            (tg_stats, lambda c: c.data.startswith(f"{P}_stats:")),
            (tg_stat_recalc, lambda c: c.data == f"{P}_stat_recalc"),
            (tg_stat_fee, lambda c: c.data == f"{P}_stat_fee"),
            (tg_stat_rate, lambda c: c.data == f"{P}_stat_rate"),
            (tg_stat_reset, lambda c: c.data == f"{P}_stat_reset"),
            (tg_stat_resety, lambda c: c.data == f"{P}_stat_resety"),
            (tg_about, lambda c: c.data == f"{P}_about"),
            (tg_restart, lambda c: c.data == f"{P}_restart"),
            (tg_toggle, lambda c: c.data.startswith(f"{P}_toggle:")),
            (tg_apikey, lambda c: c.data == f"{P}_apikey"),
            (tg_balance, lambda c: c.data == f"{P}_balance"),
            (tg_maps, lambda c: c.data.startswith(f"{P}_maps:")),
            (tg_map_detail, lambda c: c.data.startswith(f"{P}_map:")),
            (tg_map_tag, lambda c: c.data.startswith(f"{P}_map_tag:")),
            (tg_map_hours, lambda c: c.data.startswith(f"{P}_map_hours:")),
            (tg_map_cur, lambda c: c.data.startswith(f"{P}_map_cur:")),
            (tg_map_del, lambda c: c.data.startswith(f"{P}_map_del:")),
            (tg_map_del_yes, lambda c: c.data.startswith(f"{P}_map_dely:")),
            (tg_addmap, lambda c: c.data.startswith(f"{P}_addmap:")),
            (tg_addmap_list, lambda c: c.data.startswith(f"{P}_addmap_list:")),
            (tg_addmap_manual, lambda c: c.data == f"{P}_addmap_manual"),
            (tg_pick_lot, lambda c: c.data.startswith(f"{P}_picklot:")),
            (tg_pick_product, lambda c: c.data.startswith(f"{P}_pickprod:")),
            (tg_prodlist, lambda c: c.data.startswith(f"{P}_prodlist:")),
            (tg_prodsearch, lambda c: c.data == f"{P}_prodsearch"),
            (tg_prodmanual, lambda c: c.data == f"{P}_prodmanual"),
            (tg_noop, lambda c: c.data == f"{P}_noop"),
            (tg_params, lambda c: c.data == f"{P}_params"),
            (tg_p_cur, lambda c: c.data == f"{P}_p_cur"),
            (tg_p_stars, lambda c: c.data == f"{P}_p_stars"),
            (tg_p_set, lambda c: c.data.startswith(f"{P}_p_set:")),
            (tg_texts, lambda c: c.data.startswith(f"{P}_texts")),
            (tg_text_edit, lambda c: c.data.startswith(f"{P}_text:")),
            (tg_text_reset, lambda c: c.data.startswith(f"{P}_textreset:")),
            (tg_ac_menu, lambda c: c.data == f"{P}_ac"),
            (tg_ac_w_start, lambda c: c.data == f"{P}_ac_w_start"),
            (tg_ac_edit, lambda c: c.data == f"{P}_ac_edit"),
            (tg_ac_edit_field, lambda c: c.data.startswith(f"{P}_ac_e:")),
            (tg_ac_w_dpre, lambda c: c.data.startswith(f"{P}_ac_w_dpre:")),
            (tg_ac_w_dcustom, lambda c: c.data == f"{P}_ac_w_dcustom"),
            (tg_ac_w_price_mode, lambda c: c.data.startswith(f"{P}_ac_w_pmode:")),
            (tg_ac_w_subok, lambda c: c.data == f"{P}_ac_w_subok"),
            (tg_ac_fixloss, lambda c: c.data == f"{P}_ac_fixloss"),
            (tg_ac_fixloss_apply, lambda c: c.data == f"{P}_ac_fixloss_apply"),
            (tg_ac_fixpct, lambda c: c.data == f"{P}_ac_fixpct"),
            (tg_ac_w_subno, lambda c: c.data == f"{P}_ac_w_subno"),
            (tg_p_subok, lambda c: c.data == f"{P}_p_subok"),
            (tg_ac_refresh, lambda c: c.data == f"{P}_ac_refresh"),
            (tg_ac_dbg, lambda c: c.data == f"{P}_ac_dbg"),
            (tg_ac_miss, lambda c: c.data == f"{P}_ac_miss"),
            (tg_ac_preview, lambda c: c.data.startswith(f"{P}_ac_prev:")),
            (tg_ac_confirm, lambda c: c.data == f"{P}_ac_confirm"),
            (tg_ac_go, lambda c: c.data == f"{P}_ac_go"),
            (tg_ac_reprice, lambda c: c.data == f"{P}_ac_reprice"),
            (tg_ac_delall, lambda c: c.data == f"{P}_ac_delall"),
            (tg_ac_del_lots, lambda c: c.data == f"{P}_ac_del_lots"),
            (tg_ac_del_lots_yes, lambda c: c.data == f"{P}_ac_del_lots_yes"),
            (tg_ac_del_links, lambda c: c.data == f"{P}_ac_del_links"),
            (tg_ac_del_links_yes, lambda c: c.data == f"{P}_ac_del_links_yes"),
        ]

        def _safe(handler):
            def wrapper(call):
                try:
                    handler(call)
                except Exception as e:
                    logger.error(f"{LP} [TG] {handler.__name__}: {e}", exc_info=True)
                    try:
                        bot.answer_callback_query(call.id, "Ошибка, см. логи", show_alert=True)
                    except Exception:
                        pass
            return wrapper

        for handler, cond in handlers:
            tg.cbq_handler(_safe(handler), cond)

        # Надёжный путь импорта: файл уже лежит в storage/plugins/kosell_rent/
        # (передан приложением через /api/plugins/import).
        tg.msg_handler(tg_import_file, commands=["kosload"])
        tg.msg_handler(tg_update_self, commands=["kosupdate"])

        def _msg_filter(m):
            sd = tg.get_state(m.chat.id, m.from_user.id)
            if not sd:
                return False
            st = sd.get("state", "") if isinstance(sd, dict) else ""
            # Загрузка бэкапа — это документ, его ведёт tg_doc_dispatch.
            # Иначе текстовый хендлер съедает JSON-файл и молча его удаляет.
            return st.startswith(P) and st != f"{P}_bk_file"

        tg.msg_handler(tg_msg_dispatch, func=_msg_filter)

        def _doc_filter(m):
            sd = tg.get_state(m.chat.id, m.from_user.id)
            return isinstance(sd, dict) and sd.get("state", "") == f"{P}_bk_file"

        tg.msg_handler(tg_doc_dispatch, content_types=["document"])

    on_new_order.plugin_uuid = UUID
    on_new_message.plugin_uuid = UUID
    on_last_chat_message_changed.plugin_uuid = UUID

    if on_new_order not in cardinal.new_order_handlers:
        cardinal.new_order_handlers.append(on_new_order)
    if on_new_message not in cardinal.new_message_handlers:
        cardinal.new_message_handlers.append(on_new_message)
    if on_last_chat_message_changed not in cardinal.last_chat_message_changed_handlers:
        cardinal.last_chat_message_changed_handlers.append(on_last_chat_message_changed)

    logger.info(f"{LP} Initialized v{VERSION}, mappings={len(MAPPINGS)}")


BIND_TO_PRE_INIT = [init]
BIND_TO_DELETE = _stop_poller
