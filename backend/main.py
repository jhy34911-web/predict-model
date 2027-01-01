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

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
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
    from .data_library import default_data_dir
    from .learning_service import LearningService
    directory = str(default_data_dir().resolve())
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


class RecommendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    query: str
    preference: str = "auto"
    reactor_type: str | None = None


class PlatformPredictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: str
    model_id: str | None = None
    preference: str = "auto"
    reactor_type: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    composition: list[dict[str, Any]] | dict[str, Any] | None = None


class PlatformSweepRequest(PlatformPredictRequest):
    variable: str
    values: list[Annotated[float, Field(strict=True, allow_inf_nan=False)]] = Field(min_length=2, max_length=7)


class PlantTrainUnit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tag: str = Field(default="", max_length=24)
    status: str = Field(default="online")
    temp_delta_c: Annotated[float, Field(strict=False, allow_inf_nan=False)] = 0.0
    load_pct: Annotated[float, Field(strict=False, allow_inf_nan=False)] = 100.0


class PlatformPlantTrainRequest(PlatformPredictRequest):
    topology: str = "parallel"
    feed_scaling_mode: str = "per_unit_base"
    units: list[PlantTrainUnit] = Field(min_length=1, max_length=12)


class DesignSpecRequest(PlatformPredictRequest):
    target_metric: str | None = None
    target_value: Annotated[float, Field(strict=False, allow_inf_nan=False)]
    manipulated_variable: str
    min_bound: Annotated[float, Field(strict=False, allow_inf_nan=False)] | None = None
    max_bound: Annotated[float, Field(strict=False, allow_inf_nan=False)] | None = None
    tolerance: Annotated[float, Field(strict=False, allow_inf_nan=False)] = 0.05
    max_iter: Annotated[int, Field(ge=5, le=30)] = 15


class CaseStudyRequest(PlatformPredictRequest):
    var_x: str
    values_x: list[Annotated[float, Field(strict=False, allow_inf_nan=False)]] = Field(min_length=2, max_length=5)
    var_y: str
    values_y: list[Annotated[float, Field(strict=False, allow_inf_nan=False)]] = Field(min_length=2, max_length=5)
    target_metric: str | None = None
    objective: str = "maximize"


class RecycleLoopRequest(PlatformPredictRequest):
    separation_efficiency_pct: Annotated[float, Field(strict=False, allow_inf_nan=False)] = 98.0
    purge_fraction_pct: Annotated[float, Field(strict=False, allow_inf_nan=False)] = 5.0


class PromptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(min_length=1, max_length=2000)
    context: dict[str, Any] | None = None


class QuickMeasurementRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: str
    model_id: str | None = None
    reactor_type: str | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)
    composition: dict[str, Any] = Field(default_factory=dict)
    observed_yield: Annotated[float, Field(strict=True, ge=0, le=100, allow_inf_nan=False)]
    yield_basis: str | None = None
    group_id: str = Field(min_length=1, max_length=256)
    source: str = Field(default="workbench_user_measurement", min_length=1, max_length=500)
    observed_date: str | None = None
    rights_confirmed: bool = True
    use_for_training: bool = True
    label: str = ""


class ContinualTrainRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    product_id: str | None = None
    model_id: str | None = None


class ComputeSettingsPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: str | None = None
    gpu_enabled: Annotated[bool, Field(strict=True)] | None = None
    selected_device: str | None = None
    local_llm_enabled: Annotated[bool, Field(strict=True)] | None = None
    local_llm_url: str | None = None
    local_llm_model: str | None = Field(default=None, max_length=256)


def _sanitize_json_value(value: Any) -> Any:
    """Replace non-finite floats so FastAPI 422 error payloads never crash JSON encoding."""
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, dict):
        return {k: _sanitize_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_json_value(v) for v in value]
    return value


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request, exc: RequestValidationError):
    detail = jsonable_encoder(_sanitize_json_value(exc.errors()))
    return JSONResponse(status_code=422, content={"detail": detail})


