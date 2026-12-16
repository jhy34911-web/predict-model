"""HTTP boundary for real kinetics; each request owns its mutable Cantera gas."""
from __future__ import annotations

import json
import math
import os
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated, Any

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from .naphtha_model import NaphthaCrackingModel, SimulationBudgetExceeded, validate_inputs

ROOT = Path(__file__).resolve().parents[1]
VERSION = "1.0.0"


@asynccontextmanager
async def lifespan(application):
    learning_service()
    yield
    for service in list(_learning_services.values()):
        service.shutdown(wait=False)


app = FastAPI(title="나프타 스팀 크래킹 · Cantera PFR", version=VERSION,
              docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan)
# Both Cantera gas objects and BLAS thread-pool settings are mutable. Keep
# calculations serial in this single-process scientific service.
calculation_lock = threading.Lock()
_learning_services = {}
_service_lock = threading.Lock()


def learning_service():
    from .learning_service import LearningService
    directory = str(Path(os.environ.get("NAPHTHA_DATA_DIR", "/workspace/.local/share/predict-model")).resolve())
    with _service_lock:
        if directory not in _learning_services or getattr(_learning_services[directory], "_closed", False):
            _learning_services[directory] = LearningService(data_dir=directory, calculation_lock=calculation_lock)
        return _learning_services[directory]


class PredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parameters: dict[str, Any] = Field(default_factory=dict)
    composition: list[dict[str, Any]] | dict[str, Any] | None = None


class SweepRequest(PredictionRequest):
    variable: str
    values: list[Annotated[float, Field(strict=True, allow_inf_nan=False)]] = Field(min_length=2, max_length=7)


class VerificationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    parameters: dict[str, Any] = Field(default_factory=dict)


class MeasurementImport(BaseModel):
    model_config = ConfigDict(extra="forbid")
    records: list[dict[str, Any]] = Field(min_length=1, max_length=1000)


class BackupRestore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    backup: dict[str, Any]


class LearningSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    auto_train: Annotated[bool, Field(strict=True)]


@app.middleware("http")
async def library_file_limits(request, call_next):
    limits = {"/api/library/import": 2 * 1024 * 1024, "/api/library/restore": 20 * 1024 * 1024}
    if request.url.path in limits and request.method == "POST":
        if len(await request.body()) > limits[request.url.path]:
            return JSONResponse(status_code=413, content={"detail": "선택한 라이브러리 파일이 크기 제한을 초과했습니다."})
    return await call_next(request)


@app.exception_handler(SimulationBudgetExceeded)
async def budget_handler(request, exc):
    return JSONResponse(status_code=503, content={"detail": str(exc), "prediction_complete": False})


def _calculate(function):
    if not calculation_lock.acquire(blocking=False):
        raise HTTPException(429, "다른 계산이 진행 중입니다. 완료 후 다시 실행하세요.")
    try:
        result = function()
        # JSON must never carry a NaN/Infinity as a valid prediction.
        json.dumps(result, allow_nan=False)
        return result
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc
    finally:
        calculation_lock.release()


@app.get("/api/health")
def health():
    return {"status": "ok", "version": VERSION,
            "capabilities": ["cantera_pfr", "fixed_geometry", "first_order_verification", "experimental_diagnostic",
                             "persistent_data_library", "measured_residual_learning", "automatic_group_holdout_validation"],
            "reconstruction_notice": "Core rebuilt and revalidated after the previous workspace files were unavailable; legacy views are not restored.",
            "plant_validated": False}


@app.get("/api/cracking/catalog")
def catalog():
    return NaphthaCrackingModel().catalog()


@app.post("/api/cracking/predict")
def predict(request: PredictionRequest):
    def run():
        result = NaphthaCrackingModel().predict(request.parameters, request.composition)
        service = learning_service()
        result["learned_estimate"] = service.learned_estimate(result)
        record = service.library.save_simulation(result, source="interactive_prediction")
        result["library_record_id"] = record["id"]
        return result
    return _calculate(run)


