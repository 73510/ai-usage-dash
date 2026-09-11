#!/usr/bin/env bash
set -euo pipefail

AI_DASH_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if command -v python3 >/dev/null 2>&1; then
  AI_DASH_PYTHON="$(command -v python3)"
elif command -v python >/dev/null 2>&1; then
  AI_DASH_PYTHON="$(command -v python)"
else
  echo "Python 3.9+가 필요합니다." >&2
  exit 1
fi

exec "$AI_DASH_PYTHON" "$AI_DASH_ROOT/serve.py" "$@"