@app.middleware("http")
async def library_file_limits(request, call_next):
    limits = {
        "/api/library/import": 2 * 1024 * 1024,
        "/api/platform/library/import": 2 * 1024 * 1024,
        "/api/library/restore": 200 * 1024 * 1024,
    }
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
                             "persistent_data_library", "measured_residual_learning", "automatic_group_holdout_validation",
                             "multi_chemical_models", "optimal_model_selector", "interactive_cli",
                             "reactor_types_pfr_cstr_br", "public_benchmark_diagnostics",
                             "continual_multi_model_learning", "natural_language_prompt_executor"],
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
def library_records(
    response: Response,
    kind: str | None = None,
    product_id: str | None = None,
    model_id: str | None = None,
    limit: int = Query(100, ge=1, le=100),
    offset: int = Query(0, ge=0),
):
    def fetch():
        lib = learning_service().library
        records = lib.list_records(kind=kind, limit=limit, offset=offset, product_id=product_id, model_id=model_id)
        total = lib.count_records(kind=kind, product_id=product_id, model_id=model_id)
        response.headers["X-Total-Count"] = str(total)
        return records

    return _library_call(fetch)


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


# ---------------------------------------------------------------------------
# Multi-Chemical Yield Platform & Optimal Model Selector Endpoints
# ---------------------------------------------------------------------------

@app.get("/api/platform/products")
def platform_products():
    from .model_selector import list_products
    return {"products": list_products(library=learning_service().library)}


@app.get("/api/platform/products/{product_id}/environments")
def platform_product_environments(product_id: str):
    from .model_selector import get_production_environments
    return _library_call(lambda: get_production_environments(product_id, library=learning_service().library))


@app.get("/api/platform/benchmarks")
def platform_benchmarks(
    product_id: str | None = None,
    reactor_type: str | None = None,
    model_id: str | None = None,
):
    from .public_benchmarks import list_benchmarks
    rows = list_benchmarks(product_id=product_id, reactor_type=reactor_type, model_id=model_id)
    return {"benchmarks": rows, "count": len(rows)}


@app.get("/api/platform/recommend")
def platform_recommend_get(
    query: str = Query(..., min_length=1),
    preference: str = Query("auto"),
    reactor_type: str | None = Query(None),
):
    from .model_selector import recommend_model
    return _library_call(
        lambda: recommend_model(
            query, preference=preference, reactor_type=reactor_type, library=learning_service().library
        )
    )


@app.post("/api/platform/recommend")
def platform_recommend_post(request: RecommendRequest):
    from .model_selector import recommend_model
    return _library_call(
        lambda: recommend_model(
            request.query,
            preference=request.preference,
            reactor_type=request.reactor_type,
            library=learning_service().library,
        )
    )


@app.get("/api/platform/models/{model_id}/schema")
def platform_model_schema(model_id: str, product_id: str | None = Query(None)):
    from .model_selector import resolve_product
    from .process_models import get_model

    def fetch():
        model = get_model(model_id)
        if product_id is not None:
            spec = resolve_product(product_id)
            if spec.id not in model.supported_products:
                raise ValueError(f"모델 '{model_id}'은(는) 물질 '{spec.name_ko}'을(를) 지원하지 않습니다.")
            target_pid = spec.id
        else:
            target_pid = model.supported_products[0]
        return model.schema(product_id=target_pid)

    return _library_call(fetch)


@app.post("/api/platform/predict")
def platform_predict(request: PlatformPredictRequest):
    from .aspen_tools import enrich_hmb_and_utilities
    from .learning_service import platform_estimate
    from .model_selector import recommend_model, resolve_product
    from .process_models import get_model
    from .public_benchmarks import evaluate_against_benchmarks

    def run():
        service = learning_service()
        spec = resolve_product(request.product_id)
        if request.model_id:
            selected_model_id = request.model_id
            recommendation = None
        else:
            recommendation = recommend_model(
                spec.id,
                preference=request.preference,
                reactor_type=request.reactor_type,
                library=service.library,
            )
            selected_model_id = recommendation["recommended"]["model_id"]
        model = get_model(selected_model_id)
        if spec.id not in model.supported_products:
            raise ValueError(f"모델 '{selected_model_id}'은(는) 물질 '{spec.name_ko}' 예측을 지원하지 않습니다.")
        result = model.predict(request.parameters, request.composition, product_id=spec.id)
        result["benchmark_comparison"] = evaluate_against_benchmarks(result)
        result["learned_estimate"] = platform_estimate(service, result)
        result["hmb_analysis"] = enrich_hmb_and_utilities(result)
        record = service.library.save_process_simulation(
            result,
            label=f"{spec.name_ko} · {model.short_name}",
            source="platform_interactive_prediction",
        )
        result["library_record_id"] = record["id"]
        if recommendation is not None:
            result["model_selection"] = {
                "recommended_model_id": selected_model_id,
                "reactor_type": getattr(model, "reactor_type", "PFR"),
                "score": recommendation["recommended"]["score"],
                "summary": recommendation["selection_summary"],
            }
        return result

    return _calculate(run)


