"""A tiny physical conversion must not disappear in subtraction from one."""
import pytest
from backend.first_order_verification import verify_first_order


def test_low_conversion_is_positive_and_matches_expm1_reference():
    result = verify_first_order({"temperature_c": 400, "volume_m3": 1e-6,
                                 "volumetric_flow_m3_s": 100})
    assert 0 < result["analytical_conversion_pct"] < 1e-15
    assert result["numerical_conversion_pct"] == pytest.approx(result["analytical_conversion_pct"], rel=1e-10, abs=0)
    assert result["profile"][-1]["numerical_conversion_pct"] > 0
