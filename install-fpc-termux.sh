#!/data/data/com.termux/files/usr/bin/bash
#
# Установка FunPay Cardinal в Termux на Android.
#
# Отличия от install-fpc.sh (десктопный скрипт):
#   * без sudo, без systemd, без venv-под /home — в Termux ни того, ни другого;
#   * вместо apt используется pkg;
#   * вместо requirements-optional.txt (lxml, pillow) ставится только ядро:
#     FPC сам откатывается на html.parser и больше не требует psutil.
#
# Запуск:  bash install-fpc-termux.sh

set -e

RED='\033[1;91m'
CYAN='\033[1;96m'
GREEN='\033[1;92m'
RESET='\033[0m'

step() { echo -e "\n${CYAN}==> $1${RESET}"; }
fail() { echo -e "${RED}!! $1${RESET}"; exit 1; }

if ! command -v pkg >/dev/null 2>&1; then
  fail "pkg не найден. Скрипт рассчитан на Termux (https://termux.dev)."
fi

cd "$(dirname "$0")"

step "Обновляю пакеты Termux"
pkg update -y || true

# python        - интерпретатор
# clang, make   - нужен bcrypt (C-расширение)
# binutils      - ld/ar для сборки тех же расширений
# pkg-config    - иногда спрашивают скрипты сборки пакетов
# git           - для обновления FPC из репозитория
step "Ставлю системные зависимости"
pkg install -y python clang make binutils pkg-config git \
  || fail "Не удалось установить системные пакеты."

if [ -z "${LANG:-}" ]; then
  export LANG=en_US.UTF-8
  echo -e "${RED}LANG не был задан — принудительно выставил en_US.UTF-8.${RESET}"
fi

step "Создаю виртуальное окружение"
if [ ! -x venv/bin/python ]; then
  python -m venv venv || fail "Не удалось создать venv."
fi
PY=venv/bin/python

step "Ставлю зависимости FPC"
"$PY" -m pip install --upgrade pip setuptools wheel
"$PY" -m pip install -r requirements.txt \
  || fail "pip не смог поставить зависимости. Скинь вывод выше."

step "Создаю рабочие каталоги"
mkdir -p configs logs storage storage/cache storage/plugins storage/products plugins

echo -e "\n${GREEN}Готово.${RESET}"
echo
echo "  Запуск:   ./venv/bin/python main.py"
echo "  Остановка: Ctrl+C"
echo
echo -e "${CYAN}Первый запуск откроет мастер первичной настройки (configs/_main.cfg).${RESET}"
echo -e "${CYAN}Чтобы бот не убивался при закрытии Termux, держи окно открытым${RESET}"
echo -e "${CYAN}или запускай через:  termux-wake-lock${RESET}"
