#!/usr/bin/env python3
"""Interactive & scriptable CLI launcher for multi-chemical yield prediction.

Supports both:
  1. Guided 3-Step Workflow:
       Step 1: Select chemical substance (10 products)
       Step 2: Select production environment (PFR / CSTR / BR / EQUILIBRIUM, recommended first)
       Step 3: Load optimal model, predict, compare against public literature benchmarks,
               apply continual self-learning calibration (when approved), and save to SQLite.
  2. Natural-Language Prompt Command Execution (`--prompt "..."` or interactive `P` / direct sentence):
       e.g. "암모니아 200bar 450도에서 수율 예측해줘"
            "MEG PFR이랑 CSTR 비교해줘"
            "초산에틸 BR 75도 60분 실측 수율 52.8 wt%와 예측값을 비교해줘. 저장하지 마"
"""
from __future__ import annotations

import argparse
import json
import math
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.compute_device import (
    resolve_active_backend,
    run_compute_benchmark,
    update_compute_settings,
)
from backend.continual_learning import (
    apply_continual_calibration,
    continual_learning_status,
    train_all_continual_models,
)
from backend.data_library import DataLibrary
from backend.learning_service import LearningService
from backend.model_selector import get_production_environments, list_products, recommend_model
from backend.naphtha_model import SimulationBudgetExceeded
from backend.process_models import get_model
from backend.prompt_executor import EXAMPLE_PROMPTS, execute_prompt
from backend.public_benchmarks import evaluate_against_benchmarks


def _print_header():
    print("=" * 78)
    print("  FLOWLAB · 다물질 화학 공정 수율 예측기 (PFR · CSTR · BR · 자연어 프롬프트 CLI)")
    print("  3단계 가이드 워크플로우 + 자연어 프롬프트 + 지속 자체 학습 + GPU/CPU 가속")
    print("=" * 78)


def _print_products(products: list[dict]):
    print("\n[1단계 · 지원 화학 물질 목록 (10종 · 24모델)]")
    for idx, p in enumerate(products, start=1):
        rec_rt = p.get("recommended_reactor", "PFR")
        rts = "/".join(f"{rt}*" if rt == rec_rt else rt for rt in p.get("reactor_types", [rec_rt]))
        print(
            f"  {idx:2d}. {p['name_ko']:20s} ({p['formula']:10s}) | 환경: {rts:18s} "
            f"| 문헌 {p.get('benchmark_count', 0)}건 | 추천: {p['recommended_model_name']}"
        )
    print("   P. 자연어 프롬프트 명령 모드 (채팅하듯 예측·비교·실측등록·재학습 실행)")
    print("   T. 지속 자체 학습 현황 보기 / 전체 모델 재학습")
    print("   G. 연산장치 (GPU · CPU) 자동 감지 및 가속 활용 ON/OFF 설정")
    print("   L. 내부 데이터 라이브러리 최근 기록 보기")
    print("   Q. 종료")


def _print_library(library: DataLibrary):
    summary = library.summary()
    counts = summary["counts"]
    print("\n[내부 데이터 라이브러리 현황]")
    print(
        f"  전체 {summary['total']}건 · 공정계산 {counts['simulation']}건 · 실측 {counts['measured']}건 · "
        f"검산 {counts['verification']}건 · 공개관측 {counts['external_observation']}건"
    )
    records = library.list_records(limit=10)
    if not records:
        print("  저장된 기록이 없습니다.")
        return
    print("  최근 10건:")
    for rec in records:
        payload = rec.get("payload") or {}
        rt = f"[{payload['reactor_type']}] " if payload.get("reactor_type") else ""
        pm = payload.get("primary_metric") or {}
        val_str = f"{pm['label']} {pm['value']:.2f} {pm.get('unit', '')}" if isinstance(pm.get("value"), (int, float)) else ""
        print(f"    - [{rec['kind']}] {rt}{rec.get('label', rec['id'][:16])} {('-> ' + val_str) if val_str else ''}")


