"""
Чисто-Python замена psutil для Termux / Android.

psutil — C-расширение, которое на Android не собирается: Bionic не даёт
части заголовков, а структура /proc отличается от настольного Linux.
Здесь всё читается напрямую из /proc, поэтому модуль работает и в Termux,
и в proot, и в обычном Linux — без единой строчки компиляции.

Публичное API повторяет ровно то, что использовалось в FPC:
    virtual_memory()            -> .total / .used / .free / .available / .percent
    cpu_percent(percpu=True)    -> список процентов по ядрам
    Process().cpu_percent()     -> % загрузки процессом
    Process().memory_info().rss -> RSS в байтах
    Process().terminate()       -> SIGTERM самому себе
"""

from __future__ import annotations

import os
import signal
import time
from typing import NamedTuple

__all__ = ["VMemory", "PMem", "virtual_memory", "cpu_percent", "cpu_count", "loadavg", "Process"]


class VMemory(NamedTuple):
    total: int
    available: int
    percent: float
    used: int
    free: int
    buffers: int
    cached: int
    shared: int


class PMem(NamedTuple):
    rss: int
    vms: int


def _sysconf(name: str, default: int) -> int:
    try:
        return int(os.sysconf(name))
    except (OSError, ValueError, AttributeError):
        return default


_PAGE_SIZE = _sysconf("SC_PAGE_SIZE", 4096)
_CLK_TCK = _sysconf("SC_CLK_TCK", 100)


# --------------------------------------------------------------------------- #
#  ОЗУ
# --------------------------------------------------------------------------- #

def _meminfo() -> dict[str, int]:
    out: dict[str, int] = {}
    try:
        with open("/proc/meminfo", "r", encoding="ascii", errors="ignore") as fh:
            for line in fh:
                key, sep, rest = line.partition(":")
                if not sep:
                    continue
                parts = rest.split()
                if not parts:
                    continue
                try:
                    out[key] = int(parts[0]) * 1024  # в /proc/meminfo значения в kB
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def virtual_memory() -> VMemory:
    """
    Псевдоним psutil.virtual_memory(): тот же смысл полей,
    та же арифметика, что в psutil._pslinux.
    """
    m = _meminfo()
    total = m.get("MemTotal", 0)
    free = m.get("MemFree", 0)
    buffers = m.get("Buffers", 0)
    cached = m.get("Cached", 0)
    available = m.get("MemAvailable", free + buffers + cached)
    used = max(0, total - free - buffers - cached)
    percent = round((total - available) * 100.0 / total, 1) if total else 0.0
    return VMemory(total, available, percent, used, free, buffers, cached, m.get("Shmem", 0))


# --------------------------------------------------------------------------- #
#  ЦП
# --------------------------------------------------------------------------- #

def _read_cpu_rows() -> list[list[int]]:
    """
    Строки вида `cpu0 4705 140 740 4594 792 0 189 0 0 0`
    (агрегатная строка `cpu ` отбрасывается — она нам не нужна).
    """
    rows: list[list[int]] = []
    try:
        with open("/proc/stat", "r", encoding="ascii", errors="ignore") as fh:
            for line in fh:
                parts = line.split()
                if not parts:
                    continue
                name = parts[0]
                if not (name.startswith("cpu") and name[3:].isdigit()):
                    continue
                try:
                    rows.append([int(x) for x in parts[1:]])
                except ValueError:
                    continue
    except OSError:
        pass
    return rows


def _busy_total(v: list[int]) -> tuple[int, int]:
    """
    (занято, всего) в тиках.
    Порядок полей: user nice system idle iowait irq softirq steal.
    guest/guest_nice не считаем отдельно — ядро уже включает их в user/nice.
    """
    v = v + [0] * (8 - len(v))
    user, nice, system, idle, iowait, irq, softirq, steal = v[:8]
    busy = user + nice + system + irq + softirq + steal
    return busy, busy + idle + iowait


