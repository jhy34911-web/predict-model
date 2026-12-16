#!/usr/bin/env bash
set -euo pipefail
script_dir="$(dirname -- "${BASH_SOURCE[0]}")"
cd "$script_dir/.."
.venv/bin/python scripts/prepare_mechanism.py --verify
.venv/bin/python -m pytest backend/tests -q
npm --prefix frontend run build