def _print_continual_status(library: DataLibrary):
    st = continual_learning_status(library)
    print("\n[지속 자체 학습 (기존 + 신규 실측 데이터) 현황]")
    print(
        f"  누적 다물질 실측: {st['total_process_measurements']}건 | "
        f"승인·활성 보정 모델: {st['active_calibrated_models_count']}개 | "
        f"자동 학습: {'ON' if st['auto_continual_learning'] else 'OFF'}"
    )
    for m in st.get("active_models", []):
        v = m.get("validation") or {}
        print(
            f"    · {m['product_id']} ({m['model_id']}) v{m['version']} — "
            f"MAE {v.get('baseline_mae')} -> {v.get('candidate_mae')} {m['target_unit']} "
            f"(+{v.get('relative_improvement_pct')}% 개선, 조건 {m['counts']['distinct_conditions']}건/{m['counts']['independent_groups']}군)"
        )
    if not st.get("active_models"):
        print(
            f"    · 아직 승인된 보정 모델이 없습니다 "
            f"(최소 요건: 독립 조건 {st['minimum_data']['distinct_conditions']}건 · 독립 실험군 {st['minimum_data']['independent_groups']}개)."
        )


def _prompt_parameters(schema: dict) -> tuple[dict, dict | None]:
    params = dict(schema["defaults"])
    print("\n[3단계 · 운전 조건 입력 — Enter를 누르면 권장 기본값이 적용됩니다]")
    for field in schema["parameter_fields"]:
        key = field["key"]
        label = field["label"]
        unit = f" ({field['unit']})" if field.get("unit") else ""
        default = params[key]
        if field["type"] == "select" and field.get("options"):
            opts = field["options"]
            opt_text = ", ".join(f"{i+1}:{o['value']}" for i, o in enumerate(opts))
            raw = input(f"  {label} [{default}] ({opt_text}): ").strip()
            if raw:
                if raw.isdigit() and 1 <= int(raw) <= len(opts):
                    params[key] = opts[int(raw) - 1]["value"]
                else:
                    params[key] = raw
            continue

        if schema["model_id"] == "naphtha_steam_cracking_pfr":
            if key == "residence_time_s" and params.get("reactor_basis") == "fixed_geometry":
                continue
            if key == "coil_length_m" and params.get("reactor_basis") != "fixed_geometry":
                continue

        bound = schema["bounds"].get(key)
        range_str = f" [{bound['min']:g}~{bound['max']:g}]" if bound else ""
        while True:
            raw = input(f"  {label}{unit}{range_str} [기본 {default}]: ").strip()
            if not raw:
                break
            try:
                val = float(raw)
                if not math.isfinite(val):
                    print("    ! 유한한 숫자를 입력해 주세요.")
                    continue
                if bound and not (bound["min"] <= val <= bound["max"]):
                    print(f"    ! 허용 범위({bound['min']:g}~{bound['max']:g}) 안의 숫자를 입력하세요.")
                    continue
                params[key] = val
                break
            except ValueError:
                print("    ! 올바른 숫자를 입력해 주세요.")

    composition = None
    if schema.get("supports_composition") and schema.get("default_composition"):
        default_comp = dict(schema["default_composition"])
        comp_summary = ", ".join(f"{k}={v:g}%" for k, v in default_comp.items() if v > 0)
        edit = input(f"  원료 조성 [{comp_summary}] (변경하려면 y, 기본 유지 Enter): ").strip().lower()
        if edit == "y":
            comp = {}
            print("  각 성분의 건조 질량%를 입력하세요 (합계 100%):")
            for c in schema["feed_components"]:
                cid = c["id"]
                dval = default_comp.get(cid, 0.0)
                while True:
                    raw = input(f"    {c['label']} ({cid}) [{dval:g}]: ").strip()
                    if not raw:
                        comp[cid] = float(dval)
                        break
                    try:
                        val = float(raw)
                        if not math.isfinite(val) or val < 0.0 or val > 100.0:
                            print("    ! 0~100 범위의 유한한 숫자를 입력하세요.")
                            continue
                        comp[cid] = val
                        break
                    except ValueError:
                        print("    ! 올바른 숫자를 입력해 주세요.")
            composition = comp
        else:
            composition = default_comp
    return params, composition