def cpu_percent(percpu: bool = False, interval: float = 0.2):
    """
    Загрузка ЦП за последние `interval` секунд.

    В отличие от psutil (который на первом вызове отдаёт 0.0, потому что
    нечего сравнивать) здесь значение всегда осмысленное: снимок -> пауза ->
    снимок -> дельта. Это ровно то, что нужно для команды /sys в телеграме.

    Если /proc/stat недоступен (некоторые proot и кастомные прошивки), вместо
    пустых нулей возвращается пустой список / 0.0 — вызывающий код по этому
    признаку понимает, что надо брать load average через loadavg().
    """
    first = _read_cpu_rows()
    if not first:
        return [] if percpu else 0.0

    time.sleep(interval)

    second = _read_cpu_rows()
    if not second or len(second) != len(first):
        return [] if percpu else 0.0

    result: list[float] = []
    for a, b in zip(first, second):
        busy_a, total_a = _busy_total(a)
        busy_b, total_b = _busy_total(b)
        delta = total_b - total_a
        result.append(round((busy_b - busy_a) * 100.0 / delta, 1) if delta > 0 else 0.0)

    return result if percpu else result[0]


def loadavg() -> tuple[float, float, float]:
    """
    Средняя нагрузка за 1, 5 и 15 минут.

    Резервный источник для /sys, когда /proc/stat закрыт: os.getloadavg()
    работает там, где прямое чтение /proc/loadavg уже запрещено.
    """
    try:
        return os.getloadavg()
    except (OSError, AttributeError):
        return (0.0, 0.0, 0.0)


def cpu_count() -> int:
    return os.cpu_count() or 1


# --------------------------------------------------------------------------- #
#  Процесс
# --------------------------------------------------------------------------- #

class Process:
    """
    Читает /proc/<pid>/*. На Android 10+ чужой /proc/<pid> скрыт, но FPC
    меряет сам себя — своего /proc/<pid> всегда можно прочитать.
    """

    def __init__(self, pid: int | None = None) -> None:
        self.pid = os.getpid() if pid is None else pid

    def _stat_fields(self) -> list[str]:
        """
        Считывает /proc/<pid>/stat и возвращает поля, начиная с 3-го (state).

        comm в скобках может содержать и пробелы, и ')' — поэтому режем по
        последней закрывающей скобке, а не по split().
        """
        with open(f"/proc/{self.pid}/stat", "r", encoding="ascii", errors="ignore") as fh:
            data = fh.read()
        idx = data.rfind(")")
        if idx == -1:
            return []
        return data[idx + 2:].split()

    def memory_info(self) -> PMem:
        """
        RSS и VMS в байтах. /proc/<pid>/statm надёжнее stat: там уже страницы.
        """
        try:
            with open(f"/proc/{self.pid}/statm", "r", encoding="ascii", errors="ignore") as fh:
                fields = fh.read().split()
            size, resident = int(fields[0]), int(fields[1])
            return PMem(resident * _PAGE_SIZE, size * _PAGE_SIZE)
        except (OSError, ValueError, IndexError):
            pass

        # Запасной путь — поля 23 (vsize) и 24 (rss) из /proc/<pid>/stat.
        try:
            f = self._stat_fields()
            vms = int(f[20])
            rss = max(0, int(f[21])) * _PAGE_SIZE
            return PMem(rss, vms)
        except (OSError, ValueError, IndexError):
            return PMem(0, 0)

    def cpu_times(self) -> tuple[float, float]:
        """(user, system) в секундах — поля 14 (utime) и 15 (stime)."""
        f = self._stat_fields()
        return int(f[11]) / _CLK_TCK, int(f[12]) / _CLK_TCK

    def cpu_percent(self, interval: float = 0.1) -> float:
        """Доля процессорного времени процесса за wall-clock интервал, %."""
        try:
            t0 = sum(self.cpu_times())
            w0 = time.time()
            time.sleep(interval)
            t1 = sum(self.cpu_times())
            wall = time.time() - w0
        except (OSError, ValueError, IndexError):
            return 0.0
        if wall <= 0:
            return 0.0
        return round(max(0.0, (t1 - t0) * 100.0 / wall), 1)

    def terminate(self) -> None:
        """То же, что psutil.Process.terminate(): SIGTERM."""
        try:
            os.kill(self.pid, signal.SIGTERM)
        except (OSError, AttributeError, PermissionError):
            pass
