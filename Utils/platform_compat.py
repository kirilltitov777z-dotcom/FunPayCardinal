"""
Определение окружения: Termux / Android.

Нужно, чтобы не пытаться компилировать на телефоне то, что на телефоне не
компилируется (lxml, psutil), и не дёргать pip там, где он только мешает.

Проверка намеренно консервативная: любое из условий достаточно, чтобы
считать окружение Android-ом.
"""

from __future__ import annotations

import os

__all__ = ["is_android", "is_termux", "IS_ANDROID", "IS_TERMUX"]


def is_android() -> bool:
    """
    Android, включая Termux и proot-окружения поверх него.

    ANDROID_ROOT / ANDROID_DATA выставляет сам Android (в proot они наследуются
    от родительского окружения), PREFIX с com.termux — признак чистого Termux
    без proot.
    """
    if os.environ.get("ANDROID_ROOT") or os.environ.get("ANDROID_DATA"):
        return True
    if "com.termux" in os.environ.get("PREFIX", ""):
        return True
    # Последний рубеж: файл прошивки виден из Termux и proot, но не из Linux.
    return os.path.exists("/system/build.prop")


def is_termux() -> bool:
    """Только настоящий Termux (без proot и без сторонних distro)."""
    return "com.termux" in os.environ.get("PREFIX", "")


IS_ANDROID = is_android()
IS_TERMUX = is_termux()
