#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

PYTHON_BIN="${PYTHON_BIN:-}"
if [[ -z "$PYTHON_BIN" ]]; then
  if [[ -x /opt/homebrew/bin/python3.12 ]]; then
    PYTHON_BIN=/opt/homebrew/bin/python3.12
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
  else
    echo "未找到 python3" >&2
    exit 1
  fi
fi

if [[ ! -d .venv ]]; then
  "$PYTHON_BIN" -m venv .venv
fi
source .venv/bin/activate
pip install -q -r requirements.txt
PORT="${PORT:-8000}"
HOST="${HOST:-0.0.0.0}"
echo "照片对比看板 → http://${HOST}:${PORT}  (本机局域网可用)"
exec uvicorn app.main:app --host "$HOST" --port "$PORT" --reload
