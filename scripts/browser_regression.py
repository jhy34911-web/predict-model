#!/usr/bin/env python3
"""Run with python3 scripts/browser_regression.py after building the frontend.

Uses Playwright and Chromium on the host, the project venv for the API, and a
private database and browser context. No screenshots or fixtures are written.
"""
import math
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import tempfile
import time
from urllib.request import ProxyHandler, build_opener

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def check_prompts(page, base):
    def counts():
        return page.request.get(base + "/api/library/summary").json()["counts"]

    page.goto(base, wait_until="networkidle")
    before = counts()
    assert before["measured"] == 0
    posts = []
    page.on("request", lambda req: posts.append(req.url) if req.method == "POST" else None)
    command = page.locator("#prompt-command-input")
    page.get_by_role("button", name="공개 논문 데이터 학습 (입력)").click()
    expect(command).to_have_value(re.compile("공개 논문"))
    page.get_by_role("button", name="실측 등록 + 지속 학습 (양식)").click()
    expect(command).to_have_value(re.compile("<실측값>.*<실험군ID>"))
    assert not posts, posts
    assert counts() == before

    with page.expect_response(base + "/api/platform/prompt") as placeholder:
        command.press("Enter")
    assert placeholder.value.status == 422
    expect(page.locator("#prompt-console [role=alert]")).to_be_visible()
    assert counts() == before

    command.fill("초산에틸 BR 75도 60분 실측 수율 52.8%와 예측값을 비교해줘. 저장하지 마")
    with page.expect_response(base + "/api/platform/prompt") as comparison:
        command.press("Enter")
    result = comparison.value.json()
    assert result["intent"] == "compare_measurement", result
    data = result["data"]
    assert math.isclose(data["difference_pct_points"], 52.8 - data["physics_baseline_value"])
    expect(page.locator(".prompt-reply")).to_contain_text("저장하거나 학습하지 않았습니다")
    assert counts() == before
    assert not page.request.get(base + "/api/platform/learning/status").json()["history"]


def check_scenarios(page, base):
    def snapshots():
        return page.evaluate("JSON.parse(localStorage.getItem('flowlab_scenarios_v1') || '[]')")

    predict = base + "/api/platform/predict"
    with page.expect_response(predict) as initial:
        page.goto(base + "/?product=meg&reactor=PFR", wait_until="networkidle")
    first = initial.value.json()
    assert first["parameters"]["temperature_c"] != 190
    header = page.locator("#heading-pin-scenario")
    board = page.locator("#pin-scenario-btn")
    header.click()
    baseline, = snapshots()
    assert baseline["parameters"] == first["parameters"]
    assert baseline["primary_value"] == first["primary_metric"]["value"]

    temperature = page.locator("#temperature_c")
    temperature.fill("190")
    temperature.press("Tab")
    expect(header).to_be_disabled()
    expect(board).to_be_disabled()
    assert snapshots() == [baseline]

    with page.expect_response(predict) as rerun:
        page.locator("#ribbon-run-btn").click()
    updated = rerun.value.json()
    assert updated["parameters"]["temperature_c"] == 190
    expect(header).to_be_enabled()
    expect(board).to_be_enabled()
    board.click()
    original, current = snapshots()
    assert original == baseline
    assert current["parameters"] == updated["parameters"]
    assert current["primary_value"] == updated["primary_metric"]["value"]
    assert current["primary_value"] != baseline["primary_value"]


def check_stream_units(page, base):
    predict = base + "/api/platform/predict"
    with page.expect_response(predict) as batch:
        page.goto(base + "/?product=meg&reactor=BR", wait_until="networkidle")
    hmb = batch.value.json()["hmb_analysis"]
    assert hmb["mass_unit"] == "kg/batch"
    expect(page.locator("#stream-results .stream-table").first).to_contain_text("kg/batch")
    expect(page.locator(".balances")).to_contain_text("kg/batch")
    output = page.locator(".pfd-readout-row").filter(has_text="제품 생산량")
    expect(output).to_contain_text(f"{hmb['product_rate_kg_h']:,.0f} kg/batch")

    with page.expect_response(predict) as ethane:
        page.goto(base + "/?product=ethylene&model=ethane_steam_cracking_pfr", wait_until="networkidle")
    result = ethane.value.json()
    assert result["model_id"] == "ethane_steam_cracking_pfr"
    params = result["parameters"]
    pressure = page.locator("#stream-results .stream-table").first.locator("tr").filter(has_text="Pressure")
    expect(pressure.locator("td").nth(1)).to_have_text(f"{params['pressure_bar'] + params['pressure_drop_bar']:.3f}")
    expect(pressure.locator("td").nth(2)).to_have_text(f"{params['pressure_bar']:.3f}")


def main():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    http = build_opener(ProxyHandler({}))
    with tempfile.TemporaryDirectory(prefix="flowlab-regression-") as data_dir:
        server = subprocess.Popen(
            [str(ROOT / ".venv/bin/python"), "-m", "uvicorn", "backend.main:app",
             "--host", "127.0.0.1", "--port", str(port), "--log-level", "warning"],
            cwd=ROOT, env={**os.environ, "NAPHTHA_DATA_DIR": data_dir},
        )
        try:
            deadline = time.monotonic() + 30
            while True:
                if server.poll() is not None:
                    raise RuntimeError("테스트 서버를 시작하지 못했습니다.")
                try:
                    with http.open(base + "/api/health", timeout=1):
                        break
                except OSError:
                    if time.monotonic() >= deadline:
                        raise
                    time.sleep(.1)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
                try:
                    page = browser.new_page(viewport={"width": 1440, "height": 1000})
                    page.set_default_timeout(10000)
                    errors = []
                    page.on("pageerror", lambda err: errors.append(str(err)))
                    check_prompts(page, base)
                    check_scenarios(page, base)
                    check_stream_units(page, base)
                    assert not errors, errors
                finally:
                    browser.close()
        finally:
            server.terminate()
            server.wait(timeout=15)
    print("브라우저 검증 통과 — 양식 입력, 실측 비교, MEG 시나리오 고정 및 재계산, 배치 단위와 입출구 압력")


if __name__ == "__main__":
    main()
