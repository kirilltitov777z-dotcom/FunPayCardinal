"""
Выбор парсера BeautifulSoup.

lxml — C-расширение, которому нужны libxml2 и libxslt. В Termux их приходится
ставить отдельно, а в прошивках/окружениях без dev-пакетов их просто нет.
FPC использует lxml исключительно как движок BeautifulSoup (вызовов .xpath()
и etree в коде ноль), поэтому запасной вариант `html.parser` — он входит в
стандартную поставку Python и не требует ни одной нативной зависимости.

`BS_PARSER` берёт lxml, где он есть, и молча откатывается на `html.parser`
там, где его нет.
"""

from __future__ import annotations

__all__ = ["BS_PARSER", "resolve_parser"]


def resolve_parser() -> str:
    """
    Проверяет парсеры в порядке предпочтения и возвращает первый рабочий.

    Проверка делается на реальном вызове BeautifulSoup, а не на `import lxml`:
    так ловится случай, когда пакет установлен, но сломан (например,
    скомпилирован без libxslt и падающий при первом разборе).
    """
    for candidate in ("lxml", "html.parser"):
        try:
            from bs4 import BeautifulSoup
            BeautifulSoup("", candidate)
            return candidate
        except Exception:
            continue
    return "html.parser"


BS_PARSER = resolve_parser()
