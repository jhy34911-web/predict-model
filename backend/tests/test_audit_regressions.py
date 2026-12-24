"""Regression tests for audit follow-up fixes."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.aspen_tools import enrich_hmb_and_utilities, run_case_study_2d, solve_design_spec
from backend.data_library import default_data_dir
from backend.main import app
from backend.naphtha_model import SimulationBudgetExceeded
from backend.process_models import get_model


def test_default_data_dir_uses_home_or_xdg_not_workspace(monkeypatch, tmp_path):
    monkeypatch.delenv("NAPHTHA_DATA_DIR", raising=False)
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    assert default_data_dir() == tmp_path / "xdg" / "predict-model"

    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path / "home"))
    assert default_data_dir() == tmp_path / "home" / ".local" / "share" / "predict-model"
    assert not str(default_data_dir()).startswith("/workspace")


def test_ethane_pfr_computes_exact_cantera_enthalpy_duty():
    model = get_model("ethane_steam_cracking_pfr")
    result = model.predict(model.schema(product_id="ethylene")["defaults"], product_id="ethylene")
    assert "enthalpy_change_kw" in result["metrics"]
    assert result["metrics"]["enthalpy_change_kw"] > 0

    hmb = enrich_hmb_and_utilities(result)
    assert hmb["heat_duty_method"] == "exact_cantera_enthalpy"
    assert hmb["heat_duty_kw"] == pytest.approx(result["metrics"]["enthalpy_change_kw"], rel=1e-9)
    assert hmb["heat_duty_mw"] > 0
    assert hmb["heat_duty_regime"] == "endothermic"
    assert hmb["specific_heat_duty_gj_per_t"] is not None and hmb["specific_heat_duty_gj_per_t"] > 0


def test_naphtha_sweep_and_case_study_reject_inactive_reactor_basis_variable():
    client = TestClient(app)

    # Default residence_time mode must reject sweeping coil_length_m
    resp = client.post(
        "/api/platform/sweep",
        json={
            "product_id": "ethylene",
            "model_id": "naphtha_steam_cracking_pfr",
            "parameters": {"reactor_basis": "residence_time"},
            "variable": "coil_length_m",
            "values": [40.0, 60.0],
        },
    )
    assert resp.status_code == 422
    assert "코일 길이" in resp.json()["detail"]

    # 2D case study must reject coil_length_m in residence_time mode
    with pytest.raises(ValueError, match="코일 길이"):
        run_case_study_2d(
            service=None,
            product_id="ethylene",
            model_id="naphtha_steam_cracking_pfr",
            parameters={"reactor_basis": "residence_time"},
            var_x="cot_c",
            values_x=[820.0, 850.0],
            var_y="coil_length_m",
            values_y=[40.0, 60.0],
        )

    # 2D case study must reject residence_time_s in fixed_geometry mode
    with pytest.raises(ValueError, match="체류시간"):
        run_case_study_2d(
            service=None,
            product_id="ethylene",
            model_id="naphtha_steam_cracking_pfr",
            parameters={"reactor_basis": "fixed_geometry"},
            var_x="cot_c",
            values_x=[820.0, 850.0],
            var_y="residence_time_s",
            values_y=[0.2, 0.3],
        )


def test_design_spec_skips_single_timeout_or_raises_budget_exceeded(monkeypatch):
    model = get_model("meg_hydration_pfr")
    orig_predict = model.predict
    calls = {"n": 0}

    def flaky_first_point(params, composition=None, *, product_id="meg"):
        calls["n"] += 1
        if calls["n"] == 1:
            raise SimulationBudgetExceeded(5.0, 5.1)
        return orig_predict(params, composition, product_id=product_id)

    monkeypatch.setattr(model, "predict", flaky_first_point)
    res = solve_design_spec(
        service=None,
        product_id="meg",
        model_id="meg_hydration_pfr",
        parameters=model.schema(product_id="meg")["defaults"],
        target_value=82.0,
        manipulated_variable="temperature_c",
        tolerance=0.1,
        max_runtime_s=20.0,
    )
    assert res["status"] == "converged"
    assert abs(res["residual_error"]) <= 0.1

    def always_timeout(params, composition=None, *, product_id="meg"):
        raise SimulationBudgetExceeded(5.0, 5.1)

    monkeypatch.setattr(model, "predict", always_timeout)
    with pytest.raises(SimulationBudgetExceeded):
        solve_design_spec(
            service=None,
            product_id="meg",
            model_id="meg_hydration_pfr",
            parameters=model.schema(product_id="meg")["defaults"],
            target_value=82.0,
            manipulated_variable="temperature_c",
            tolerance=0.1,
            max_runtime_s=20.0,
        )
