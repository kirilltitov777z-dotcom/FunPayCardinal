# Портирование на Termux / Android

План правок и готовый результат. Всё, что описано ниже, уже внесено в код —
файл нужен как карта изменений и как точка отсчёта для дальнейших правок.

---

## 1. Что ломалось и почему

| Симптом | Причина |
|---|---|
| `psutil` не собирается | `psutil` — C-расширение. Android использует Bionic вместо glibc, части заголовков нет, а `setup.py` на этом падает. Ставить его смысла ноль: в FPC он нужен ровно в трёх местах, и все три читаются из `/proc` обычным Python. |
| `lxml` не собирается: «не хватает libxml2, libxslt» | `lxml` линкуется с `libxml2` и `libxslt`. В Termux их приходится ставить отдельно (`pkg install libxml2 libxslt`), а в proot/dev-окружениях их часто нет вовсе. |
| `pillow` не собирается | Тянет за собой `libjpeg-turbo`, `libpng`, `freetype`, `harfbuzz` и ещё полдесятка dev-пакетов. |

Ключевое наблюдение, которое сделало порт тривиальным:

> **В FPC нет ни одного вызова `.xpath()` и ни одного использования `etree`.**
> `lxml` применяется исключительно как движок `BeautifulSoup(html, "lxml")`
> — 18 раз, и всё.

А значит `lxml` можно спокойно заменить на `html.parser`, который входит в
стандартную поставку Python и не требует ни одной нативной зависимости.

---

## 2. План правок по файлам

### Блок A — убить зависимость от `psutil`

**A1. Новый файл `Utils/sysinfo.py`**

Чисто-Python замена psutil. Читает `/proc/meminfo`, `/proc/stat`,
`/proc/<pid>/stat`, `/proc/<pid>/statm` и отдаёт тот же API, что
использовался в коде:

```
virtual_memory()            -> .total / .used / .free / .available / .percent
cpu_percent(percpu=True)    -> список процентов по ядрам
loadavg()                   -> (1, 5, 15 минут) — фолбэк для /sys
Process().cpu_percent()     -> % загрузки процессом
Process().memory_info().rss -> RSS в байтах
Process().terminate()       -> SIGTERM
```

Отличия от psutil, сделанные осознанно:

* `cpu_percent()` на первом вызове отдаёт **реальное измеренное** значение
  (снимок → пауза → снимок → дельта), а не `0.0`, как psutil, которому
  нечего сравнивать.
* Если `/proc/stat` закрыт (некоторые proot и кастомные прошивки) — возвращает
  пустой список, а вызывающий код по этому признаку уходит на `loadavg()`.
  Ни одного необъяснимого нуля в `/sys`.
* Всё обёрнуто в `try/except OSError` — команда `/sys` не может упасть.

**A2. `Utils/cardinal_tools.py`**

* Удалён `import psutil`.
* `restart_program()` — удалён блок с `open_files()` / `connections()`.
  Он стоял **после** `os.execl()`, который никогда не возвращает управление:
  код был мёртвым и на десктопе.
* `shut_down()` — `psutil.Process().terminate()` заменён на
  `os.kill(os.getpid(), signal.SIGTERM)`. Ровно та же семантика (psutil
  на Linux шлёт SIGTERM), ноль зависимостей.

**A3. `tg_bot/bot.py`**

* Удалён `import psutil`, добавлен `from Utils import ... , sysinfo`.
* `send_system_info()` переписан на `sysinfo` + трёхветвленный фолбэк
  для блока ЦП (по ядрам → одно ядро → load average).

**A4. `requirements.txt`** — `psutil>=5.9.4` удалён. Больше нигде не нужен.

---

### Блок B — убрать обязательный `lxml`

**B1. Новый файл `FunPayAPI/common/parsers.py`**

```python
def resolve_parser() -> str:
    for candidate in ("lxml", "html.parser"):
        try:
            from bs4 import BeautifulSoup
            BeautifulSoup("", candidate)
            return candidate
        except Exception:
            continue
    return "html.parser"

BS_PARSER = resolve_parser()
```

Проверка сделана на **реальном вызове** `BeautifulSoup`, а не на `import lxml`:
так ловится случай, когда пакет установлен, но сломан (скомпилирован без
`libxslt` и падающий при первом разборе).

**B2. `FunPayAPI/account.py`** — 17 замен

```python
from FunPayAPI.common.parsers import BS_PARSER
...
BeautifulSoup(html_response, BS_PARSER)   # было: "lxml"
```

**B3. `FunPayAPI/updater/runner.py`** — 1 замена, аналогично.

**B4. `requirements.txt`** — `lxml>=5.3.0` удалён.

**B5. `main.py`** — авто-установка `lxml` через `pip._internal` на Android
больше не запускается (см. блок C).

