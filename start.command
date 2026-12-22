#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:$PATH"
export MPLBACKEND=Agg
if [ ! -x .venv/bin/python ] || ! .venv/bin/python -c 'import fastapi, sklearn, uvicorn, baostock' 2>/dev/null; then
  uv sync --frozen --python 3.11 --extra web --extra ml
fi
for libs in "$PWD"/.venv/lib/python*/site-packages/sklearn/.dylibs; do
  if [ -e "$libs/libomp.dylib" ]; then
    export DYLD_LIBRARY_PATH="$libs${DYLD_LIBRARY_PATH:+:$DYLD_LIBRARY_PATH}"
  fi
done
port="${LENS_PORT:-8765}"
url="http://127.0.0.1:$port"
if curl -fsS "$url/api/lens/library" >/dev/null 2>&1; then
  echo "$url/#lens"
  if [ "${LENS_OPEN:-1}" = "1" ]; then open "$url/#lens"; fi
  exit 0
fi
echo "AlphaLens  $url/#lens"
echo "本地虚拟交易。按 Control+C 停止服务。"
if [ "${LENS_OPEN:-1}" = "1" ] && [ "$(uname)" = "Darwin" ]; then
  (for i in {1..40}; do
    if curl -fsS "$url/api/lens/library" >/dev/null 2>&1; then open "$url/#lens"; exit 0; fi
    sleep 1
  done) &
fi
exec .venv/bin/python -m uvicorn src.web.api:app --host 127.0.0.1 --port "$port"
