from __future__ import annotations
from typing import TYPE_CHECKING

import requests

from locales.localizer import Localizer

if TYPE_CHECKING:
    from cardinal import Cardinal

import FunPayAPI.types

from datetime import datetime
import Utils.exceptions
import itertools
import tempfile
import zlib
import threading
import signal
import json
import hashlib
import hmac
import sys
import os
import re
import time
import logging

PHOTO_RE = re.compile(r'\$photo=[\d]+')
ENTITY_RE = re.compile(r"\$photo=\d+|\$new|(\$sleep=(\d+\.\d+|\d+))")
logger = logging.getLogger("FPC.cardinal_tools")
localizer = Localizer()
_ = localizer.translate

_products_file_locks: dict[str, threading.Lock] = {}
_products_file_locks_guard = threading.Lock()


def get_products_file_lock(path: str) -> threading.Lock:
    """
    Возвращает Lock, общий для всех обращений к указанному товарному файлу (создаёт при первом
    обращении). Используется всеми функциями, читающими/пишущими storage/products/*, чтобы
    синхронизировать доступ из разных потоков.

    :param path: путь до товарного файла.

    :return: Lock, специфичный для данного файла.
    """
    normalized = os.path.normcase(os.path.abspath(path))
    with _products_file_locks_guard:
        if normalized not in _products_file_locks:
            _products_file_locks[normalized] = threading.Lock()
        return _products_file_locks[normalized]


PRODUCTS_DIR = "storage/products"
"""Папка с товарными файлами."""
UNSAFE_FILE_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
"""Символы, недопустимые в имени загружаемого файла (разделители пути, спецсимволы Windows, управляющие)."""


def is_safe_file_name(file_name: str | None) -> bool:
    """
    Проверяет, что имя файла (например, из Telegram) - просто имя, без пути и спецсимволов,
    и его можно безопасно подставить в путь storage/products/<имя> или plugins/<имя>.
    """
    return bool(file_name) and not file_name.startswith(".") and not file_name.endswith((" ", ".")) \
        and not UNSAFE_FILE_NAME_RE.search(file_name) and os.path.basename(file_name) == file_name


def products_files() -> list[str]:
    """
    Товарные файлы (.txt) из storage/products в постоянном (алфавитном) порядке.
    Индексы в этом списке используются в кнопках Telegram ПУ - везде брать список только отсюда.
    """
    if not os.path.isdir(PRODUCTS_DIR):
        return []
    return sorted(i for i in os.listdir(PRODUCTS_DIR)
                  if i.endswith(".txt") and os.path.isfile(os.path.join(PRODUCTS_DIR, i)))


def products_file_tag(file_name: str) -> str:
    """
    Короткая метка имени товарного файла для callback_data: по ней кнопка проверяет, что индекс
    все еще указывает на тот же файл (список файлов мог измениться после отправки кнопки).
    """
    return format(zlib.crc32(file_name.encode("utf-8")), "08x")[:6]


def find_products_file(index: int, tag: str | None) -> tuple[int, str] | None:
    """
    Находит товарный файл по индексу и метке из кнопки.

    :param index: индекс файла в :func:`products_files` на момент создания кнопки.
    :param tag: метка из :func:`products_file_tag`. Кнопки без метки (созданные до обновления) не принимаются:
        по одному индексу нельзя убедиться, что это тот же файл.

    :return: (актуальный индекс, имя файла) или None, если файл не найден.
    """
    if not tag:
        return None
    files = products_files()
    if 0 <= index < len(files) and products_file_tag(files[index]) == tag:
        return index, files[index]
    matches = [(i, name) for i, name in enumerate(files) if products_file_tag(name) == tag]
    return matches[0] if len(matches) == 1 else None


def _write_products_file(path: str, text: str) -> None:
    """
    Атомарно перезаписывает товарный файл: пишет во временный файл рядом и подменяет им исходный,
    чтобы при падении / перезапуске во время записи файл не остался обрезанным или пустым.
    Вызывать под :func:`get_products_file_lock`.
    """
    fd, tmp_path = tempfile.mkstemp(prefix=".", suffix=".tmp", dir=os.path.dirname(os.path.abspath(path)))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_path, path)
    except BaseException:
        try:
            os.remove(tmp_path)
        except OSError:
            pass
        raise


