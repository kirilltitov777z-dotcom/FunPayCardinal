"""
Точка входа движка Cardinal внутри APK (Chaquopy).

Запускается из EngineService в отдельном процессе ``:engine``:

* рабочая директория — внутреннее хранилище приложения (HOME), туда же
  создаются configs/, logs/, storage/, plugins/ — пакет в APK только читается;
* поднимается HTTP-сервер приложения (тот же, что и на десктопе);
* по флагу ``bot_wanted.flag`` (его пишет приложение) бот стартует сразу
  или ждёт кнопки «Запустить».
"""

from __future__ import annotations

import logging
import os
import sys

BOT_FLAG = "bot_wanted.flag"


def _wanted() -> bool:
    try:
        with open(BOT_FLAG, encoding="utf-8") as fh:
            return fh.read().strip() == "1"
    except OSError:
        return False


def main() -> None:
    os.environ.setdefault("FPC_MOBILE", "1")
    os.environ.setdefault("FPC_NO_AUTO_INSTALL", "1")

    home = os.environ.get("HOME") or os.getcwd()
    os.chdir(home)
    if home not in sys.path:
        sys.path.insert(0, home)

    for folder in ("configs", "logs", "storage", "storage/cache",
                   "storage/plugins", "storage/products", "plugins"):
        os.makedirs(folder, exist_ok=True)

    # Пустые конфиги команд — как их же создаёт main.py на свежей установке.
    for path in ("configs/auto_delivery.cfg", "configs/auto_response.cfg"):
        if not os.path.exists(path):
            with open(path, "w", encoding="utf-8"):
                pass

    from Utils.logger import configure_logging
    configure_logging()
    logging.raiseExceptions = False

    from app.server import serve

    server = serve(host="127.0.0.1", port=8765, cwd=home, autostart_bot=_wanted())
    logging.getLogger("mobile").info("Движок Cardinal запущен: http://127.0.0.1:8765 "
                                     "(бот: %s)", "по флагу" if _wanted() else "по кнопке")
    try:
        server.serve_forever()
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