def _print_result(result: dict):
    pm = result["primary_metric"]
    bal = result["balance"]
    rt = result.get("reactor_type", "PFR")
    print("\n" + "-" * 78)
    print(f"  예측 완료: {result['model_name']}  [반응기: {rt}]")
    print(f"  ★ 주요 결과 — {pm['label']}: {pm['value']:.2f} {pm['unit']}  ({pm.get('basis', '')})")
    le = result.get("learned_estimate") or {}
    if le.get("status") == "applied" and isinstance(le.get("calibrated_value"), (int, float)):
        print(
            f"  ★ 지속 학습 보정 추정 (v{le['version']}): {le['calibrated_value']:.2f} {le['unit']} "
            f"(물리 대비 잔차 보정 {le['residual_correction']:+.2f}, LOGO-CV MAE {le['validation']['candidate_mae']:.3f})"
        )
    print("-" * 78)
    print("  [핵심 지표]")
    for kpi in result.get("kpis", []):
        print(f"    - {kpi['title']:22s}: {kpi['value']:8.2f} {kpi.get('unit', ''):6s}  ({kpi.get('sub', '')})")
    print("\n  [주요 생성물 분포 (상위 6개)]")
    for prod in (result.get("products") or [])[:6]:
        mole = f" | {prod['mole_fraction_pct']:5.1f} mol%" if "mole_fraction_pct" in prod else ""
        print(f"    - {prod['label']:24s}: {prod['yield_pct']:7.2f} wt%{mole}")

    bc = result.get("benchmark_comparison")
    if bc and bc.get("available") and bc.get("nearest"):
        near = bc["nearest"]
        in_rng = "범위 내" if near.get("within_observed_range") is True else ("범위 외 편차" if near.get("within_observed_range") is False else "참고")
        print("\n  [공개 문헌 벤치마크 대조 & 운전 환경 일치도]")
        print(f"    · 안내: {bc['guidance']}")
        print(
            f"    · 최인접 문헌: {near['title']} ({near['reactor_type']}) | 환경 일치도 {near['environment_match_pct']:.1f}% | 판정: {in_rng}"
        )
        print(
            f"    · 예측값 {near['predicted_value']:.2f} vs 문헌 기준 {near['observed_value']:.2f} "
            f"(범위 {near['observed_range'][0]}~{near['observed_range'][1]} {near['unit']}, 편차 {near['delta_from_benchmark']:+.2f})"
        )
        print(f"    · 출처: {near['citation']}")

    in_m = bal.get("inlet_mass_kg_h", bal.get("wet_inlet_mass_kg_h", 0.0))
    out_m = bal.get("outlet_mass_kg_h", bal.get("wet_outlet_mass_kg_h", 0.0))
    print(
        f"\n  [물질수지 검증] 유입 {in_m:.1f} kg/h -> 출구 {out_m:.1f} kg/h | "
        f"오차 {bal['mass_balance_error_pct']:.2e}% | 계산시간 {result['solver']['runtime_s']:.3f}s"
    )
    if result.get("library_record_id"):
        print(f"  [내부 라이브러리 저장] ID: {result['library_record_id']}")
    print("-" * 78)


def _print_prompt_response(resp: dict):
    print("\n" + "=" * 78)
    print(f"  [프롬프트 실행 완료] intent={resp['intent']} | actions={', '.join(resp.get('actions_taken') or [])}")
    print("=" * 78)
    print(resp["reply_ko"])
    print("=" * 78)


def _looks_like_natural_prompt(text: str) -> bool:
    if len(text.split()) >= 2 and re.search(
        r"예측|계산|비교|추천|스윕|민감도|실측|등록|학습|재학습|문헌|벤치마크|라이브러리|bar|도|분|초|pfr|cstr|br|알려|보여|"
        r"\b(?:predict|compare|best reactor|recommend|literature|measured|observed|sweep|retrain)\b",
        text.lower(),
    ):
        return True
    return False