def count_products(path: str) -> int:
    """
    Считает кол-во товара в указанном файле.

    :param path: путь до файла с товарами.

    :return: кол-во товара в указанном файле.
    """
    with get_products_file_lock(path):
        if not os.path.exists(path):
            return 0
        with open(path, "r", encoding="utf-8") as f:
            products = f.read()
    products = products.split("\n")
    products = list(itertools.filterfalse(lambda el: not el, products))
    return len(products)


def cache_blacklist(blacklist: list[str]) -> None:
    """
    Кэширует черный список.

    :param blacklist: черный список.
    """
    if not os.path.exists("storage/cache"):
        os.makedirs("storage/cache")

    with open("storage/cache/blacklist.json", "w", encoding="utf-8") as f:
        f.write(json.dumps(blacklist, indent=4))


def load_blacklist() -> list[str]:
    """
    Загружает черный список.

    :return: черный список.
    """
    if not os.path.exists("storage/cache/blacklist.json"):
        return []

    with open("storage/cache/blacklist.json", "r", encoding="utf-8") as f:
        blacklist = f.read()

        try:
            blacklist = json.loads(blacklist)
        except json.decoder.JSONDecodeError:
            return []
        return blacklist


RAISE_TIME_FILE = "storage/cache/raise_time.json"


def save_raise_time(raise_time: dict) -> None:
    """
    Сохраняет таймеры поднятия категорий.

    Без этого после каждого рестарта бота словарь ``raise_time`` пустел и
    первый же проход шёл по всем категориям подряд: FunPay отвечал
    «Подождите 4 часа» по каждой (она поднималась минуты назад), а в
    журнал падала стена одинаковых предупреждений и ~30 лишних запросов.

    :param raise_time: {id категории: время следующего поднятия}.
    """
    try:
        if not os.path.exists("storage/cache"):
            os.makedirs("storage/cache")
        with open(RAISE_TIME_FILE, "w", encoding="utf-8") as f:
            f.write(json.dumps({str(k): int(v) for k, v in raise_time.items()}))
    except Exception:
        logger.debug("TRACEBACK", exc_info=True)


def load_raise_time() -> dict:
    """
    Загружает сохранённые таймеры поднятия категорий.

    :return: {id категории: время следующего поднятия}; просроченные записи
             отбрасываются, при любой ошибке — пустой словарь.
    """
    try:
        if not os.path.exists(RAISE_TIME_FILE):
            return {}
        with open(RAISE_TIME_FILE, "r", encoding="utf-8") as f:
            data = json.loads(f.read())
        now = int(time.time())
        return {int(k): float(v) for k, v in data.items() if float(v) > now}
    except Exception:
        logger.debug("TRACEBACK", exc_info=True)
        return {}


def check_proxy(proxy: dict) -> bool:
    """
    Проверяет работоспособность прокси.

    :param proxy: словарь с данными прокси.

    :return: True, если прокси работает, иначе - False.
    """
    logger.info(_("crd_checking_proxy"))
    try:
        response = requests.get("https://api.ipify.org/", proxies=proxy, timeout=10)
    except:
        logger.error(_("crd_proxy_err"))
        logger.debug("TRACEBACK", exc_info=True)
        return False
    logger.info(_("crd_proxy_success", response.content.decode()))
    return True


def validate_proxy(proxy: str):
    """
    Проверяет прокси на соответствие формату IPv4 и выбрасывает исключение или возвращает логин, пароль, IP и порт.

    :param proxy: прокси
    :return: логин, пароль, IP и порт
    """
    if "://" in proxy:
        scheme, rest = proxy.split("://", 1)
    else:
        scheme = "http"
        rest = proxy

    if "@" in rest:
        login_password, ip_port = rest.split("@")
        login, password = login_password.split(":")
    else:
        login, password = "", ""
        ip_port = rest

    ip, port = ip_port.split(":")

    if scheme == "socks5":
        scheme = "socks5h"

    ip_parts = ip.split(".")
    if len(ip_parts) != 4 or not all(part.isdigit() and 0 <= int(part) < 256 for part in ip_parts):
        raise ValueError("Неправильный IP")

    if not port.isdigit() or not 0 < int(port) <= 65535:
        raise ValueError("Неправильный порт")

    if scheme not in ("http", "https", "socks5", "socks5h"):
        raise ValueError("Схема прокси должна быть http, https, socks5 или socks5h")

    return scheme, login, password, ip, port

