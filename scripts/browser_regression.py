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


def check_qa_hardening(page, base):
    import json

    predict = base + "/api/platform/predict"

    # 1. Stored XSS via calibrated_version & [null] localStorage DoS
    page.goto(base, wait_until="networkidle")
    page.evaluate("""() => {
        window.__xss_fired = false;
        localStorage.setItem('flowlab_scenarios_v1', JSON.stringify([
            {
                id: 'x', label: 'A', product_id: 'ammonia', product_name_ko: 'NH3',
                model_id: 'haber_bosch_kinetics_pfr',
                reactor_type: 'PFR', primary_value: 10, primary_unit: 'wt%',
                calibrated_value: 12.5,
                calibrated_version: '1<img src=x onerror="window.__xss_fired=true">'
            },
            null,
            'corrupt_string'
        ]));
    }""")
    with page.expect_response(predict):
        page.goto(base + "/?product=meg&reactor=PFR", wait_until="networkidle")
    assert not page.evaluate("Boolean(window.__xss_fired)"), "Stored XSS fired via calibrated_version!"
    # Corrupt entries must be sanitized out so workbench renders cleanly
    stored_after = page.evaluate("JSON.parse(localStorage.getItem('flowlab_scenarios_v1') || '[]')")
    assert all(isinstance(s, dict) and s.get("calibrated_version") is None for s in stored_after), stored_after
    page.evaluate("localStorage.clear()")

    # 2. Data Library filtered pagination (0 rows -> 0 total, Next disabled)
    page.goto(base, wait_until="networkidle")
    page.locator("#library-product").select_option("ammonia")
    expect(page.locator(".library-pagination span").first).to_contain_text("0건 표시 / 총 0건")
    expect(page.locator("#library-next")).to_be_disabled()

    train_api_early = lambda r: r.url.endswith("/api/platform/plant-train") and r.request.method == "POST"

    # 3. Stale trainUnits reset on product switch (Ethylene 2-unit +50C -> Ethyl Acetate BR)
    with page.expect_response(predict):
        page.goto(base + "/?product=ethylene&model=ethane_steam_cracking_pfr", wait_until="networkidle")
    with page.expect_response(train_api_early):
        page.locator("#train-add-unit").click()
    page.locator("#unit-temp-delta").fill("50")
    page.locator("#unit-temp-delta").dispatch_event("input")
    page.locator('[data-select-product="ethyl_acetate"]').click()
    page.locator('[data-choose-env="BR"]').first.wait_for(state="visible")
    with page.expect_response(predict):
        page.locator('[data-choose-env="BR"]').first.click()
    page.wait_for_timeout(400)
    assert page.locator(".pfd-unit-card").count() == 1
    assert page.locator("#process-flowsheet .error").count() == 0

    # 4. Unit Inspector load=0 shows inline error instead of silently sending 100
    with page.expect_response(predict):
        page.goto(base + "/?product=meg&reactor=PFR", wait_until="networkidle")
    with page.expect_response(train_api_early):
        page.locator("#train-add-unit").click()
    page.locator("#unit-load-pct").fill("0")
    page.locator("#unit-load-pct").dispatch_event("input")
    page.locator("#unit-apply-run-btn").click()
    expect(page.locator("#process-flowsheet .error")).to_be_visible()
    page.locator('[data-train-preset="single"]').click()

    # 5. Ctrl+K Command Palette while busy never traps modal and never fires concurrent predict
    #    & Library Load Case during busy never shows contradictory green notice
    # Wait for any single-unit preset refresh, then keep the study pending through both actions.
    expect(page.locator("#ribbon-run-btn")).to_be_enabled()
    page.evaluate("""() => {
        const orig = window.fetch.bind(window);
        window.__origFetch = orig;
        window.fetch = (input, init) => {
            const url = typeof input === 'string' ? input : input.url;
            if (url.includes('/api/platform/case-study')) {
                return new Promise(resolve => {
                    window.__releaseStudy = () => resolve(orig(input, init));
                });
            }
            return orig(input, init);
        };
    }""")
    concurrent_preds = []
    page.on("request", lambda r: concurrent_preds.append(r.url) if "/api/platform/predict" in r.url else None)
    page.locator("#case-study-form button[type=submit]").click()
    page.wait_for_function("typeof window.__releaseStudy === 'function'")
    expect(page.locator("#ribbon-run-btn")).to_be_disabled()
    page.locator("#open-palette-btn").click()
    page.locator("#cmd-backdrop input").first.fill("암모니아")
    page.locator('[data-cmd-id="product:ammonia"]').click()
    expect(page.locator("#cmd-backdrop")).to_have_count(0)
    page.locator("#open-palette-btn").click()
    page.locator('[data-cmd-id="action:run"]').click()
    expect(page.locator("#cmd-backdrop")).to_have_count(0)
    assert not concurrent_preds, f"Ctrl+K action:run fired concurrent predict: {concurrent_preds}"

    load_btn = page.locator("[data-library-load]").first
    if load_btn.count():
        load_btn.click()
        expect(page.locator(".library-notice")).to_have_count(0)
        expect(page.locator(".error").first).to_be_visible()
    with page.expect_response(base + "/api/platform/case-study") as study:
        page.evaluate("window.__releaseStudy()")
    assert study.value.ok, study.value.status
    expect(page.locator("#ribbon-run-btn")).to_be_enabled()

    # 6. refreshLibrary() in-flight race never reverts auto_train toggle
    page.evaluate("""() => {
        const orig = window.__origFetch || window.fetch.bind(window);
        window.__origFetch = orig;
        window.__delayGet = true;
        window.fetch = (input, init) => {
            const url = typeof input === 'string' ? input : input.url;
            const method = (init && init.method) || 'GET';
            if (window.__delayGet && method === 'GET' && url.includes('/api/learning/status')) {
                window.__delayGet = false;
                return orig(input, init).then(resp => new Promise(res => setTimeout(() => res(resp), 1200)));
            }
            return orig(input, init);
        };
    }""")
    page.locator("#library-refresh").click()
    page.wait_for_timeout(100)
    was_checked = page.locator("#library-auto-train").is_checked()
    page.locator("#library-auto-train").click()
    page.wait_for_timeout(1600)
    assert page.locator("#library-auto-train").is_checked() != was_checked, "Stale refreshLibrary reverted auto_train!"

    # 7. Step 3 workbench visibly displays launcherError on navigation failure
    page.route("**/api/platform/products/ammonia/environments", lambda route: route.fulfill(
        status=500, content_type="application/json", body=json.dumps({"detail": "Simulated workbench nav 500"}),
    ))
    page.locator('[data-select-product="ammonia"]').click()
    expect(page.locator(".error", has_text="Simulated workbench nav 500")).to_be_visible()
    page.unroute("**/api/platform/products/ammonia/environments")

    # 8. Prompt console literature training does not render a broken sweep table
    page.route("**/api/platform/prompt", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({
            "intent": "import_literature_and_train",
            "prompt": "공개 논문 데이터 불러와서 학습해줘",
            "reply_ko": "테스트 문헌 학습 완료",
            "actions_taken": ["import_and_train_literature_dataset(product_id=all)"],
            "data": {"results": [{"product_id": "meg", "model_id": "meg_hydration_pfr", "decision": "promote"}]},
            "ui_action": None,
        }),
    ))
    page.locator("#prompt-command-input").fill("공개 논문 데이터 불러와서 학습해줘")
    page.locator("#prompt-command-input").press("Enter")
    expect(page.locator(".prompt-reply", has_text="테스트 문헌 학습 완료")).to_be_visible()
    assert page.locator(".prompt-feed table").count() == 0, "Literature train misrendered as sweep table!"
    page.unroute("**/api/platform/prompt")

    # 9. Design Spec stale-guard disables Apply on input edits AND fresh Apply syncs active tool variables after reactor_basis reversion
    with page.expect_response(predict, timeout=60000):
        page.goto(base + "/?product=ethylene&reactor=PFR", wait_until="domcontentloaded")
    page.wait_for_timeout(400)
    page.locator("#reactor_basis").select_option("fixed_geometry")
    page.locator("#ds-manip-var").select_option("coil_length_m")
    page.route("**/api/platform/design-spec", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({
            "status": "converged", "iterations": 2, "target_metric": "ethylene_yield_pct",
            "target_label": "에틸렌 수율", "target_unit": "wt%", "target_value": 33.0,
            "achieved_value": 33.0, "residual_error": 0.0, "manipulated_variable": "coil_length_m",
            "manipulated_label": "코일 길이", "manipulated_unit": "m", "solution_value": 60.0,
            "bounds_searched": {"min": 20, "max": 120},
            "achievable_range": {"min_value": 20.0, "min_at": 20, "max_value": 38.0, "max_at": 120},
            "prediction": {
                "parameters": {
                    "reactor_basis": "residence_time", "inlet_temperature_c": 600, "cot_c": 850,
                    "pressure_bar": 1.8, "pressure_drop_bar": 0.4, "steam_ratio": 0.5,
                    "residence_time_s": 0.35, "coil_length_m": 60, "feed_rate_kg_h": 1000, "tube_diameter_m": 0.09,
                }
            },
            "trace": [{"step": 1, "phase": "solution", "x_value": 60.0, "y_value": 33.0, "residual": 0.0}],
            "summary_ko": "수렴 완료",
        }),
    ))
    page.locator("#ds-target-value").fill("33")
    page.locator("#design-spec-form button[type=submit]").click()
    expect(page.locator("#ds-apply-btn")).to_be_enabled()
    # Bug #7: Editing target value from 33 -> 36 immediately disables Apply and marks INPUT MODIFIED
    page.locator("#ds-target-value").fill("36")
    expect(page.locator("#ds-apply-btn")).to_be_disabled()
    expect(page.locator("#ds-status-tag")).to_have_text("INPUT MODIFIED")
    # Restoring original target re-enables Apply cleanly
    page.locator("#ds-target-value").fill("33")
    expect(page.locator("#ds-apply-btn")).to_be_enabled()
    page.unroute("**/api/platform/design-spec")
    # Mock predict for the Apply button so we don't wait another 10s for Cantera
    page.route("**/api/platform/predict", lambda route: route.fulfill(
        status=200, content_type="application/json",
        body=json.dumps({
            "status": "completed", "product_id": "ethylene", "model_id": "naphtha_steam_cracking_pfr",
            "reactor_type": "PFR", "parameters": {"reactor_basis": "residence_time", "inlet_temperature_c": 600, "cot_c": 850, "pressure_bar": 1.8, "pressure_drop_bar": 0.4, "steam_ratio": 0.5, "residence_time_s": 0.35, "coil_length_m": 60, "feed_rate_kg_h": 1000, "tube_diameter_m": 0.09},
            "primary_metric": {"key": "ethylene_yield_pct", "label": "에틸렌 수율", "value": 33.0, "unit": "wt%"},
            "metrics": {"ethylene_yield_pct": 33.0}, "kpis": [], "balance": {"mass_balance_error_pct": 0.0, "wet_inlet_mass_kg_h": 1500, "wet_outlet_mass_kg_h": 1500},
        }),
    ))
    page.locator("#ds-apply-btn").click()
    page.wait_for_timeout(200)
    page.unroute("**/api/platform/predict")
    sent_ds_var = []
    def capture_ds(route):
        body = json.loads(route.request.post_data or "{}")
        sent_ds_var.append(body.get("manipulated_variable"))
        route.fulfill(status=200, content_type="application/json", body='{"status":"converged","iterations":1,"target_metric":"ethylene_yield_pct","target_label":"에틸렌 수율","target_unit":"wt%","target_value":33,"achieved_value":33,"residual_error":0,"manipulated_variable":"inlet_temperature_c","manipulated_label":"입구 온도","manipulated_unit":"°C","solution_value":600,"bounds_searched":{"min":500,"max":700},"achievable_range":{"min_value":30,"min_at":500,"max_value":35,"max_at":700},"trace":[],"summary_ko":"ok"}')
    page.route("**/api/platform/design-spec", capture_ds)
    page.locator("#design-spec-form button[type=submit]").click()
    page.wait_for_timeout(200)
    page.unroute("**/api/platform/design-spec")
    assert sent_ds_var and sent_ds_var[0] != "coil_length_m", f"Desynced manipulated_variable sent: {sent_ds_var}"

    # 10. English mode translates dynamic multi-chemical measurement labels with zero leftover Hangul
    with page.expect_response(predict):
        page.goto(base + "/?product=meg&reactor=PFR", wait_until="domcontentloaded")
    page.wait_for_timeout(300)
    page.locator("#quick-meas-yield").fill("83.5")
    page.locator("#quick-meas-group").fill("en_qa_group")
    with page.expect_response(lambda r: r.url.endswith("/api/platform/measurements") and r.request.method == "POST") as meas_r:
        page.locator("#quick-measurement-form button[type=submit]").click()
    assert meas_r.value.status == 200
    page.wait_for_timeout(300)
    page.locator("#open-settings-btn").click()
    page.locator("[data-pref-lang='en']").click()
    page.keyboard.press("Escape")
    page.wait_for_timeout(300)
    lib_text = page.locator(".library-table").inner_text()
    assert "Monoethylene Glycol (MEG)" in lib_text, f"Missing English MEG label: {lib_text[:300]}"
    assert "MEG Hydration PFR measured (83.50 mol%)" in lib_text, f"Corrupted English MEG label: {lib_text[:300]}"
    assert "모노Ethylene" not in lib_text and "관형" not in lib_text
    # Restore Korean default
    page.locator("#open-settings-btn").click()
    page.locator("[data-pref-lang='ko']").click()
    page.keyboard.press("Escape")
    page.wait_for_timeout(200)

    # 11. Pass-3 UI bugs #19, #20, #2, #1 on MEG PFR workbench
    train_api = lambda r: r.url.endswith("/api/platform/plant-train") and r.request.method == "POST"
    with page.expect_response(predict):
        page.goto(base + "/?product=meg&reactor=PFR", wait_until="domcontentloaded")
    page.wait_for_timeout(300)
    # Clear existing pinned scenarios first so Bug #2 check starts clean
    if page.locator("#clear-scenarios-btn").count():
        page.locator("#clear-scenarios-btn").click()
        page.wait_for_timeout(150)

    # Bug #19: Entering a quick-measurement yield then editing temperature immediately clears the draft
    page.locator("#quick-meas-yield").fill("84.0")
    expect(page.locator("#quick-meas-yield")).to_have_value("84.0")
    page.locator('[data-param="temperature_c"]').fill("140")
    expect(page.locator("#quick-meas-yield")).to_have_value("")

    # Switch to Parallel 4 units at 140°C (solves 4-unit train directly without re-running single-unit predict!)
    with page.expect_response(train_api):
        page.locator('[data-train-preset="parallel4"]').click()
    page.wait_for_timeout(300)
    expect(page.locator("#pfd-led-tag")).to_contain_text("CONVERGED")

    # Bug #2: Pinning 4-unit scenario must preserve multi-reactor capacity (~20+ kt/yr, not single-unit ~5-9 kt/yr)
    page.locator("#pin-scenario-btn").click()
    page.wait_for_timeout(250)
    pinned_raw = page.evaluate("() => JSON.parse(localStorage.getItem('flowlab_scenarios_v1') || '[]')")
    assert len(pinned_raw) >= 1, "Failed to pin 4-unit scenario"
    pinned_4u = pinned_raw[-1]
    assert pinned_4u.get("train") and pinned_4u["train"]["total_units"] == 4, pinned_4u
    assert pinned_4u["annual_kt_yr"] is not None and pinned_4u["annual_kt_yr"] > 15.0, pinned_4u
    assert abs(pinned_4u["primary_value"] - 45.42) < 0.5, pinned_4u
    expect(page.locator("#scenario-board")).to_contain_text("4기 병렬")

    # Bug #20: Changing unit status online -> standby immediately flips LED from CONVERGED to INPUT MODIFIED
    page.locator('[data-select-unit="0"]').click()
    page.locator("#unit-status-select").select_option("standby")
    expect(page.locator("#pfd-led-tag")).to_contain_text("INPUT MODIFIED")
    expect(page.locator("#pin-scenario-btn")).to_be_disabled()
    # Restore unit 0 online and re-solve train
    page.locator("#unit-status-select").select_option("online")
    with page.expect_response(train_api):
        page.locator("#train-run-btn").click()
    expect(page.locator("#pfd-led-tag")).to_contain_text("CONVERGED")

    # Bug #1: Reducing MEG Parallel 4 units down to 1 unit at 140°C must show ~45.42%, NEVER stale 84.73%
    for step_left in (3, 2):
        with page.expect_response(train_api):
            page.locator("#train-remove-unit").click()
        page.wait_for_timeout(150)
    with page.expect_response(predict):
        page.locator("#train-remove-unit").click()
    page.wait_for_timeout(300)
    expect(page.locator("#pfd-led-tag")).to_contain_text("CONVERGED")
    unit_yield_text = page.locator(".pfd-unit-yield").first.inner_text()
    assert "45.42" in unit_yield_text and "84.73" not in unit_yield_text, f"Stale yield shown after 4->1 reduction: {unit_yield_text}"
    # Bug #2 restore check: restoring the pinned 4-unit scenario brings back 4 units and solves train
    with page.expect_response(train_api):
        page.locator("[data-sc-load]").last.click()
    page.wait_for_timeout(300)
    assert page.locator(".pfd-unit-card").count() == 4, "Restoring pinned 4-unit scenario did not restore 4 units"
    expect(page.locator("#pfd-led-tag")).to_contain_text("CONVERGED")

    # 12. Pass-4 UI bugs #4, #5, #18, #19
    with page.expect_response(predict):
        page.goto(base + "/?product=meg&reactor=PFR", wait_until="domcontentloaded")
    page.wait_for_timeout(250)
    if page.locator("#clear-scenarios-btn").count():
        page.locator("#clear-scenarios-btn").click()
        page.wait_for_timeout(150)

    # Set up 4-unit parallel MEG with unit 1 ΔT = -20°C so blended yield (~74.9%) differs from single-unit (~84.73%)
    with page.expect_response(train_api):
        page.locator('[data-train-preset="parallel4"]').click()
    page.locator('[data-select-unit="1"]').click()
    page.locator("#unit-temp-delta").fill("-20")
    page.locator("#unit-temp-delta").dispatch_event("input")
    with page.expect_response(train_api) as train_resp:
        page.locator("#unit-apply-run-btn").click()
    train_json = train_resp.value.json()
    blended_y = train_json["summary"]["blended_primary_yield"]
    assert blended_y < 80.0, f"Expected multi-unit blended yield < 80%, got {blended_y}"

    # Bug #5: Quick measurement registration must be visibly warned and disabled in multi-reactor mode
    expect(page.locator("#quick-meas-multi-warn")).to_be_visible()
    expect(page.locator("#quick-meas-yield")).to_be_disabled()
    expect(page.locator("#quick-measurement-form button[type=submit]")).to_be_disabled()

    # Bug #4 (Python snippet): Multi-reactor mode must generate /api/platform/plant-train snippet
    page.locator("#toggle-python-snippet-btn").click()
    snippet_text = page.locator(".code-bridge-box pre").inner_text()
    assert "/api/platform/plant-train" in snippet_text and '"units"' in snippet_text, snippet_text[:400]

    # Bug #4 (Export JSON): #export-result must export blended multi-reactor trainResult, not single-unit result
    with page.expect_download() as dl_info:
        page.locator("#export-result").click()
    dl_path = dl_info.value.path()
    exported_json = json.loads(Path(dl_path).read_text(encoding="utf-8"))
    assert abs(exported_json["summary"]["blended_primary_yield"] - blended_y) < 1e-3, exported_json
    assert len(exported_json["units"]) == 4

    # Bug #18: Clearing a unit tag before pinning must keep all 4 units after reload
    page.locator('[data-select-unit="0"]').click()
    page.locator("#unit-tag-input").fill("")
    page.locator("#unit-tag-input").dispatch_event("input")
    page.locator("#pin-scenario-btn").click()
    page.wait_for_timeout(200)
    with page.expect_response(predict):
        page.reload(wait_until="domcontentloaded")
    page.wait_for_timeout(250)
    reloaded_sc = page.evaluate("() => JSON.parse(localStorage.getItem('flowlab_scenarios_v1') || '[]')")
    assert reloaded_sc and reloaded_sc[-1]["train"]["total_units"] == 4, reloaded_sc
    assert reloaded_sc[-1]["train"]["units"][0]["tag"] == "R-101A", reloaded_sc[-1]["train"]["units"]
    with page.expect_response(train_api) as restored_train:
        page.locator("[data-sc-load]").last.click()
    assert restored_train.value.json()["summary"]["total_units"] == 4
    assert abs(restored_train.value.json()["summary"]["blended_primary_yield"] - blended_y) < 0.05

    # Bug #19 (Case Study 2D): Editing upper bound after solve must block applying stale optimum/cells & CSV export
    with page.expect_response(predict):
        page.goto(base + "/?product=ethyl_acetate&reactor=BR", wait_until="domcontentloaded")
    page.wait_for_timeout(250)
    page.locator("#cs-values-x").fill("60, 70, 80")
    page.locator("#cs-var-y").select_option("batch_time_min")
    page.locator("#cs-values-y").fill("30, 60")
    cs_api = lambda r: r.url.endswith("/api/platform/case-study") and r.request.method == "POST"
    with page.expect_response(cs_api):
        page.locator("#case-study-form button[type=submit]").click()
    expect(page.locator("#cs-apply-opt-btn")).to_be_enabled()
    expect(page.locator("#cs-export-csv-btn")).to_be_enabled()
    before_temp = page.locator('[data-param="temperature_c"]').input_value()
    page.locator("#cs-values-x").fill("60, 65, 70")
    page.locator("#cs-values-x").dispatch_event("input")
    expect(page.locator("#cs-apply-opt-btn")).to_be_disabled()
    expect(page.locator("#cs-export-csv-btn")).to_be_disabled()
    expect(page.locator("#cs-status-tag")).to_have_text("INPUT MODIFIED")
    expect(page.locator("#cs-stale-note")).to_be_visible()
    page.locator("[data-cs-xi]").last.click()
    page.wait_for_timeout(150)
    assert page.locator('[data-param="temperature_c"]').input_value() == before_temp

    # Bug #19 (Recycle Loop): Editing purge fraction after solve must disable stale CSV export
    with page.expect_response(predict):
        page.goto(base + "/?product=ammonia&reactor=PFR", wait_until="domcontentloaded")
    page.wait_for_timeout(250)
    rc_api = lambda r: r.url.endswith("/api/platform/recycle-loop") and r.request.method == "POST"
    with page.expect_response(rc_api):
        page.locator("#recycle-loop-form button[type=submit]").click()
    expect(page.locator("#rc-export-csv-btn")).to_be_enabled()
    page.locator("#rc-purge-frac").fill("12")
    page.locator("#rc-purge-frac").dispatch_event("input")
    expect(page.locator("#rc-export-csv-btn")).to_be_disabled()
    expect(page.locator("#rc-status-tag")).to_have_text("INPUT MODIFIED")
    expect(page.locator("#rc-stale-note")).to_be_visible()


