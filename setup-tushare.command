#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
if [ ! -x .venv/bin/python ]; then
  uv sync --frozen --python 3.11 --extra web --extra ml
fi
exec .venv/bin/python -m src.lens.providers setup