def build_proxy(scheme: str | None, login: str, password: str, ip: str, port: str) -> str:
    if not scheme:
        scheme = "http"
    if login and password:
        return f"{scheme}://{login}:{password}@{ip}:{port}"
    else:
        return f"{scheme}://{ip}:{port}"


def cache_proxy_dict(proxy_dict: dict[int, str]) -> None:
    """
    Кэширует список прокси.

    :param proxy_dict: список прокси.
    """
    if not os.path.exists("storage/cache"):
        os.makedirs("storage/cache")

    with open("storage/cache/proxy_dict.json", "w", encoding="utf-8") as f:
        f.write(json.dumps(proxy_dict, indent=4))


def load_proxy_dict() -> dict[int, str]:
    """
    Загружает список прокси.

    :return: список прокси.
    """
    if not os.path.exists("storage/cache/proxy_dict.json"):
        return {}

    with open("storage/cache/proxy_dict.json", "r", encoding="utf-8") as f:
        proxy = f.read()

        try:
            proxy = json.loads(proxy)
            proxy_dict = {}
            for id_, proxy_str in proxy.items():
                try:
                    proxy_dict[int(id_)] = build_proxy(*validate_proxy(proxy_str))
                except:
                    logger.debug(f"Не удалось добавить {proxy_str}")
                    logger.debug("TRACEBACK", exc_info=True)
        except json.decoder.JSONDecodeError:
            return {}
        return proxy_dict


def cache_disabled_plugins(disabled_plugins: list[str]) -> None:
    """
    Кэширует UUID отключенных плагинов.

    :param disabled_plugins: список UUID отключенных плагинов.
    """
    if not os.path.exists("storage/cache"):
        os.makedirs("storage/cache")

    with open("storage/cache/disabled_plugins.json", "w", encoding="utf-8") as f:
        f.write(json.dumps(disabled_plugins))


def load_disabled_plugins() -> list[str]:
    """
    Загружает список UUID отключенных плагинов из кэша.

    :return: список UUID отключенных плагинов.
    """
    if not os.path.exists("storage/cache/disabled_plugins.json"):
        return []

    with open("storage/cache/disabled_plugins.json", "r", encoding="utf-8") as f:
        try:
            return json.loads(f.read())
        except json.decoder.JSONDecodeError:
            return []

def cache_pinned_plugins(pinned_plugins: list[str]) -> None:
    """
    Кэширует UUID закрепленных плагинов.

    :param pinned_plugins: список UUID закрепленных плагинов.
    """
    if not os.path.exists("storage/cache"):
        os.makedirs("storage/cache")

    with open("storage/cache/pinned_plugins.json", "w", encoding="utf-8") as f:
        f.write(json.dumps(pinned_plugins))

def load_pinned_plugins() -> list[str]:
    """
    Загружает список UUID закрепленных плагинов из кэша.

    :return: список UUID закрепленных плагинов.
    """
    if not os.path.exists("storage/cache/pinned_plugins.json"):
        return []

    with open("storage/cache/pinned_plugins.json", "r", encoding="utf-8") as f:
        try:
            return json.loads(f.read())
        except json.decoder.JSONDecodeError:
            return []


def cache_old_users(old_users: dict[int, float]):
    """
    Сохраняет в кэш список пользователей, которые уже писали на аккаунт.
    """
    if not os.path.exists("storage/cache"):
        os.makedirs("storage/cache")
    with open(f"storage/cache/old_users.json", "w", encoding="utf-8") as f:
        f.write(json.dumps(old_users, ensure_ascii=False))


def greetings_cooldown_days(raw) -> float:
    """
    Кулдаун приветствий в днях.

    Старая панель подписывала поле как «Кулдаун, сек», но бот всегда умножал
    значение на сутки — кто выставил 86400, тот отключил себе приветствия
    примерно на 237 лет. Всё, что больше 3650 (≈10 лет в днях), считаем
    секундами и пересчитываем: 86400 → 1 день.

    :param raw: значение из конфига (строка или число).
    :return: кулдаун в днях, 0 — кулдауна нет.
    """
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return 0.0
    if value <= 0:
        return 0.0
    if value > 3650:
        value = value / (24 * 60 * 60)
    return max(0.0, min(value, 3650.0))