@app.post("/api/platform/sweep")
def platform_sweep(request: PlatformSweepRequest):
    from .model_selector import recommend_model, resolve_product
    from .process_models import get_model

    def run():
        service = learning_service()
        spec = resolve_product(request.product_id)
        selected_model_id = request.model_id or recommend_model(
            spec.id,
            preference=request.preference,
            reactor_type=request.reactor_type,
            library=service.library,
        )["recommended"]["model_id"]
        model = get_model(selected_model_id)
        if spec.id not in model.supported_products:
            raise ValueError(f"모델 '{selected_model_id}'은(는) 물질 '{spec.name_ko}' 비교를 지원하지 않습니다.")
        schema = model.schema(product_id=spec.id)
        if request.variable not in schema["bounds"]:
            raise ValueError(f"비교할 수 없는 변수입니다: {request.variable}")
        if selected_model_id == "naphtha_steam_cracking_pfr":
            basis = request.parameters.get("reactor_basis", "residence_time")
            if request.variable == "residence_time_s" and basis == "fixed_geometry":
                raise ValueError("고정 코일에서는 체류시간이 계산 결과입니다. 유량을 비교하세요.")
            if request.variable == "coil_length_m" and basis != "fixed_geometry":
                raise ValueError("체류시간 고정 모드에서는 코일 길이가 계산 결과입니다. 체류시간을 비교하세요.")
        low, high = schema["bounds"][request.variable]["min"], schema["bounds"][request.variable]["max"]
        for value in request.values:
            if not math.isfinite(value) or not low <= value <= high:
                raise ValueError(f"{request.variable} 허용 범위({low:g}~{high:g})를 벗어난 값이 있습니다: {value}")

        rows, start = [], time.monotonic()
        pending = []
        for value in request.values:
            if time.monotonic() - start >= 40:
                rows.append({"value": value, "status": "not_run_time_budget", "primary_metric": None, "metrics": None})
                continue
            params = {**request.parameters, request.variable: value}
            try:
                res = model.predict(params, request.composition, product_id=spec.id)
                rows.append({
                    "value": value,
                    "status": "completed",
                    "primary_metric": res["primary_metric"],
                    "metrics": res["metrics"],
                })
                pending.append((rows[-1], res))
            except SimulationBudgetExceeded as exc:
                rows.append({"value": value, "status": "solver_time_budget", "primary_metric": None, "metrics": None, "message": str(exc)})
        # Validate every operating point before recording the first result.
        # A solver timeout is explicitly represented in the returned partial sweep.
        for row, prediction in pending:
            rec = service.library.save_process_simulation(
                prediction,
                label=f"{spec.name_ko} · {model.short_name} ({request.variable}={row['value']:g})",
                source="platform_condition_sweep",
            )
            row["library_record_id"] = rec["id"]
        return {
            "product_id": spec.id,
            "model_id": selected_model_id,
            "reactor_type": getattr(model, "reactor_type", "PFR"),
            "variable": request.variable,
            "results": rows,
            "complete": all(r["status"] == "completed" for r in rows),
            "elapsed_s": time.monotonic() - start,
        }

    return _calculate(run)


@app.post("/api/platform/plant-train")
def platform_plant_train(request: PlatformPlantTrainRequest):
    from .plant_train import simulate_plant_train

    def run():
        service = learning_service()
        return simulate_plant_train(
            library=service.library,
            product_id=request.product_id,
            model_id=request.model_id,
            preference=request.preference,
            reactor_type=request.reactor_type,
            parameters=request.parameters,
            composition=request.composition,
            topology=request.topology,
            feed_scaling_mode=request.feed_scaling_mode,
            units=[u.model_dump() for u in request.units],
        )

    return _calculate(run)


@app.post("/api/platform/design-spec")
def platform_design_spec(request: DesignSpecRequest):
    from .aspen_tools import solve_design_spec

    def run():
        service = learning_service()
        return solve_design_spec(
            service=service,
            product_id=request.product_id,
            model_id=request.model_id,
            preference=request.preference,
            reactor_type=request.reactor_type,
            parameters=request.parameters,
            composition=request.composition,
            target_metric=request.target_metric,
            target_value=request.target_value,
            manipulated_variable=request.manipulated_variable,
            min_bound=request.min_bound,
            max_bound=request.max_bound,
            tolerance=request.tolerance,
            max_iter=request.max_iter,
        )

    return _calculate(run)