def run_single(
    library: DataLibrary,
    product_query: str,
    preference: str = "auto",
    reactor_type: str | None = None,
    model_id: str | None = None,
    param_overrides: dict | None = None,
    composition: dict | None = None,
) -> dict:
    rec = recommend_model(
        product_query,
        preference=preference,
        reactor_type=reactor_type,
        library=library,
    )
    spec = rec["product"]
    chosen = rec["recommended"]
    if model_id:
        match = next((c for c in rec["candidates"] if c["model_id"] == model_id), None)
        if match is None:
            raise ValueError(f"모델 '{model_id}'은(는) '{spec['name_ko']}' 후보 목록에 없습니다.")
        chosen = match
    model = get_model(chosen["model_id"])
    params = {**chosen["schema"]["defaults"], **(param_overrides or {})}
    result = model.predict(params, composition, product_id=spec["id"])
    result["benchmark_comparison"] = evaluate_against_benchmarks(result)
    if chosen["model_id"] != "naphtha_steam_cracking_pfr":
        result["learned_estimate"] = apply_continual_calibration(library, result)
    record = library.save_process_simulation(
        result,
        label=f"{spec['name_ko']} · {model.short_name}",
        source="cli_prediction",
    )
    result["library_record_id"] = record["id"]
    result["recommendation"] = {
        "selected_model_id": chosen["model_id"],
        "reactor_type": chosen["reactor_type"],
        "score": chosen["score"],
        "selection_summary": rec["selection_summary"],
    }
    return result


def interactive_prompt_mode(service: LearningService):
    print("\n[자연어 프롬프트 대화형 명령 모드 — 'back' 또는 'q' 입력 시 메인 메뉴로 복귀]")
    print("  예시:")
    for ex in EXAMPLE_PROMPTS[:4]:
        print(f"    · {ex['prompt']}")
    ctx: dict = {}
    while True:
        try:
            cmd = input("\nFLOWLAB 프롬프트 > ").strip()
        except (EOFError, KeyboardInterrupt):
            return
        if not cmd:
            continue
        if cmd.lower() in ("back", "b", "q", "quit", "exit", "복귀"):
            return
        try:
            resp = execute_prompt(cmd, service=service, context=ctx or None)
            _print_prompt_response(resp)
            u = resp.get("understood") or {}
            if u.get("product_id") and u["product_id"] != "all":
                ctx["product_id"] = u["product_id"]
            if u.get("reactor_type"):
                ctx["reactor_type"] = u["reactor_type"]
        except Exception as exc:
            print(f"\n! 프롬프트 오류: {exc}")


def _print_compute_status(library: DataLibrary, *, force_refresh: bool = True):
    st = resolve_active_backend(library, force_refresh=force_refresh)
    hw = st["hardware"]
    print("\n[연산장치 (GPU · CPU) 자동 감지 및 가속 현황]")
    print(f"  활성 백엔드: {st['active_label']}")
    print(f"  CPU: {hw['cpu']['name']} ({hw['cpu']['logical_cores']}스레드)")
    if hw["gpus"]:
        for g in hw["gpus"]:
            vram = f"{g['vram_total_mb']} MB" if g.get("vram_total_mb") else "?"
            print(f"  GPU: {g['name']} ({g['id']}, VRAM {vram}, Compute Cap {g.get('compute_capability')}, ready={g.get('compute_ready')})")
    else:
        print("  GPU: 현재 PC에서 감지된 전용 GPU 없음 (CPU 모드)")
    print(f"  안내: {st['status_note']}")
    return st