def load_old_users(greetings_cooldown: float) -> dict[int, float]:
    """
    Загружает из кэша список пользователей, которые уже писали на аккаунт.

    :param greetings_cooldown: кулдаун в днях (:func:`greetings_cooldown_days`).
    :return: список ID чатов.
    """
    if not os.path.exists(f"storage/cache/old_users.json"):
        return dict()
    with open(f"storage/cache/old_users.json", "r", encoding="utf-8") as f:
        users = f.read()
    try:
        users = json.loads(users)
    except json.decoder.JSONDecodeError:
        return dict()
    # todo убрать позже, конвертация для старых версий кардинала
    if type(users) == list:
        # Метки времени нет — ставим 0 (кулдаун истёк), чат считается известным.
        users = {user: 0.0 for user in users}
    else:
        users = {int(user): time_ for user, time_ in users.items() if
                 time.time() - time_ < greetings_cooldown * 24 * 60 * 60}
    cache_old_users(users)
    return users


def create_greeting_text(cardinal: Cardinal):
    """
    Генерирует приветствие для вывода в консоль после загрузки данных о пользователе.
    """
    account = cardinal.account
    balance = cardinal.balance
    current_time = datetime.now()
    if current_time.hour < 4:
        greetings = "Какая прекрасная ночь"  # locale
    elif current_time.hour < 12:
        greetings = "Доброе утро"
    elif current_time.hour < 17:
        greetings = "Добрый день"
    else:
        greetings = "Добрый вечер"

    lines = [
        f"* {greetings}, $CYAN{account.username}.",
        f"* Ваш ID: $YELLOW{account.id}.",
        f"* Ваш текущий баланс: $CYAN{balance.total_rub} RUB $RESET| $MAGENTA{balance.total_usd} USD $RESET| $YELLOW{balance.total_eur} EUR",
        f"* Удачной торговли!"
    ]

    length = 60
    greetings_text = f"\n{'-' * length}\n"
    for line in lines:
        greetings_text += line + " " * (length - len(
            line.replace("$CYAN", "").replace("$YELLOW", "").replace("$MAGENTA", "").replace("$RESET",
                                                                                             "")) - 1) + "$RESET*\n"
    greetings_text += f"{'-' * length}\n"
    return greetings_text


def time_to_str(time_: int):
    """
    Конвертирует число в строку формата "Хд Хч Хмин Хсек"

    :param time_: число для конвертации.

    :return: строку-время.
    """
    days = time_ // 86400
    hours = (time_ - days * 86400) // 3600
    minutes = (time_ - days * 86400 - hours * 3600) // 60
    seconds = time_ - days * 86400 - hours * 3600 - minutes * 60

    if not any([days, hours, minutes, seconds]):  # locale
        return "0 сек"
    time_str = ""
    if days:
        time_str += f"{days}д"
    if hours:
        time_str += f" {hours}ч"
    if minutes:
        time_str += f" {minutes}мин"
    if seconds:
        time_str += f" {seconds}сек"
    return time_str.strip()


def get_month_name(month_number: int) -> str:
    """
    Возвращает название месяца в родительном падеже.

    :param month_number: номер месяца.

    :return: название месяца в родительном падеже.
    """
    months = [
        "Января", "Февраля", "Марта",
        "Апреля", "Мая", "Июня",
        "Июля", "Августа", "Сентября",
        "Октября", "Ноября", "Декабря"
    ]  # todo локализация
    if month_number > len(months):
        return months[0]
    return months[month_number - 1]