@app.post("/api/platform/case-study")
def platform_case_study(request: CaseStudyRequest):
    from .aspen_tools import run_case_study_2d

    def run():
        service = learning_service()
        return run_case_study_2d(
            service=service,
            product_id=request.product_id,
            model_id=request.model_id,
            preference=request.preference,
            reactor_type=request.reactor_type,
            parameters=request.parameters,
            composition=request.composition,
            var_x=request.var_x,
            values_x=request.values_x,
            var_y=request.var_y,
            values_y=request.values_y,
            target_metric=request.target_metric,
            objective=request.objective,
        )

    return _calculate(run)


@app.post("/api/platform/recycle-loop")
def platform_recycle_loop(request: RecycleLoopRequest):
    from .aspen_tools import solve_recycle_loop

    def run():
        service = learning_service()
        return solve_recycle_loop(
            service=service,
            product_id=request.product_id,
            model_id=request.model_id,
            preference=request.preference,
            reactor_type=request.reactor_type,
            parameters=request.parameters,
            composition=request.composition,
            separation_efficiency_pct=request.separation_efficiency_pct,
            purge_fraction_pct=request.purge_fraction_pct,
        )

    return _calculate(run)


@app.post("/api/platform/library/import")
def platform_library_import(request: MeasurementImport):
    from .continual_learning import train_all_continual_models

    def run():
        service = learning_service()
        result = service.library.import_process_measurements(request.records)
        if service.status()["settings"]["auto_train"]:
            pairs = sorted({
                # Use the same trimmed identifiers accepted by validate_process_measurement.
                (row["product_id"].strip(), row["model_id"].strip())
                for row in request.records
            })
            if pairs:
                result["continual_learning"] = train_all_continual_models(service.library, target_pairs=pairs)
        return result

    return _calculate(run)


@app.post("/api/platform/measurements")
def platform_quick_measurement(request: QuickMeasurementRequest):
    from datetime import date as _date
    from .continual_learning import train_continual_model
    from .measurement_targets import measurement_target
    from .model_selector import recommend_model, resolve_product
    from .process_models import get_model

    def run():
        service = learning_service()
        spec = resolve_product(request.product_id)
        if request.model_id:
            selected_model_id = request.model_id
        else:
            rec = recommend_model(spec.id, reactor_type=request.reactor_type, library=service.library)
            selected_model_id = rec["recommended"]["model_id"]
        target = measurement_target(spec.id, selected_model_id)
        if request.yield_basis is not None and request.yield_basis != target.basis:
            raise ValueError(f"{target.key} 수율 기준은 yield_basis='{target.basis}' ({target.unit})여야 합니다.")
        model = get_model(selected_model_id)
        schema = model.schema(product_id=spec.id)
        merged_params = {**schema["defaults"], **request.parameters}
        if request.composition and not schema.get("supports_composition"):
            raise ValueError(f"모델 '{selected_model_id}'은(는) composition 입력을 지원하지 않습니다.")
        comp = request.composition or (schema.get("default_composition") or {})
        baseline = model.predict(merged_params, comp if comp else None, product_id=spec.id)
        pm = baseline["primary_metric"]
        if (pm["key"], pm["unit"]) != (target.key, target.unit):
            raise ValueError("선택한 모델의 수율 지표 또는 단위가 실측 기준과 다릅니다.")

        row = {
            "product_id": spec.id,
            "model_id": selected_model_id,
            "parameters": merged_params,
            "composition": (baseline.get("composition") or {}) if schema.get("supports_composition") else {},
            "observed_yields": {pm["key"]: float(request.observed_yield)},
            "group_id": request.group_id.strip(),
            "source": request.source.strip(),
            "observed_date": request.observed_date or _date.today().isoformat(),
            "yield_basis": target.basis,
            "rights_confirmed": request.rights_confirmed,
            "use_for_training": request.use_for_training,
            "label": request.label.strip() or f"{spec.name_ko} · {model.short_name} 실측 ({request.observed_yield:.2f} {pm.get('unit', '')})",
        }
        imp = service.library.import_process_measurements([row])
        report = None
        if service.status()["settings"]["auto_train"]:
            report = train_continual_model(service.library, spec.id, selected_model_id)
        return {
            "import_result": imp,
            "product_id": spec.id,
            "model_id": selected_model_id,
            "primary_key": pm["key"],
            "unit": target.unit,
            "yield_basis": target.basis,
            "physics_baseline_value": pm["value"],
            "observed_yield": float(request.observed_yield),
            "continual_learning": report,
        }

    return _calculate(run)


