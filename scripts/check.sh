#!/usr/bin/env bash
set -euo pipefail
script_dir="$(dirname -- "${BASH_SOURCE[0]}")"
cd "$script_dir/.."
.venv/bin/python scripts/prepare_mechanism.py --verify
# Release large Cantera mechanisms between suites on memory-limited machines.
isolated=(test_api test_aspen_tools test_continual_and_prompt test_model test_platform_models)
skip=()
for suite in "${isolated[@]}"; do
  file="backend/tests/$suite.py"
  .venv/bin/python -m pytest "$file" -q
  skip+=("--ignore=$file")
done
.venv/bin/python -m pytest backend/tests -q "${skip[@]}"
npm --prefix frontend run build
