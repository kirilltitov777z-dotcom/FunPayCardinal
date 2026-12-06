#!/usr/bin/env python3
"""
Точка входа приложения: поднимает локальный веб-интерфейс для управления ботом.

Запуск:

    python run_app.py                 # http://127.0.0.1:8765
    python run_app.py --port 9000
    python run_app.py --host 0.0.0.0  # доступно из сети (осторожно!)

Рабочая директория принудительно переводится в каталог проекта — бот и все
пути в конфигах относительные, без этого они ломаются.
"""

from __future__ import annotations

import argparse
import os
import sys


def main(argv: list[str] | None = None) -> int:
    root = os.path.dirname(os.path.abspath(__file__))
    os.chdir(root)
    if root not in sys.path:
        sys.path.insert(0, root)

    parser = argparse.ArgumentParser(description="Веб-интерфейс для запуска бота, чата и конфигов.")
    parser.add_argument("--host", default="127.0.0.1", help="адрес (по умолчанию 127.0.0.1)")
    parser.add_argument("--port", type=int, default=8765, help="порт (по умолчанию 8765)")
    parser.add_argument("--config", default=None, help="путь к _main.cfg (по умолчанию configs/_main.cfg)")
    args = parser.parse_args(argv)

    from app.server import serve

    server = serve(host=args.host, port=args.port, cwd=root, config_path=args.config)

    print(f"Приложение запущено: http://{args.host}:{args.port}")
    print("Ctrl+C — остановить.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nОстанавливаюсь…")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
