"""A measurement comparison is read-only unless registration is explicitly requested."""
import pytest
from fastapi.testclient import TestClient
from backend.main import app, learning_service
from backend.learning_service import platform_estimate

client = TestClient(app)


def prompt(text, **extra):
    return client.post("/api/platform/prompt", json={"prompt": text, **extra})


@pytest.mark.parametrize("text", [
    "초산에틸 BR 75도 60분 실측 수율 52.8%와 예측값을 비교해줘. 저장하지 마",
    "초산에틸 BR 실측 수율 52.8 wt% 등록하지 말고 차이만 보여줘",
    "초산에틸 실측 수율 52.8% 저장하지마",
    "초산에틸 실측 수율 52.8% 등록 가능한가요?",
    "Compare ethyl acetate BR measured yield 52.8 wt% with the prediction. Do not save",
    "Ethyl acetate BR measured yield 52.8%",
    "Read the record for ethyl acetate BR measured yield 52.8%",
    "초산에틸 실측 수율 52.8% 저장하지 말아줘",
])
def test_measurement_question_does_not_write(text):
    before = learning_service().library.summary()["counts"]
    response = prompt(text)
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["intent"] == "compare_measurement"
    assert data["data"]["difference_pct_points"] == pytest.approx(52.8 - data["data"]["physics_baseline_value"])
    assert learning_service().library.summary()["counts"] == before
    assert not client.get("/api/platform/learning/status").json()["history"]


@pytest.mark.parametrize("text", [
    "MEG 실측 수율 35 wt%를 등록하고 재학습해줘",
    "MEG 실측 수율 35 wt %는 예측 수율과 얼마나 차이나?",
    "MEG 실측 수율 35 질량% 등록해줘",
    "Record ethyl acetate measured yield 25 mol% and retrain",
    "MEG 실측 수율 45 vol% 등록해줘",
    "MEG 실측 수율 101 mol% 저장해줘",
    "MEG 실측 수율 -35 mol% 등록해줘",
    "MEG 실측 수율 − 35 mol% 저장해줘",
    "MEG -35 mol% 실측 등록해줘",
    "MEG − 35 mol% 실측 등록해줘",
    "MEG 실측 수율 45 mol%, 50 mol% 등록해줘",
    "MEG 실측 수율 45 mol%, 실측 수율 50 mol% 등록해줘",
])
def test_mismatched_measurement_never_enters_library(text):
    assert prompt(text).status_code == 422
    assert not learning_service().library.list_records(kind="measured")


def test_english_measurement_template_and_active_model():
    ctx = {"product_id": "ethyl_acetate", "model_id": "ethyl_acetate_br", "reactor_type": "BR",
           "parameters": {"temperature_c": 70, "batch_time_min": 80}}
    resp = prompt("Record ethyl acetate BR 75°C 60 min measured yield 52.8 wt% group trial_1 and retrain", context=ctx)
    assert resp.status_code == 200, resp.text
    assert resp.json()["intent"] == "record_measurement_and_train"
    assert resp.json()["understood"]["group_id"] == "trial_1"
    row, = learning_service().library.list_records(kind="measured")
    assert row["payload"]["parameters"]["temperature_c"] == 75
    assert row["payload"]["yield_basis"] == "feed_wt_pct"
    assert prompt("실측 수율 52.8%와 비교해줘", context=ctx).json()["understood"]["parameters"]["temperature_c"] == 70


def test_english_examples_and_negated_training(monkeypatch):
    assert prompt("Best reactor for ethyl acetate?").json()["intent"] == "recommend_environment"
    calls = []

    def simulate_import(library, *, product_id):
        calls.append(product_id)
        return {"message": "테스트", "results": []}

    monkeypatch.setattr("backend.literature_training.import_and_train_literature_dataset", simulate_import)
    for text in ("Do not load literature dataset and train", "공개 논문 데이터 불러와서 학습하지 마"):
        assert prompt(text).json()["intent"] != "import_literature_and_train"
    assert calls == []
    assert prompt("Load literature dataset and train").json()["intent"] == "import_literature_and_train"
    assert calls == [None]


def test_only_use_joint_naphtha_model_for_supported_targets(monkeypatch):
    svc = learning_service()
    legacy = {"status": "applied", "estimated_yields": {"ethylene_yield_pct": 30.0, "propylene_yield_pct": 15.0}}
    monkeypatch.setattr(svc, "learned_estimate", lambda result: legacy)
    other = {"status": "not_applicable"}
    monkeypatch.setattr("backend.continual_learning.apply_continual_calibration", lambda lib, result: other)
    for key in ["ethylene_yield_pct", "propylene_yield_pct", "butadiene_yield_pct", "benzene_yield_pct"]:
        result = {"model_id": "naphtha_steam_cracking_pfr", "primary_metric": {"key": key}}
        assert platform_estimate(svc, result) == (legacy if key in legacy["estimated_yields"] else other)
