"""Regression cases for chemistry prompts. Only the isolated test library is used."""
import pytest
from fastapi.testclient import TestClient

from backend.main import app, learning_service
from backend.process_models import get_model
from backend.prompt_executor import _extract_sweep_spec


client = TestClient(app)


def prompt(text, context=None):
    return client.post("/api/platform/prompt", json={"prompt": text, "context": context})


def counts():
    return learning_service().library.summary()["counts"]


def test_measured_train_cannot_be_saved_as_single_unit():
    ctx = {"product_id": "methanol", "model_id": "methanol_synthesis_pfr", "train_unit_count": 4}
    before = counts()
    for text, context in [
        ("현재 조건에서 실측 수율 8.96 wt% 등록해줘", ctx),
        ("메탄올 4기 병렬 조건 실측 수율 8.96 wt% 등록해줘", None),
        ("Record methanol yield for 4 parallel reactors measured yield 8.96 wt%", None),
    ]:
        response = prompt(text, context)
        assert response.status_code == 422
        assert "다중 반응기" in response.json()["detail"]
    assert counts() == before


def test_pdh_measured_feed_is_implicit():
    # Published PDH case. A fixed propane feed is a prediction output, not an input.
    response = prompt(
        "프로필렌 PFR 550도 0.8bar H2/C3H8 0 WHSV 4 실측 수율 22.56 wt% 등록해줘",
        {"product_id": "propylene", "model_id": "propane_dehydrogenation_pfr", "reactor_type": "PFR",
         "train_unit_count": 1},
    )
    assert response.status_code == 200, response.text
    record, = learning_service().library.list_records(kind="measured")
    assert record["payload"]["model_id"] == "propane_dehydrogenation_pfr"
    assert record["payload"]["composition"] == {}
    assert record["payload"]["observed_yields"] == {"propylene_yield_pct": 22.56}


def test_sweep_does_not_overwrite_fixed_conditions():
    model = get_model("haber_bosch_kinetics_pfr")
    expected = [
        model.predict({"inlet_temperature_c": 400, "outlet_temperature_c": t},
                      product_id="ammonia")["primary_metric"]["value"]
        for t in (420, 430, 440)
    ]
    for text in [
        "암모니아 PFR 입구 400도 고정하고 출구 온도 420,430,440도 비교해줘",
        "암모니아 PFR 입구 400도 고정하고 출구 온도 420~440도 10도 간격 비교해줘",
        "암모니아 PFR 출구 온도 420,430,440도 비교해줘. 입구 400도 고정",
    ]:
        response = prompt(text)
        assert response.status_code == 200, response.text
        data = response.json()["data"]
        assert data["variable"] == "outlet_temperature_c"
        assert [point["primary_metric"]["value"] for point in data["results"]] == pytest.approx(expected)
    schema = get_model("ethane_steam_cracking_pfr").schema("ethylene")
    assert _extract_sweep_spec("압력차는 0.3 bar로 고정하고 출구 압력 1,1.5,2 bar 비교", schema) == (
        "pressure_bar", [1, 1.5, 2],
    )
    assert _extract_sweep_spec("압력 2 bar 고정, 압력 강하 0.1,0.2 bar 비교", schema) == (
        "pressure_drop_bar", [0.1, 0.2],
    )


def test_sweep_normalizes_interval_and_honors_direction():
    schema = get_model("ethyl_acetate_br").schema("ethyl_acetate")
    for text in ("반응시간 1~3시간 1시간 간격", "반응시간 1~3시간 60분 간격", "반응시간 1시간,2시간,3시간"):
        assert _extract_sweep_spec(text, schema) == ("batch_time_min", [60, 120, 180])
    assert _extract_sweep_spec("반응시간 120,180,240초", schema) == ("batch_time_min", [2, 3, 4])
    response = prompt("MEG PFR 온도 190~140도 10도 간격 비교해줘")
    assert response.json()["understood"]["values"] == [190, 180, 170, 160, 150, 140]


def test_invalid_sweep_never_persists_a_subset():
    before = counts()
    for text in [
        "MEG PFR 140~190도 5도 간격 비교해줘",
        "MEG PFR 130,140,150,160,170,180,190,200도 비교해줘",
        "MEG PFR 140~190도 8단계 비교해줘",
        "MEG PFR 140~190도 0도 간격 비교해줘",
        # SMR has a required non-decreasing temperature profile. The first point
        # is valid, but the second violates that coupled constraint.
        "수소 PFR 출구 온도 700도 고정 입구 온도 600,750도 비교해줘",
    ]:
        response = prompt(text)
        assert response.status_code == 422, text
        assert counts() == before


def test_seconds_are_converted_before_validation_and_only_yield_is_observed():
    response = prompt("초산에틸 BR 70도 반응시간 30초 실측 수율 42 wt% 등록해줘")
    assert response.status_code == 422  # 0.5 min is below the 2 min lower bound.
    assert "batch_time_min" in response.json()["detail"]
    assert counts()["measured"] == 0
    response = prompt("초산에틸 BR 180초 촉매 4 wt% 실측 수율 52.9 wt% 비교해줘")
    assert response.status_code == 200, response.text
    params = response.json()["understood"]["parameters"]
    assert params["batch_time_min"] == 3
    assert params["catalyst_wt_pct"] == 4
    assert response.json()["data"]["observed_value"] == 52.9
    response = prompt("암모니아 PFR 불활성 10% 조건에서 실측 수율 20 wt% 비교해줘")
    assert response.json()["understood"]["parameters"]["inert_mole_pct"] == 10
    assert response.json()["data"]["observed_value"] == 20


def test_questions_and_negated_saves_are_read_only(monkeypatch):
    def unexpected_import(*args, **kwargs):
        pytest.fail("A question triggered a literature import")

    monkeypatch.setattr("backend.literature_training.import_and_train_literature_dataset", unexpected_import)
    before = counts()
    for text in [
        "메탄올 공개 논문 데이터를 불러와서 학습하면 어떻게 돼",
        "What happens if I load the literature data and train",
    ]:
        assert prompt(text).json()["intent"] == "literature_guidance"
    for text in [
        "초산에틸 BR 72도 33분 예측만 해줘. 저장은 하지 마",
        "초산에틸 BR 71도 33분 결과를 저장하지는 마",
        "MEG 150,170,190도 비교해줘. 라이브러리에 저장은 하지 마",
        "MEG PFR CSTR 비교해줘. 저장은 하지 말아줘",
    ]:
        assert prompt(text).json()["understood"]["saved_to_library"] is False
    assert counts() == before


def test_invalid_recycle_inputs_must_not_fall_back_to_defaults():
    for text in ("퍼지율 -2%", "분리효율 −10%"):
        assert prompt(f"암모니아 PFR {text} 재순환 계산해줘").status_code == 422