def get_products(path: str, amount: int = 1) -> list[list[str] | int] | None:
    """
    Берет из товарного файла товар/-ы, удаляет их из товарного файла.

    :param path: путь до файла с товарами.
    :param amount: кол-во товара.

    :return: [[Товар/-ы], оставшееся кол-во товара]
    """
    with get_products_file_lock(path):
        with open(path, "r", encoding="utf-8") as f:
            products = f.read()

        products = products.split("\n")

        # Убираем пустые элементы
        products = list(itertools.filterfalse(lambda el: not el, products))

        if not products:
            raise Utils.exceptions.NoProductsError(path)

        elif len(products) < amount:
            raise Utils.exceptions.NotEnoughProductsError(path, len(products), amount)

        got_products = products[:amount]
        save_products = products[amount:]
        amount = len(save_products)

        _write_products_file(path, "\n".join(save_products))

        return [got_products, amount]


def add_products(path: str, products: list[str], at_zero_position=False):
    """
    Добавляет товары в файл с товарами.

    :param path: путь до файла с товарами.
    :param products: товары.
    :param at_zero_position: добавить товары в начало товарного файла.
    """
    with get_products_file_lock(path):
        if not at_zero_position:
            with open(path, "a", encoding="utf-8") as f:
                f.write("\n" + "\n".join(products))
        else:
            with open(path, "r", encoding="utf-8") as f:
                text = f.read()
            _write_products_file(path, "\n".join(products) + "\n" + text)


def safe_text(text: str):
    return "⁣".join(text)


def format_msg_text(text: str, obj: FunPayAPI.types.Message | FunPayAPI.types.ChatShortcut) -> str:
    """
    Форматирует текст, подставляя значения переменных, доступных для MessageEvent.

    :param text: текст для форматирования.
    :param obj: экземпляр types.Message или types.ChatShortcut.

    :return: форматированый текст.
    """
    date_obj = datetime.now()
    month_name = get_month_name(date_obj.month)
    date = date_obj.strftime("%d.%m.%Y")
    str_date = f"{date_obj.day} {month_name}"
    str_full_date = str_date + f" {date_obj.year} года"  # locale

    time_ = date_obj.strftime("%H:%M")
    time_full = date_obj.strftime("%H:%M:%S")

    username = obj.author if isinstance(obj, FunPayAPI.types.Message) else obj.name
    chat_name = obj.chat_name if isinstance(obj, FunPayAPI.types.Message) else obj.name
    chat_id = str(obj.chat_id) if isinstance(obj, FunPayAPI.types.Message) else str(obj.id)

    variables = {
        "$full_date_text": str_full_date,
        "$date_text": str_date,
        "$date": date,
        "$time": time_,
        "$full_time": time_full,
        "$username": safe_text(username),
        "$message_text": str(obj),
        "$chat_id": chat_id,
        "$chat_name": safe_text(chat_name)
    }

    for var in variables:
        text = text.replace(var, variables[var])
    return text


def format_order_text(text: str, order: FunPayAPI.types.OrderShortcut | FunPayAPI.types.Order) -> str:
    """
    Форматирует текст, подставляя значения переменных, доступных для Order.

    :param text: текст для форматирования.
    :param order: экземпляр Order.

    :return: форматированый текст.
    """
    date_obj = datetime.now()
    month_name = get_month_name(date_obj.month)
    date = date_obj.strftime("%d.%m.%Y")
    str_date = f"{date_obj.day} {month_name}"
    str_full_date = str_date + f" {date_obj.year} года"  # locale
    time_ = date_obj.strftime("%H:%M")
    time_full = date_obj.strftime("%H:%M:%S")
    game = subcategory_fullname = subcategory = ""
    try:
        if isinstance(order, FunPayAPI.types.OrderShortcut) and not order.subcategory:
            game, subcategory = order.subcategory_name.rsplit(", ", 1)
            subcategory_fullname = f"{subcategory} {game}"
        else:
            subcategory_fullname = order.subcategory.fullname
            game = order.subcategory.category.name
            subcategory = order.subcategory.name
    except:
        logger.warning("Произошла ошибка при парсинге игры из заказа")  # locale
        logger.debug("TRACEBACK", exc_info=True)
    description = order.description if isinstance(order,
                                                  FunPayAPI.types.OrderShortcut) else order.short_description if order.short_description else ""
    params = order.lot_params_text if isinstance(order, FunPayAPI.types.Order) and order.lot_params else ""
    variables = {
        "$full_date_text": str_full_date,
        "$date_text": str_date,
        "$date": date,
        "$time": time_,
        "$full_time": time_full,
        "$username": safe_text(order.buyer_username),
        "$order_desc_and_params": f"{description}, {params}" if description and params else f"{description}{params}",
        "$order_desc_or_params": description if description else params,
        "$order_desc": description,
        "$order_title": description,
        "$order_params": params,
        "$order_id": order.id,
        "$order_link": f"https://funpay.com/orders/{order.id}/",
        "$category_fullname": subcategory_fullname,
        "$category": subcategory,
        "$game": game
    }

    for var in variables:
        text = text.replace(var, variables[var])
    return text


