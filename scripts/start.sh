#!/usr/bin/env bash
set -euo pipefail
script_dir="$(dirname -- "${BASH_SOURCE[0]}")"
cd "$script_dir/.."
exec .venv/bin/python -m uvicorn backend.main:app --host "${YIELD_HOST:-127.0.0.1}" --port "${YIELD_PORT:-8000}"
