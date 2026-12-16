#!/usr/bin/env bash
set -euo pipefail
script_dir="$(dirname -- "${BASH_SOURCE[0]}")"
cd "$script_dir/.."
exec .venv/bin/python scripts/cli_launcher.py "$@"