@app.post("/api/cracking/sweep")
def sweep(request: SweepRequest):
    allowed = {"cot_c", "pressure_bar", "steam_ratio", "residence_time_s", "feed_rate_kg_h"}
    if request.variable not in allowed or not all(math.isfinite(x) for x in request.values):
        raise HTTPException(422, "비교할 변수 또는 값이 잘못됐습니다.")
    if request.variable == "residence_time_s" and request.parameters.get("reactor_basis") == "fixed_geometry":
        raise HTTPException(422, "고정 코일에서는 체류시간이 계산 결과입니다. 유량을 비교하세요.")

    def run():
        model = NaphthaCrackingModel()
        # Validate the base case and every requested point before running any.
        # Each prediction still performs its complete scientific validation.
        for value in request.values:
            validate_inputs({**request.parameters, request.variable: value}, request.composition)
        rows, start = [], time.monotonic()
        for value in request.values:
            if time.monotonic() - start >= 40:
                rows.append({"value": value, "status": "not_run_time_budget", "metrics": None})
                continue
            parameters = {**request.parameters, request.variable: value}
            try:
                result = model.predict(parameters, request.composition)
                service = learning_service()
                result["learned_estimate"] = service.learned_estimate(result)
                record = service.library.save_simulation(result, source="condition_sweep")
                rows.append({"value": value, "status": "completed", "metrics": result["metrics"],
                             "library_record_id": record["id"], "learned_estimate": result["learned_estimate"]})
            except SimulationBudgetExceeded as exc:
                rows.append({"value": value, "status": "solver_time_budget", "metrics": None, "message": str(exc)})
        return {"variable": request.variable, "results": rows,
                "complete": all(row["status"] == "completed" for row in rows),
                "elapsed_s": time.monotonic() - start}
    return _calculate(run)


@app.get("/api/cracking/verification/first-order/catalog")
def verification_catalog():
    from .first_order_verification import first_order_catalog
    return first_order_catalog()


@app.post("/api/cracking/verification/first-order")
def verify_first_order(request: VerificationRequest):
    from .first_order_verification import verify_first_order as verify
    def run():
        result = verify(request.parameters)
        record = learning_service().library.save_verification(result, source="interactive_first_order_verification")
        result["library_record_id"] = record["id"]
        return result
    return _calculate(run)


def _library_call(action):
    try:
        return action()
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(422, str(exc)) from exc


@app.get("/api/library/summary")
def library_summary():
    return learning_service().library.summary()


@app.get("/api/library/records")
def library_records(kind: str | None = None, limit: int = Query(100, ge=1, le=100), offset: int = Query(0, ge=0)):
    return _library_call(lambda: learning_service().library.list_records(kind=kind, limit=limit, offset=offset))


@app.get("/api/library/records/{record_id}")
def library_record(record_id: str):
    record = learning_service().library.get_record(record_id)
    if record is None:
        raise HTTPException(404, "보존한 자료를 찾지 못했습니다.")
    return record


@app.get("/api/library/export")
def library_export():
    return JSONResponse(learning_service().library.export_library(),
                        headers={"Content-Disposition": 'attachment; filename="naphtha-data-library.json"'})


@app.post("/api/library/import")
def library_import(request: MeasurementImport):
    def run():
        service = learning_service()
        result = service.library.import_measurements(request.records)
        if service.status()["settings"]["auto_train"]:
            result["training_job"] = service.request_training(reason="measurement_import")
        return result
    return _library_call(run)


@app.post("/api/library/restore")
def library_restore(request: BackupRestore):
    def run():
        service = learning_service()
        result = service.library.restore_records(request.backup)
        if service.status()["settings"]["auto_train"]:
            result["training_job"] = service.request_training(reason="backup_records_restored")
        return result
    return _library_call(run)


@app.get("/api/learning/status")
def learning_status():
    return learning_service().status()


@app.patch("/api/learning/settings")
def learning_settings(request: LearningSettings):
    return learning_service().set_auto_train(request.auto_train)


@app.post("/api/learning/train")
def learning_train():
    return _library_call(lambda: learning_service().request_training(reason="manual"))


@app.get("/api/learning/models")
def learning_models():
    return learning_service().library.list_models(limit=100)


@app.get("/api/cracking/experimental-validation")
def experimental_report():
    from .experimental_validation import reviewed_report
    return reviewed_report()


@app.get("/api/cracking/experimental-validation/report.json")
def experimental_download():
    return JSONResponse(experimental_report(), headers={"Content-Disposition": 'attachment; filename="experimental-comparison.json"'})


@app.get("/api/cracking/validation")
def validation():
    path = ROOT / "data/naphtha_validation/validation_report.json"
    return json.loads(path.read_text()) if path.exists() else {"status": "not_run", "plant_validated": False}


DIST = ROOT / "frontend/dist"
if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/")
def homepage():
    path = DIST / "index.html"
    if not path.exists():
        raise HTTPException(503, "화면을 먼저 빌드하세요: bash scripts/install.sh")
    return FileResponse(path)
