"""Staged and unsplit coils should agree when they have the same profile."""
import pytest
from backend.process_models import _TrainStage
from backend.tests.test_model import toy_model


@pytest.mark.parametrize("basis", ["residence_time", "fixed_geometry"])
def test_stage_continuity_and_fresh_feed_basis(basis):
    model = toy_model()
    params = {"reactor_basis": basis, "inlet_temperature_c": 700, "cot_c": 850,
              "pressure_drop_bar": 0.4, "pressure_bar": 1.5}
    feed = {"NC7H16": 100.0}
    single = model.predict(params, feed)
    stage1 = _TrainStage(fraction=0.3)
    first = model.predict(params, feed, _stage=stage1)
    stage2 = _TrainStage(start=0.3, fraction=0.7, inlet=stage1.outlet)
    second = model.predict(params, feed, _stage=stage2)
    for key in ["temperature_c", "pressure_bar", "ethylene_yield_pct", "propylene_yield_pct"]:
        assert first["profile"][-1][key] == pytest.approx(second["profile"][0][key])
    assert first["profile"][-1]["temperature_c"] == pytest.approx(745.0)
    assert first["profile"][-1]["pressure_bar"] == pytest.approx(1.78)
    assert second["metrics"]["ethylene_yield_pct"] == pytest.approx(single["metrics"]["ethylene_yield_pct"], rel=1e-5)
    for key in ["actual_residence_time_s", "coil_length_m", "enthalpy_change_kw"]:
        assert first["metrics"][key] + second["metrics"][key] == pytest.approx(single["metrics"][key], rel=1e-5)
