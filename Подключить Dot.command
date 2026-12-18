#!/bin/zsh
set -e
cd "${0:A:h}"
[[ -x .venv/bin/python ]] || { echo "Сначала запустите Настройки.command"; exit 1; }
exec .venv/bin/python src/dot_setup.py
