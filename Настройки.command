#!/bin/zsh
set -e
cd "${0:A:h}"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
if [[ ! -x .venv/bin/python ]]; then
  python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Требуется Python 3.11 или новее")'
  python3 -m venv .venv
fi
if ! .venv/bin/python -c 'import telethon, mcp' 2>/dev/null; then
  .venv/bin/python -m pip install -r requirements.txt
fi
.venv/bin/python src/configure.py
exec .venv/bin/python src/settings.py "$@"