**B6. Новый файл `requirements-optional.txt`** — `lxml` и `pillow` для
десктопа и плагинов. `Setup.bat`, `install-fpc.sh` и `Dockerfile` теперь
ставят оба файла, так что поведение на десктопе не изменилось.

---

### Блок C — авто-pip хаки

В `main.py` и `cardinal.py` стоял самодельный авто-установщик пакетов:

```python
from pip._internal.cli.main import main   # импорт pip на верхнем уровне
try:
    import lxml
except ModuleNotFoundError:
    main(["install", "-U", "lxml>=5.3.0"])  # на Termux: безнадёжные 3 минуты сборки
```

**C1. Новый файл `Utils/platform_compat.py`** — `is_android()` /
`is_termux()` / `IS_ANDROID`. Определяет Termux, proot и чистый Android по
`ANDROID_ROOT`, `ANDROID_DATA`, `PREFIX` и `/system/build.prop`.

**C2. `main.py`**

* `from pip._internal.cli.main import main` перенесён **внутрь** функции —
  pip больше не грузится на верхнем уровне (это ~0.5 с на каждом старте).
* Три блока `try/import/pip` свёрнуты в `_auto_install(package, module, native)`.
  Флаг `native=True` означает «пакет с C-кодом» — на Android он пропускается.

**C3. `cardinal.py`**

* Тот же импорт `pip._internal` удалён с верхнего уровня.
* `main(["install", "-U", "pytelegrambotapi==4.15.2"])` обёрнут в
  `if not platform_compat.IS_ANDROID`.

---

### Блок D — мелочи, которые всё-таки падают

**D1. `main.py`, PID-файл.** Блок писал в `/run/FunPayCardinal/...`.
В Termux `/run` не существует, а права на него есть только у root. Блок
обёрнут в `try/except OSError` + `os.makedirs(..., exist_ok=True)`.

**D2. `requirements.txt`.** Теперь это ядро, ставящееся **без единой
компиляции** (все пакеты — чистый Python, `bcrypt` есть готовым wheel).

**D3. Новый `requirements-termux.txt`** — просто `-r requirements.txt`,
чтобы было очевидное имя для входа.

**D4. Новый `install-fpc-termux.sh`** — термукс-аналог `install-fpc.sh`:
`pkg` вместо `apt`, без `sudo`, без `systemd`, venv внутри проекта,
`LANG` под контролем.

---

## 3. Установка в Termux

```bash
pkg install -y python clang make binutils git
git clone <url репозитория> FunPayCardinal
cd FunPayCardinal
bash install-fpc-termux.sh
./venv/bin/python main.py
```

Либо вручную, без скрипта:

```bash
pkg install -y python clang make
python -m venv venv
./venv/bin/pip install -r requirements.txt
./venv/bin/python main.py
```

`clang` и `make` нужны только для сборки `bcrypt` — на большинстве архитектур
он и так приезжает готовым wheel, тогда можно и не ставить.

Полезное:

```bash
termux-wake-lock        # иначе Android выгрузит процесс при закрытии Termux
export LANG=en_US.UTF-8 # если ругается на кодировку
```

---

## 4. Проверено

* `python -m compileall` по всему проекту — чисто.
* `pip install -r requirements.txt` в чистый venv — **0 ошибок**, ни одной
  попытки компиляции (кроме `pytelegrambotapi`, у него pure-python сборка
  wheel).
* Импорт всех модулей приложения (`FunPayAPI`, `cardinal`, `handlers`,
  `tg_bot.*`, `first_setup`, `announcements`) — ок.
* `BS_PARSER` в окружении без `lxml` → `html.parser`; на HTML вида FunPay
  (`table.table-buyers-prices`, `p.lead` c `&nbsp;`, `option[data-content]`,
  `a[href]`) разбирается одинаково корректно.
* `Utils/sysinfo.py` отдаёт реальные цифры: RSS, ОЗУ, CPU% процесса
  (99.5 % под нагрузкой), load average.

## 5. Известные ограничения

* **`/proc/stat` может быть закрыт.** Тогда в `/sys` вместо процента по
  ядрам печатается load average. Это не ошибка — так и задумано.
* **Плагины, которым нужен `psutil` или `PIL`, надо править отдельно.**
  Ядро от них больше не зависит, но `import psutil` в чужом плагине упадёт.
  Если нужно — ставьте `pip install psutil` отдельно: сборка целиком на
  стороне плагина.
* **`os.startfile` / `windll` в коде не используются** (проверено), так что
  Windows-специфичных мест, требующих вырезания, нет.
* **`install-fpc.sh` и `FunPayCardinal@.service` не тронуты** — это
  десктопные/серверные установщики, они должны остаться как были.