def check_train_scope_and_freshness(page, base):
    import csv
    import json

    def open_model(query):
        with page.expect_response(base + "/api/platform/predict") as response:
            page.goto(base + "/?product=" + query, wait_until="domcontentloaded")
        assert response.value.ok
        expect(page.locator("#export-result")).to_be_enabled()
        return response.value.json()

    def train(selector):
        with page.expect_response(base + "/api/platform/plant-train") as response:
            page.locator(selector).click()
        assert response.value.ok, response.value.text()
        expect(page.locator("#train-totals")).to_be_visible()
        return response.value.json()

    # Fixed-feed models return a calculated feed, even though the UI has no editable composition.
    for rt in ("PFR", "CSTR", "BR"):
        mid = "propane_dehydrogenation_" + rt.lower()
        result = open_model(f"propylene&reactor={rt}&model={mid}")
        assert result["model_id"] == mid
        for selector in ("#set-baseline", "#heading-pin-scenario", "#quick-measurement-form button[type=submit]"):
            expect(page.locator(selector)).to_be_enabled()
        page.locator("#temperature_c").fill("600")
        expect(page.locator("#export-result")).to_be_disabled()

    open_model("meg&reactor=PFR")
    train('[data-train-preset="parallel4"]')
    page.locator("#unit-temp-delta").fill("-30")
    expect(page.locator("#set-baseline")).to_be_disabled()
    expect(page.locator("#export-hmb-csv-btn")).to_be_disabled()
    parallel = train("#unit-apply-run-btn")
    summary = parallel["summary"]
    expect(page.locator("#train-totals")).to_contain_text(f"{summary['total_inlet_mass_kg_h']:,.2f}")
    page.locator("#set-baseline").click()
    with page.expect_download() as exported:
        page.locator("#export-result").click()
    saved = json.loads(exported.value.path().read_text(encoding="utf-8"))
    assert saved["comparison_baseline"]["summary"] == summary
    with page.expect_download() as exported:
        page.locator("#export-hmb-csv-btn").click()
    with exported.value.path().open(encoding="utf-8-sig", newline="") as stream:
        totals = {row[0]: row[1] for row in csv.reader(stream)}
    assert float(totals["주 생성물 생산량"]) == summary["total_primary_product_kg_h"]
    assert float(totals["전체 유입 질량"]) == summary["total_inlet_mass_kg_h"]

    before = page.request.get(base + "/api/library/summary").json()["counts"]["measured"]
    page.locator("#prompt-command-input").fill("현재 조건에서 실측 수율 75 mol% 등록해줘")
    with page.expect_response(base + "/api/platform/prompt") as prompt:
        page.locator("#prompt-command-form button[type=submit]").click()
    assert prompt.value.request.post_data_json["context"]["train_unit_count"] == 4
    assert prompt.value.status == 422
    assert page.request.get(base + "/api/library/summary").json()["counts"]["measured"] == before
    expect(page.locator("#unit-status-select")).to_be_enabled()

    page.locator("#unit-status-select").select_option("standby")
    page.locator("#unit-load-pct").fill("")
    train("#unit-apply-run-btn")
    page.locator("#heading-pin-scenario").click()
    with page.expect_response(base + "/api/platform/predict"):
        page.reload(wait_until="domcontentloaded")
    with page.expect_response(base + "/api/platform/plant-train") as response:
        page.locator("[data-sc-load]").last.click()
    restored = response.value.json()
    assert restored["summary"]["total_units"] == 4 and restored["summary"]["standby_units"] == 1
    train('[data-train-preset="series3"]')
    page.locator('[data-select-unit="2"]').click()
    page.locator("#unit-temp-delta").fill("-30")
    series = train("#unit-apply-run-btn")
    temp = series["units"][-1]["operating_temperature_c"]
    expect(page.locator(".telemetry-strip .tel-cell").nth(1)).to_contain_text(f"{temp:.1f}°C")

    open_model("ethyl_acetate&reactor=BR")
    page.locator("#sweep-variable").select_option("temperature_c")
    page.locator("#sweep-values").fill("70,75")
    with page.expect_response(base + "/api/platform/sweep"):
        page.locator("#sweep-form button[type=submit]").click()
    expect(page.locator("#sweep-results")).to_be_visible()
    page.locator("#batch_time_min").fill("10")
    with page.expect_response(base + "/api/platform/predict"):
        page.locator("#ribbon-run-btn").click()
    expect(page.locator("#sweep-results")).to_be_hidden()
    expect(page.locator("#sweep-stale-note")).to_be_visible()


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
                    check_qa_hardening(page, base)
                    check_train_scope_and_freshness(page, base)
                    assert not errors, errors
                finally:
                    browser.close()
        finally:
            server.terminate()
            server.wait(timeout=15)
    print("브라우저 검증 통과 — 양식 입력, 실측 비교, MEG 시나리오 고정/보안, 배치 단위·압력, Ctrl+K/라이브러리/트레인/리액터 동기화")


if __name__ == "__main__":
    main()
