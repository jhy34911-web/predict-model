#!/usr/bin/env python3
"""Real HTTP/browser checks against an isolated app process and actual kinetics."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import shutil
import subprocess
import tempfile
import time
from urllib.request import ProxyHandler, build_opener

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "artifacts"


def save_json(name, value):
    (ARTIFACTS / name).write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n")


def main():
    ARTIFACTS.mkdir(exist_ok=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    # This readiness request is only to the child process on loopback. Do not
    # send it through an inherited external HTTP egress proxy.
    local_http = build_opener(ProxyHandler({}))
    log = (ARTIFACTS / "browser-server.log").open("w")
    temporary_library = tempfile.TemporaryDirectory(prefix="naphtha-browser-library-")
    process = subprocess.Popen([str(ROOT / ".venv/bin/python"), "-m", "uvicorn", "backend.main:app",
                                "--host", "127.0.0.1", "--port", str(port)],
                               cwd=ROOT, env={**os.environ, "NAPHTHA_DATA_DIR": temporary_library.name}, stdout=log, stderr=subprocess.STDOUT)
    try:
        deadline = time.monotonic() + 30
        while True:
            if process.poll() is not None:
                raise AssertionError("Isolated server failed; inspect artifacts/browser-server.log")
            try:
                with local_http.open(base + "/api/health", timeout=1) as response:
                    assert json.load(response)["version"] == "1.0.0"
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise
                time.sleep(.1)
        with sync_playwright() as playwright:
            bundled = Path(playwright.chromium.executable_path)
            executable = str(bundled) if bundled.is_file() else shutil.which("chromium")
            if executable is None:
                raise RuntimeError("Chromium is required: install Playwright Chromium or the system chromium package.")
            browser = playwright.chromium.launch(executable_path=executable, headless=True, args=["--no-sandbox"])
            try:
                context = browser.new_context(viewport={"width": 1440, "height": 1100}, accept_downloads=True)
                page = context.new_page()
                errors, unexpected_requests = [], []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.on("console", lambda message: errors.append(message.text) if message.type == "error" else None)
                page.on("request", lambda request: unexpected_requests.append(request.url) if not request.url.startswith(base) and not request.url.startswith("data:") else None)

                def predict(action):
                    with page.expect_response(lambda response: response.url == base + "/api/cracking/predict" and response.request.method == "POST", timeout=45000) as pending:
                        action()
                    response = pending.value
                    assert response.ok, response.text()
                    result = response.json()
                    expect(page.locator("#result-status")).to_contain_text("계산 완료", timeout=10000)
                    expect(page.locator(".kpi-value").nth(0)).to_contain_text(f'{result["metrics"]["ethylene_yield_pct"]:.2f}')
                    assert result["solver"]["completed"] and abs(result["balance"]["mass_balance_error_pct"]) < 1e-4
                    return result

                initial = predict(lambda: page.goto(base, wait_until="domcontentloaded"))
                assert page.locator("#conditions-form").evaluate("form => form.checkValidity()")
                assert page.locator("#first-order-form").evaluate("form => form.checkValidity()")
                assert initial["parameters"]["cot_c"] == 850
                points = page.locator('[data-series="ethylene"]').get_attribute("points")
                assert points and len(points.split()) == len(initial["profile"]) == 61
                assert len(set(points.split())) > 10
                expect(page.locator("#experimental tbody tr")).to_have_count(3)
                expect(page.locator("#experimental")).to_contain_text("큰 과소예측")
                expect(page.locator("#data-library")).to_contain_text("보존한 PFR 계산", timeout=10000)
                initial_library = page.request.get(base + "/api/library/summary").json()
                assert initial_library["counts"]["simulation"] >= 4
                assert initial_library["counts"]["verification"] == 1
                assert initial_library["counts"]["external_observation"] == 57
                assert initial_library["training_eligible"] == 0
                assert initial["library_record_id"]
                assert initial["learned_estimate"]["status"] == "not_applicable"
                save_json("naphtha-default-scenario.json", initial)
                page.screenshot(path=str(ARTIFACTS / "naphtha-desktop.png"), full_page=True)

                page.locator("#set-baseline").click()
                page.locator("#cot_c").fill("860")
                page.locator("#cot_c").press("Tab")
                expect(page.locator("#result-status")).to_contain_text("입력이 바뀌었습니다")
                hotter = predict(lambda: page.locator('#conditions-form button[type="submit"]').click())
                assert hotter["parameters"]["cot_c"] == 860
                assert abs(hotter["metrics"]["ethylene_yield_pct"] - initial["metrics"]["ethylene_yield_pct"]) > .01
                expect(page.locator(".delta").nth(0)).to_contain_text("기준 대비")

                page.locator("#reactor_basis").select_option("fixed_geometry")
                assert page.locator("#conditions-form").evaluate("form => form.checkValidity()")
                expect(page.locator("#residence_time_s")).to_be_disabled()
                expect(page.locator("#coil_length_m")).to_be_enabled()
                fixed_lower = predict(lambda: page.locator('#conditions-form button[type="submit"]').click())
                page.locator("#feed_rate_kg_h").fill("1500")
                page.locator("#feed_rate_kg_h").press("Tab")
                fixed_higher = predict(lambda: page.locator('#conditions-form button[type="submit"]').click())
                assert fixed_higher["metrics"]["actual_residence_time_s"] < fixed_lower["metrics"]["actual_residence_time_s"]
                assert abs(fixed_higher["metrics"]["ethylene_yield_pct"] - fixed_lower["metrics"]["ethylene_yield_pct"]) > .01
                save_json("naphtha-fixed-coil-comparison.json", {"lower": fixed_lower, "higher": fixed_higher})

                page.locator("#sweep-variable").select_option("steam_ratio")
                page.locator("#sweep-values").fill("0.4,")
                sweep_requests = []
                page.on("request", lambda request: sweep_requests.append(request.url) if request.url.endswith("/api/cracking/sweep") else None)
                page.locator('#sweep-form button[type="submit"]').click()
                expect(page.locator("#sensitivity [role=alert]")).to_be_visible()
                assert sweep_requests == []
                page.locator("#sweep-values").fill("0.4,0.8")
                with page.expect_response(lambda response: response.url.endswith("/api/cracking/sweep"), timeout=65000) as pending:
                    page.locator('#sweep-form button[type="submit"]').click()
                sweep = pending.value.json()
                assert sweep["complete"] and len(sweep["results"]) == 2
                assert sweep["results"][0]["metrics"]["ethylene_yield_pct"] != sweep["results"][1]["metrics"]["ethylene_yield_pct"]
                expect(page.locator("#sensitivity tbody tr")).to_have_count(2)

                with page.expect_response(lambda response: response.url.endswith("/api/cracking/verification/first-order"), timeout=40000) as pending:
                    page.locator('#first-order-form button[type="submit"]').click()
                first = pending.value.json()
                assert first["passed"] and first["absolute_error_pp"] < 1e-6
                expect(page.locator("#first-order .first-order-value").nth(0).locator("strong")).not_to_have_text("—")
                expect(page.locator("#first-order")).to_contain_text("5.0100e+16")
                save_json("naphtha-first-order-report.json", first)

                with page.expect_download() as download:
                    page.locator("#export-result").click()
                path = download.value.path()
                exported = json.loads(Path(path).read_text())
                assert exported["parameters"]["feed_rate_kg_h"] == 1500
                assert exported["metrics"] == fixed_higher["metrics"]
                with page.expect_download() as download:
                    page.locator("#experimental-export").click()
                exported_report = json.loads(Path(download.value.path()).read_text())
                assert exported_report["matched_observations"] == 4
                assert not exported_report["plant_validated"] and not exported_report["fitting_performed"]

                # Real-data path is exercised only with an explicitly named
                # test fixture inside this server's disposable library.
                with page.expect_download() as download:
                    page.locator("#library-template").click()
                template = json.loads(Path(download.value.path()).read_text())
                assert template["records"][0]["observed_yields"]["ethylene_yield_pct"] is None
                fixture = {"parameters": {key: value for key, value in initial["parameters"].items() if key != "coil_length_m"},
                           "composition": initial["composition"],
                           "observed_yields": {"ethylene_yield_pct": 35, "propylene_yield_pct": 11},
                           "group_id": "browser-test-only", "source": "synthetic browser fixture, not real process data",
                           "observed_date": "2026-11-22", "yield_basis": "dryfeed_wt_pct",
                           "rights_confirmed": True, "use_for_training": True}
                page.locator("#library-import-file").set_input_files({"name": "test-only-observation.json", "mimeType": "application/json",
                    "buffer": json.dumps({"records": [fixture]}).encode()})
                with page.expect_response(lambda response: response.url.endswith("/api/library/import"), timeout=15000) as pending:
                    page.locator("#library-import").click()
                imported = pending.value
                assert imported.ok, imported.text()
                assert imported.json()["inserted"] == 1
                expect(page.locator("#data-library")).to_contain_text("실측 등록 완료", timeout=10000)
                expect(page.locator("#autonomous-learning")).to_contain_text("실측자료 부족")
                assert page.request.get(base + "/api/learning/models").json() == []
                page.locator("#library-auto-train").uncheck()
                expect(page.locator("#data-library")).to_contain_text("자동 재학습이 꺼졌습니다")
                assert not page.request.get(base + "/api/learning/status").json()["settings"]["auto_train"]
                with page.expect_download() as download:
                    page.locator("#library-export").click()
                backup = json.loads(Path(download.value.path()).read_text())
                assert backup["format"] == "naphtha_data_library"
                assert len([row for row in backup["records"] if row["kind"] == "measured"]) == 1
                assert len([row for row in backup["records"] if row["kind"] == "external_observation"]) == 57
                page.locator("#library-restore-file").set_input_files({"name": "test-only-backup.json", "mimeType": "application/json",
                    "buffer": json.dumps(backup).encode()})
                with page.expect_response(lambda response: response.url.endswith("/api/library/restore"), timeout=15000) as pending:
                    page.locator("#library-restore").click()
                restored = pending.value
                assert restored.ok, restored.text()
                assert restored.json()["inserted"] == 0 and not restored.json()["automatic_activation"]
                page.locator("#library-kind").select_option("simulation")
                row = page.locator(".library-table tbody tr").filter(has_text="기존 기본 조건 계산")
                expect(row).to_have_count(1)
                row.locator("[data-library-load]").click()
                expect(page.locator("#cot_c")).to_have_value("850")
                expect(page.locator("#result-status")).to_contain_text("입력이 바뀌었습니다")
                page.locator("#data-library").screenshot(path=str(ARTIFACTS / "naphtha-data-library.png"))

                # Invalid composition must preserve the last complete result.
                page.locator('[data-species="NC5H12"]').fill("11")
                page.locator('#conditions-form button[type="submit"]').click()
                expect(page.locator('[role="alert"]').first).to_contain_text("100%")
                expect(page.locator(".kpi-value").nth(0)).to_contain_text(f'{fixed_higher["metrics"]["ethylene_yield_pct"]:.2f}')
                assert not errors, errors
                assert not unexpected_requests, unexpected_requests

                mobile = context.new_page()
                mobile.set_viewport_size({"width": 390, "height": 844})
                mobile.on("pageerror", lambda error: errors.append(str(error)))
                mobile.goto(base, wait_until="domcontentloaded")
                expect(mobile.locator("#result-status")).to_contain_text("계산 완료", timeout=45000)
                assert mobile.evaluate("document.documentElement.scrollWidth <= window.innerWidth"), "390px overflow"
                mobile.screenshot(path=str(ARTIFACTS / "naphtha-mobile.png"), full_page=True)
                assert not errors, errors
                context.close()
                print("Browser passed: PFR inputs/curves/flow,sweep,firstorder,experiment,JSON,library61seedfacts,automatic run history,template,measurement import,insufficient-data gate,auto-setting,backup/restore,reuse,mobile390px; no JS errors or external requests. Fixture data stayed in disposable test database.")
            finally:
                browser.close()
    finally:
        process.terminate()
        try:
            process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
        log.close()
        temporary_library.cleanup()


if __name__ == "__main__":
    main()
