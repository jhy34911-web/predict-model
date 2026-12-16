#!/usr/bin/env bash
set -euo pipefail
script_dir="$(dirname -- "${BASH_SOURCE[0]}")"
cd "$script_dir/.."
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
fi
.venv/bin/python -m pip install --cache-dir "$PWD/.cache/pip" -r requirements.lock
npm --prefix frontend ci --cache "$PWD/.cache/npm"
.venv/bin/python scripts/prepare_mechanism.py --verify
npm --prefix frontend run build