def _learning_scope(product_id: str | None, model_id: str | None) -> tuple[str | None, str | None]:
    """Only omitted filters mean all models. Resolve names consistently across learning APIs."""
    from .model_selector import resolve_product
    from .process_models import get_model

    pid = resolve_product(product_id).id if product_id is not None else None
    mid = model_id.strip() if model_id is not None else None
    if mid == "":
        raise ValueError("모델 ID를 입력하거나 전체 모델을 대상으로 할 때는 필드를 생략하세요.")
    if mid:
        model = get_model(mid)
        if pid and pid not in model.supported_products:
            raise ValueError(f"모델 '{mid}'은 물질 '{pid}'을 지원하지 않습니다.")
    return pid, mid


@app.get("/api/platform/learning/status")
def platform_learning_status(product_id: str | None = None, model_id: str | None = None):
    from .continual_learning import continual_learning_status

    def run():
        pid, mid = _learning_scope(product_id, model_id)
        return continual_learning_status(learning_service().library, product_id=pid, model_id=mid)

    return _library_call(run)


@app.post("/api/platform/learning/train")
def platform_learning_train(request: ContinualTrainRequest):
    from .continual_learning import train_all_continual_models, train_continual_model

    def run():
        pid, mid = _learning_scope(request.product_id, request.model_id)
        service = learning_service()
        if pid and mid:
            return train_continual_model(service.library, pid, mid)
        return train_all_continual_models(service.library, product_id=pid, model_id=mid)

    return _calculate(run)


@app.get("/api/platform/learning/literature-report")
def platform_learning_literature_report():
    from .literature_training import load_literature_accuracy_report
    return _library_call(lambda: load_literature_accuracy_report(recompute_if_missing=True))


@app.post("/api/platform/learning/import-literature")
def platform_learning_import_literature(request: ContinualTrainRequest):
    from .literature_training import import_and_train_literature_dataset

    def run():
        service = learning_service()
        pid, mid = _learning_scope(request.product_id, request.model_id)
        res = import_and_train_literature_dataset(service.library, product_id=pid, model_id=mid)
        from .continual_learning import continual_learning_status
        res["status_summary"] = continual_learning_status(service.library)
        return res

    return _calculate(run)


@app.get("/api/platform/prompt/examples")
def platform_prompt_examples():
    from .prompt_executor import EXAMPLE_PROMPTS
    return {"examples": EXAMPLE_PROMPTS}


@app.post("/api/platform/prompt")
def platform_prompt(request: PromptRequest):
    from .prompt_executor import execute_prompt
    return _calculate(lambda: execute_prompt(request.prompt, service=learning_service(), context=request.context))


@app.get("/api/platform/compute/status")
def platform_compute_status():
    from .compute_device import resolve_active_backend
    return _library_call(lambda: resolve_active_backend(learning_service().library, force_refresh=False))


@app.post("/api/platform/compute/detect")
def platform_compute_detect():
    from .compute_device import resolve_active_backend
    return _library_call(lambda: resolve_active_backend(learning_service().library, force_refresh=True))


@app.patch("/api/platform/compute/settings")
def platform_compute_settings(request: ComputeSettingsPatch):
    from .compute_device import resolve_active_backend, update_compute_settings

    def run():
        updates = {k: v for k, v in request.model_dump().items() if v is not None}
        lib = learning_service().library
        update_compute_settings(lib, updates)
        return resolve_active_backend(lib, force_refresh=False)

    return _library_call(run)


@app.post("/api/platform/compute/benchmark")
def platform_compute_benchmark():
    from .compute_device import run_compute_benchmark
    return _calculate(lambda: run_compute_benchmark(learning_service().library))


DIST = ROOT / "frontend/dist"
if (DIST / "assets").is_dir():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")


@app.get("/")
def homepage():
    path = DIST / "index.html"
    if not path.exists():
        raise HTTPException(503, "화면을 먼저 빌드하세요: bash scripts/install.sh")
    return FileResponse(path)