def interactive_loop(service: LearningService):
    library = service.library
    _print_header()
    while True:
        products = list_products(library=library)
        _print_products(products)
        try:
            choice = input("\n[1단계] 예측할 물질(번호/물질명) 또는 자연어 명령을 바로 입력하세요 (P/T/G/L/Q): ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n종료합니다.")
            return
        if not choice:
            continue
        if choice.lower() in ("q", "quit", "exit", "종료"):
            print("프로그램을 종료합니다.")
            return
        if choice.lower() in ("l", "lib", "library", "라이브러리"):
            _print_library(library)
            continue
        if choice.lower() in ("p", "prompt", "프롬프트"):
            interactive_prompt_mode(service)
            continue
        if choice.lower() in ("g", "gpu", "compute", "연산장치"):
            st = _print_compute_status(library, force_refresh=True)
            cur_on = st["settings"]["gpu_enabled"]
            try:
                ans = input(f"  1: GPU 가속 토글 (현재 {'ON' if cur_on else 'OFF'}) | 2: 속도 벤치마크 | Enter: 돌아가기 > ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n종료합니다.")
                return
            if ans == "1":
                update_compute_settings(library, {"gpu_enabled": not cur_on, "mode": "auto" if not cur_on else "cpu"})
                _print_compute_status(library, force_refresh=False)
            elif ans == "2":
                bench = run_compute_benchmark(library)
                print(f"  ▶ {bench['summary_ko']}")
            continue
        if choice.lower() in ("t", "train", "학습"):
            _print_continual_status(library)
            try:
                do_train = input("  1: 기존 실측 전체 재학습 | 2: 검증된 공개 논문 데이터 불러와 지속 학습 | 3: 논문 정확도 테스트 결과 | Enter: 돌아가기 > ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n종료합니다.")
                return
            if do_train == "1":
                res = train_all_continual_models(library)
                print(f"  ▶ 재학습 완료: 검사 {res['updated_pairs']}개 모델, 신규 승인 {res['promoted_count']}개")
                for r in res["results"]:
                    print(f"    - {r['product_id']}/{r['model_id']}: {r['message']}")
            elif do_train == "2":
                from backend.literature_training import import_and_train_literature_dataset
                res = import_and_train_literature_dataset(library)
                print(f"  ▶ {res['message']}")
            elif do_train == "3":
                from backend.literature_training import load_literature_accuracy_report
                rep = load_literature_accuracy_report(recompute_if_missing=True)
                for ev in rep.get("evaluations") or []:
                    tag = "승인" if ev.get("promoted") else "물리기준 유지"
                    print(
                        f"    - [{tag}] {ev['product_name_ko']} ({ev['model_short_name']}): "
                        f"물리 MAE {ev['baseline_mae']:.2f} → 보정 LOGO-CV MAE {ev['calibrated_logo_cv_mae']:.2f} {ev['unit']} "
                        f"({ev['relative_improvement_pct']:+.1f}%)"
                    )
            continue

        # Direct natural-language sentence execution right from the main prompt!
        if _looks_like_natural_prompt(choice):
            try:
                resp = execute_prompt(choice, service=service)
                _print_prompt_response(resp)
            except Exception as exc:
                print(f"\n! 프롬프트 실행 오류: {exc}")
            continue

        query = products[int(choice) - 1]["id"] if choice.isdigit() and 1 <= int(choice) <= len(products) else choice

        # Step 2: Production Environment Selection (recommended first)
        try:
            env_catalog = get_production_environments(query, library=library)
        except ValueError as exc:
            print(f"\n! {exc}")
            continue

        spec = env_catalog["product"]
        envs = env_catalog["environments"]
        print(f"\n[2단계 · '{spec['name_ko']} ({spec['formula']})' 생산 환경 선택 — 추천 환경 우선 제시]")
        print(f">>> {env_catalog['recommendation_summary']}\n")
        for idx, env in enumerate(envs, start=1):
            badge = " [★ 1순위 추천]" if env["is_recommended"] else ""
            print(f"  {idx}. [{env['reactor_type']}] {env['name_ko']}{badge}")
            print(f"     지배식: {env['equation_form']}")
            print(f"     선정근거: {env['why_choose']}")
            if env.get("tradeoffs"):
                print(f"     트레이드오프: {env['tradeoffs']}")
            print(
                f"     연동 최적모델: {env['best_model_name']} ({env['best_score']:.1f}점) | "
                f"공개 문헌 벤치마크: {env['benchmark_count']}건"
            )
            for b in env.get("public_benchmarks", [])[:2]:
                print(f"       · 문헌: {b['title']} ({b['observed_label']} {b['observed_value']} {b['unit']})")

        try:
            env_pick = input("\n[2단계] 생산 환경 선택 (번호 또는 PFR/CSTR/BR/EQUILIBRIUM) [Enter=1번 추천]: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\n종료합니다.")
            return

        if not env_pick:
            chosen_env = envs[0]
        elif env_pick.isdigit() and 1 <= int(env_pick) <= len(envs):
            chosen_env = envs[int(env_pick) - 1]
        else:
            upper_pick = env_pick.upper()
            match_env = next((e for e in envs if e["reactor_type"] == upper_pick), None)
            if match_env is None:
                print(f"! '{env_pick}'은(는) 이 물질의 지원 환경이 아니므로 1순위 추천({envs[0]['reactor_type']})을 사용합니다.")
                chosen_env = envs[0]
            else:
                chosen_env = match_env

        # Step 3: Optimal Model inside the selected environment
        rec = recommend_model(spec["id"], reactor_type=chosen_env["reactor_type"], library=library)
        print(f"\n>>> {rec['selection_summary']}")
        for idx, cand in enumerate(rec["candidates"], start=1):
            tag = " [최적 추천]" if idx == 1 else ""
            bd = cand["score_breakdown"]
            print(f"  {idx}. {cand['name']}{tag} — 적합도 {cand['score']:.1f}/100")
            print(
                f"     점수: 물질 {bd['product_specificity']:.0f} + 물리 {bd['physics_fidelity']:.0f} "
                f"+ 환경 {bd['environment_fit']:.0f} + 공개문헌 {bd['public_benchmark_evidence']:.1f} "
                f"+ 라이브러리 {bd['library_evidence']:.1f}"
            )
            for reason in cand["reasons"]:
                print(f"     · {reason}")

        if len(rec["candidates"]) > 1:
            try:
                model_pick = input("\n사용할 모델 번호 [Enter=1번 최적 모델]: ").strip()
            except (EOFError, KeyboardInterrupt):
                print("\n종료합니다.")
                return
            chosen = rec["candidates"][int(model_pick) - 1] if model_pick.isdigit() and 1 <= int(model_pick) <= len(rec["candidates"]) else rec["recommended"]
        else:
            chosen = rec["recommended"]

        print(f"\n로드된 모델: {chosen['name']} ({chosen['reactor_type']})")
        print(f"적용 반응식: {chosen['equation_summary']}")

        try:
            params, comp = _prompt_parameters(chosen["schema"])
        except (EOFError, KeyboardInterrupt):
            print("\n종료합니다.")
            return
        print("\n계산을 실행하고 공개 문헌 대조 및 내부 데이터 라이브러리 저장 중...")
        try:
            result = run_single(
                library,
                spec["id"],
                reactor_type=chosen["reactor_type"],
                model_id=chosen["model_id"],
                param_overrides=params,
                composition=comp,
            )
            _print_result(result)
        except Exception as exc:
            print(f"\n! 계산 오류: {exc}")

        try:
            again = input("\n다른 물질 또는 생산 환경으로 계속 예측할까요? (Y/n): ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            print("\n종료합니다.")
            return
        if again == "n":
            print("종료합니다.")
            return


def _parse_param_override(item: str) -> tuple[str, float | str]:
    if "=" not in item:
        raise ValueError(f"--param 형식은 key=value여야 합니다: {item}")
    key, raw = item.split("=", 1)
    key = key.strip()
    raw = raw.strip()
    if not key or not raw:
        raise ValueError(f"--param 형식은 key=value여야 합니다: {item}")
    try:
        val = float(raw)
        if not math.isfinite(val):
            raise ValueError(f"--param '{key}' 값은 유한한 숫자여야 합니다: {raw}")
        return key, val
    except ValueError as exc:
        if "유한한 숫자" in str(exc):
            raise
        return key, raw


def _emit_cli_error(exc: Exception, *, as_json: bool) -> int:
    if as_json:
        print(json.dumps({"error": str(exc), "error_type": type(exc).__name__}, ensure_ascii=False, indent=2))
    else:
        print(f"오류: {exc}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="FLOWLAB 다물질 화학 공정 수율 예측 CLI (PFR/CSTR/BR · 자연어 프롬프트 · 지속학습 · GPU/CPU)")
    parser.add_argument("--list", action="store_true", help="지원 화학 물질과 추천 생산 환경/모델 목록 출력")
    parser.add_argument("--compute", action="store_true", help="GPU/CPU 연산장치 자동 감지 및 가속 현황 출력")
    parser.add_argument("--eval-literature", action="store_true", help="검증된 공개 논문 실측 데이터 LOGO-CV 정확도 테스트 결과 출력")
    parser.add_argument("--import-literature", action="store_true", help="검증된 공개 논문 실측 데이터를 라이브러리에 적재하고 지속 학습 실행")
    parser.add_argument("--prompt", "-c", type=str, help="자연어 프롬프트 명령 즉시 실행 (예: 'MEG PFR이랑 CSTR 비교해줘')")
    parser.add_argument("--product", "-p", type=str, help="예측할 화학 물질 (예: 초산에틸, MEG, 암모니아, 메탄올, 프로필렌, 에틸렌)")
    parser.add_argument("--reactor", "-r", type=str, help="생산 환경 / 반응기 유형 (PFR, CSTR, BR, EQUILIBRIUM)")
    parser.add_argument("--preference", type=str, default="auto", choices=["auto", "kinetics", "equilibrium", "naphtha", "gas_feed"])
    parser.add_argument("--model", "-m", type=str, help="수동으로 지정할 모델 ID")
    parser.add_argument("--param", action="append", default=[], help="운전 조건 지정 (예: --param temperature_c=75)")
    parser.add_argument("--json", action="store_true", dest="as_json", help="JSON 형식으로 결과 출력")
    parser.add_argument("--data-dir", type=str, help="내부 데이터 라이브러리 저장 경로")
    args = parser.parse_args(argv)

    service = LearningService(data_dir=args.data_dir)
    library = service.library
    try:
        if args.eval_literature:
            from backend.literature_training import load_literature_accuracy_report
            rep = load_literature_accuracy_report(recompute_if_missing=True)
            if args.as_json:
                print(json.dumps(rep, ensure_ascii=False, indent=2))
            else:
                _print_header()
                s = rep.get("summary") or {}
                print(f"\n[검증된 공개 논문 LOGO-CV 정확도 리포트] 총 {s.get('total_experimental_rows')}건 · {s.get('unique_literature_sources')}편")
                for ev in rep.get("evaluations") or []:
                    tag = "승인" if ev.get("promoted") else "물리기준 유지"
                    cov = (
                        f", 도메인 내 {ev['cv_in_domain_samples']}/{ev['cv_total_samples']}건·{ev['cv_in_domain_groups']}군"
                        if ev.get("cv_in_domain_samples") is not None and ev.get("cv_total_samples") is not None
                        else ""
                    )
                    print(
                        f"  - [{tag}] {ev['product_name_ko']} ({ev['model_short_name']}): "
                        f"물리 MAE {ev['baseline_mae']:.2f} → 보정 LOGO-CV MAE {ev['calibrated_logo_cv_mae']:.2f} {ev['unit']} "
                        f"({ev['relative_improvement_pct']:+.1f}%{cov})"
                    )
            return 0

        if args.import_literature:
            from backend.literature_training import import_and_train_literature_dataset
            res = import_and_train_literature_dataset(library, product_id=args.product, model_id=args.model)
            if args.as_json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                _print_header()
                print(f"\n▶ {res['message']}")
            return 0

        if args.compute:
            st = resolve_active_backend(library, force_refresh=True)
            if args.as_json:
                print(json.dumps(st, ensure_ascii=False, indent=2))
            else:
                _print_header()
                _print_compute_status(library, force_refresh=False)
            return 0

        if args.list:
            products = list_products(library=library)
            if args.as_json:
                print(json.dumps(products, ensure_ascii=False, indent=2))
            else:
                _print_header()
                _print_products(products)
            return 0

        if args.prompt is not None:
            resp = execute_prompt(args.prompt, service=service)
            if args.as_json:
                print(json.dumps(resp, ensure_ascii=False, indent=2, allow_nan=False))
            else:
                _print_header()
                _print_prompt_response(resp)
            return 0

        if args.product is not None:
            overrides = dict(_parse_param_override(item) for item in args.param)
            result = run_single(
                library,
                args.product,
                preference=args.preference,
                reactor_type=args.reactor,
                model_id=args.model,
                param_overrides=overrides,
            )
            if args.as_json:
                print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
            else:
                _print_header()
                print(f"\n>>> {result['recommendation']['selection_summary']}")
                _print_result(result)
            return 0

        interactive_loop(service)
        return 0
    except (ValueError, KeyError, RuntimeError, SimulationBudgetExceeded) as exc:
        return _emit_cli_error(exc, as_json=args.as_json)
    finally:
        service.shutdown(wait=False)


if __name__ == "__main__":
    raise SystemExit(main())
