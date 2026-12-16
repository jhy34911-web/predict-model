# AGENTS.md — Repository Guide for OpenAI Codex & Coding Agents

This repository (`predict-model`) is a multi-chemical process yield prediction platform built with Python 3.12 (FastAPI, Cantera, SciPy, NumPy, SQLite) and TypeScript/Vite. It supports 10 chemical products, 24 physics/kinetics models across `PFR`, `CSTR`, `BR`, and `EQUILIBRIUM` reactor environments, an append-only internal SQLite data library, continual residual self-learning with Leave-One-Group-Out cross-validation (LOGO-CV), a Korean/English natural-language prompt executor, GPU/CPU accelerator auto-detection, and a verified peer-reviewed open-access experimental dataset.

## Environment & Commands

Run commands from the repository root:

- **Initial setup (Python venv, pip lockfile, npm ci, mechanism verify, frontend build):**
  ```bash
  bash scripts/install.sh
  ```
- **Full verification suite (mechanism integrity + 176 pytest tests + frontend TypeScript/Vite build):**
  ```bash
  bash scripts/check.sh
  ```
- **Targeted fast tests (continual learning, NL prompt, GPU/CPU compute, literature learning):**
  ```bash
  .venv/bin/python -m pytest backend/tests/test_continual_and_prompt.py backend/tests/test_platform_models.py -q
  ```
- **Frontend build only:**
  ```bash
  npm --prefix frontend run build
  ```
- **Start local web server (`http://127.0.0.1:8000`):**
  ```bash
  bash scripts/start.sh
  ```
- **Interactive / scriptable CLI (3-step workflow, prompt mode, compute status, literature eval):**
  ```bash
  bash scripts/cli.sh --list
  bash scripts/cli.sh --prompt "MEG PFR이랑 CSTR 비교해줘" --json
  bash scripts/cli.sh --eval-literature
  ```
- **Re-run verified peer-reviewed literature LOGO-CV accuracy evaluation:**
  ```bash
  .venv/bin/python scripts/evaluate_literature_learning.py
  ```

## Architecture Map

- `backend/main.py`: FastAPI server, Pydantic request schemas, legacy `/api/cracking/*` + `/api/library/*` + `/api/learning/*` routes, and multi-chemical `/api/platform/*` routes.
- `backend/naphtha_model.py` & `backend/learning_model.py`: Core JetSurF 2.0 Cantera naphtha PFR solver and legacy naphtha residual learner. Preserve their public interfaces and scientific honesty invariants.
- `backend/process_models.py` & `backend/reactor_models.py`: 24 first-principles chemical models (`PFR`, `CSTR`, `BR`, `EQUILIBRIUM`) covering 10 products (`ethylene`, `propylene`, `butadiene`, `ammonia`, `methanol`, `hydrogen`, `styrene`, `acetic_acid`, `ethylene_glycol`, `ethyl_acetate`).
- `backend/model_selector.py`: 3-step product catalog, production environment recommender (`PFR`/`CSTR`/`BR`/`EQUILIBRIUM`), and optimal model scoring.
- `backend/data_library.py`: Append-only SQLite scientific data library (`library.sqlite3`), stored outside the repo (`NAPHTHA_DATA_DIR`).
- `backend/continual_learning.py`: Multi-chemical continual residual self-learning (`Δy = y_measured - y_physics`) with strictly leak-free nested-CV Ridge regularization and independent-group LOGO-CV promotion gating (`>= 5%` and `>= 0.05` MAE improvement; minimum 6 distinct conditions across 3 independent groups).
- `backend/literature_training.py`: Verified open-access peer-reviewed dataset loader, isolated temporary-DB LOGO-CV evaluator, and opt-in continual trainer.
- `backend/prompt_executor.py`: Deterministic Korean/English natural-language command parser and executor (predict, compare reactors, sensitivity sweep, environment recommendation, measurement registration + retrain, compute status, literature report/training).
- `backend/compute_device.py`: CPU/GPU (`nvidia-smi`, PyTorch CUDA/MPS, CuPy) auto-detection, RTX 5070 / Blackwell CUDA 12.8 guidance, toggleable acceleration, and strictly localhost-only optional Ollama hint helper.
- `backend/public_benchmarks.py` & `data/public_benchmarks/`:
  - `chemical_benchmarks.json`: 17 reference diagnostic benchmarks (never used as training labels).
  - `literature_experimental_dataset.json`: 50 verified real experimental/plant measurements (20 literature sources, DOI/URL + verbatim values + exact conversion formulas).
  - `literature_accuracy_report.json`: Reproducible LOGO-CV evaluation output.
- `frontend/src/`: TypeScript + Vite SPA (`main.ts`, `library.ts`, `platform.css`, `styles.css`).
- `backend/tests/`: Pytest suite with automatic `tmp_path` isolation in `conftest.py`.

## Non-Negotiable Engineering & Scientific Invariants

1. **Zero Fabricated Data:** Never invent, extrapolate, or synthesize experimental/plant measurements. Every entry in `literature_experimental_dataset.json` must trace to a real published source with DOI/URL and explicit unit conversion.
2. **Default Library Purity:** A fresh `DataLibrary` MUST start with `counts["measured"] == 0` and `training_eligible == 0`. Never auto-insert literature or synthetic rows inside `DataLibrary.bootstrap()`. Literature loading must remain strictly opt-in.
3. **API Compatibility:** Keep `VERSION = "1.0.0"` in `backend/main.py` and keep all existing `/api/health`, `/api/cracking/*`, `/api/library/*`, and `/api/learning/*` endpoints backward-compatible.
4. **No Data Leakage in Validation:** Continual learning must strictly evaluate out-of-group via Leave-One-Group-Out CV across independent `group_id` campaigns; hyperparameter (`alpha`) selection must happen strictly inside the training fold only.
5. **Security Boundaries:** Keep `local_llm_url` in `backend/compute_device.py` restricted to localhost (`127.0.0.1`, `localhost`, `::1`). Never commit `.venv/`, `*.sqlite3`, `.env`, or credentials.
6. **UI & Docs Language:** User-facing UI text, CLI prompts, and error messages are written in natural Korean.
7. **Always Verify Before Finishing:** Run `npm --prefix frontend run build` when touching `frontend/src/`, and run `.venv/bin/python -m pytest backend/tests -q` (or `bash scripts/check.sh`) before committing.