def restart_program():
    """
    Полный перезапуск FPC.
    """
    python = sys.executable
    # os.execl() не возвращает управление: процесс целиком подменяется собой,
    # поэтому «закрыть файлы через psutil» после него физически недостижимо.
    os.execl(python, python, *sys.argv)


def shut_down():
    """
    Полное отключение FPC.
    """
    try:
        os.kill(os.getpid(), signal.SIGTERM)
    except Exception:
        pass


def set_console_title(title: str) -> None:
    """
    Изменяет название консоли для Windows.
    """
    try:
        if os.name == 'nt':  # Windows
            import ctypes
            ctypes.windll.kernel32.SetConsoleTitleW(title)
    except:
        logger.warning("Произошла ошибка при изменении названия консоли")
        logger.debug("TRACEBACK", exc_info=True)


# Секретный пароль ПУ Telegram.
# bcrypt стоит в десктопной requirements.txt, но в Android-сборке (Chaquopy)
# нативного модуля нет. Раньше ленивый import bcrypt рвал хэндлер reg_admin:
# каждое сообщение от незнакомца давало в журнал
# «Произошла ошибка при выполнении хэндлера Telegram бота» и ModuleNotFoundError.
# Теперь bcrypt идёт через _bcrypt(), а без него работает чистый Python-хеш.
SECRET_KEY_PLACEHOLDER = "ХешСекретногоПароля"
PURE_HASH_PREFIX = "fpc$1$"


def _bcrypt():
    """Модуль bcrypt или None, если в этой сборке его нет."""
    try:
        import bcrypt
    except Exception:
        return None
    return bcrypt


def _pure_hash(password: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}{password}".encode("utf-8")).hexdigest()


# Хеширование пароля
def hash_password(password: str) -> str:
    bcrypt = _bcrypt()
    if bcrypt is not None:
        # Генерация соли и хеширование пароля
        return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()

    # bcrypt нет (Android / Termux) — соль + sha256, формат читает check_password.
    salt = os.urandom(16).hex()
    return f"{PURE_HASH_PREFIX}{salt}${_pure_hash(password, salt)}"


# Проверка пароля
def secret_key_unset(hashed_password) -> bool:
    """True, если секретный пароль ПУ ещё не задан (пусто или дефолт-заглушка)."""
    stored = (hashed_password or "").strip()
    return not stored or stored == SECRET_KEY_PLACEHOLDER


def secret_key_unusable(hashed_password) -> bool:
    """
    True, если проверить пароль в этой сборке не выйдет: он не задан либо
    записан bcrypt-хешем, а нативного bcrypt здесь нет (Android).
    """
    if secret_key_unset(hashed_password):
        return True
    return (hashed_password or "").strip().startswith("$2") and _bcrypt() is None


def check_password(password: str, hashed_password: str) -> bool:
    stored = (hashed_password or "").strip()
    # Пароль не задан (дефолт из first_setup) — вход закрыт, а не ошибка.
    if secret_key_unset(stored):
        return False

    if stored.startswith(PURE_HASH_PREFIX):
        try:
            _, _, salt, digest = stored.split("$", 3)
            return hmac.compare_digest(digest, _pure_hash(password, salt))
        except Exception:
            return False

    if stored.startswith("$2"):  # bcrypt-хеш, записанный на десктопе
        bcrypt = _bcrypt()
        if bcrypt is None:
            return False  # проверить нечем, но хэндлер не роняем
        try:
            return bool(bcrypt.checkpw(password.encode(), stored.encode()))
        except Exception:
            return False

    # Это не хеш: пароль, вписанный в конфиг руками.
    return hmac.compare_digest(password.encode("utf-8"), stored.encode("utf-8"))
