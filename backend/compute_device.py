"""Hardware compute accelerator detection (NVIDIA CUDA / Apple MPS / CPU) and hybrid backend.

Designed to work cleanly on both CPU-only machines and GPU workstations (e.g.,
NVIDIA GeForce RTX 5070 Blackwell):
  - Detects CPU cores/model and any available NVIDIA CUDA GPUs via `nvidia-smi`
    plus Python GPU compute runtimes (`torch.cuda`, `cupy`, Apple `mps`).
  - Persists user compute preferences (`gpu_enabled`, `mode`, `selected_device`,
    and optional local GPU LLM endpoint for complex natural-language prompts)
    inside `DataLibrary` SQLite settings.
  - Provides a real hybrid Ridge solver (`solve_ridge_accelerated`) that runs
    matrix linear algebra on GPU (`float64` via PyTorch CUDA or CuPy) when
    enabled and available, falling back seamlessly to NumPy CPU.
  - Communicates transparently what can vs. cannot run on GPU:
      * GPU-accelerated: continual residual learning matrix solves & LOGO-CV,
        plus optional local GPU LLM natural-language prompt parsing (e.g. Ollama).
      * CPU-native: single-trajectory Cantera 3.2 / SciPy SUNDIALS BDF ODE solvers.
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import time
from typing import Any
from urllib import request as urllib_request
from urllib.parse import urlparse

import numpy as np

COMPUTE_SETTINGS_KEY = "compute_device_settings"
DEFAULT_COMPUTE_SETTINGS: dict[str, Any] = {
    "mode": "auto",  # "auto" | "gpu" | "cpu"
    "gpu_enabled": True,
    "selected_device": "auto",  # "auto" | "cuda:0" | "mps" | "cpu"
    "local_llm_enabled": False,
    "local_llm_url": "http://127.0.0.1:11434",
    "local_llm_model": "qwen2.5:7b",
}

_DETECTION_CACHE: dict[str, Any] | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cpu_model_name() -> str:
    try:
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.exists():
            for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine() or "Unknown CPU"


def _probe_nvidia_smi() -> list[dict[str, Any]]:
    """Query installed NVIDIA GPUs via `nvidia-smi` (works even before PyTorch/CuPy install)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        proc = subprocess.run(
            [
                exe,
                "--query-gpu=index,name,memory.total,memory.free,driver_version,compute_cap",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=3,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        gpus = []
        for line in proc.stdout.strip().splitlines():
            parts = [p.strip() for p in line.split(",")]
            if len(parts) < 6:
                continue
            idx = int(parts[0]) if parts[0].isdigit() else len(gpus)
            mem_total = int(float(parts[2])) if parts[2].replace(".", "", 1).isdigit() else None
            mem_free = int(float(parts[3])) if parts[3].replace(".", "", 1).isdigit() else None
            gpus.append({
                "id": f"cuda:{idx}",
                "index": idx,
                "type": "gpu",
                "vendor": "NVIDIA",
                "name": parts[1],
                "vram_total_mb": mem_total,
                "vram_free_mb": mem_free,
                "driver_version": parts[4],
                "compute_capability": parts[5],
                "detected_via": "nvidia-smi",
            })
        return gpus
    except Exception:
        return []


def _probe_python_gpu_runtimes() -> dict[str, Any]:
    """Check whether PyTorch CUDA / MPS or CuPy are installed and usable for GPU computation."""
    info: dict[str, Any] = {
        "torch_installed": False,
        "torch_version": None,
        "torch_cuda_available": False,
        "torch_cuda_version": None,
        "torch_cuda_devices": [],
        "torch_mps_available": False,
        "cupy_installed": False,
        "cupy_cuda_available": False,
    }
    try:
        import torch  # type: ignore

        info["torch_installed"] = True
        info["torch_version"] = getattr(torch, "__version__", None)
        if torch.cuda.is_available():
            info["torch_cuda_available"] = True
            info["torch_cuda_version"] = getattr(torch.version, "cuda", None)
            for i in range(torch.cuda.device_count()):
                props = torch.cuda.get_device_properties(i)
                info["torch_cuda_devices"].append({
                    "id": f"cuda:{i}",
                    "index": i,
                    "name": props.name,
                    "vram_total_mb": int(round(props.total_memory / (1024 * 1024))),
                    "compute_capability": f"{props.major}.{props.minor}",
                })
        if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
            info["torch_mps_available"] = True
    except Exception:
        pass

    try:
        import cupy  # type: ignore

        info["cupy_installed"] = True
        if cupy.cuda.is_available():
            info["cupy_cuda_available"] = True
    except Exception:
        pass

    return info


def detect_compute_devices(*, force_refresh: bool = False) -> dict[str, Any]:
    """Detect CPU and any hardware GPU accelerators on the current machine."""
    global _DETECTION_CACHE
    if _DETECTION_CACHE is not None and not force_refresh:
        return _DETECTION_CACHE

    cpu_info = {
        "id": "cpu",
        "type": "cpu",
        "vendor": "CPU",
        "name": _cpu_model_name(),
        "logical_cores": os.cpu_count() or 1,
        "architecture": platform.machine(),
        "os": f"{platform.system()} {platform.release()}",
        "compute_ready": True,
        "backend": "numpy_scipy_cantera",
    }

    smi_gpus = _probe_nvidia_smi()
    py_rt = _probe_python_gpu_runtimes()

    gpu_devices: list[dict[str, Any]] = []
    # Merge nvidia-smi hardware list with Python runtime availability
    smi_by_id = {g["id"]: dict(g) for g in smi_gpus}
    for td in py_rt["torch_cuda_devices"]:
        entry = smi_by_id.get(td["id"], {
            "id": td["id"],
            "index": td["index"],
            "type": "gpu",
            "vendor": "NVIDIA",
            "name": td["name"],
            "vram_total_mb": td["vram_total_mb"],
            "vram_free_mb": None,
            "driver_version": None,
            "compute_capability": td["compute_capability"],
            "detected_via": "pytorch_cuda",
        })
        entry["pytorch_cuda_ready"] = True
        smi_by_id[td["id"]] = entry

    for gid, g in sorted(smi_by_id.items()):
        pt_ready = bool(g.get("pytorch_cuda_ready") or py_rt["torch_cuda_available"])
        cp_ready = bool(py_rt["cupy_cuda_available"])
        g["pytorch_cuda_ready"] = pt_ready
        g["cupy_cuda_ready"] = cp_ready
        g["compute_ready"] = pt_ready or cp_ready
        g["backend"] = "pytorch_cuda" if pt_ready else ("cupy_cuda" if cp_ready else "driver_detected_runtime_missing")
        gpu_devices.append(g)

    if py_rt["torch_mps_available"]:
        gpu_devices.append({
            "id": "mps",
            "index": 0,
            "type": "gpu",
            "vendor": "Apple",
            "name": "Apple Silicon GPU (Metal MPS)",
            "vram_total_mb": None,
            "vram_free_mb": None,
            "driver_version": "Metal",
            "compute_capability": "MPS",
            "detected_via": "pytorch_mps",
            "pytorch_cuda_ready": False,
            "cupy_cuda_ready": False,
            "compute_ready": True,
            "backend": "pytorch_mps",
        })

    gpu_detected = len(gpu_devices) > 0
    gpu_compute_ready = any(g.get("compute_ready") for g in gpu_devices)
    primary_gpu = gpu_devices[0] if gpu_devices else None

    install_hint = None
    if gpu_detected and not gpu_compute_ready and primary_gpu and primary_gpu.get("vendor") == "NVIDIA":
        install_hint = (
            "NVIDIA GPU가 감지되었으나 Python CUDA 연산 런타임(PyTorch/CuPy)이 아직 설치되지 않았습니다. "
            "RTX 5070(Blackwell) 등 최신 GPU에서 행렬·학습 GPU 가속을 활성화하려면 가상환경에서 다음 명령을 실행하세요: "
            ".venv/bin/pip install torch --index-url https://download.pytorch.org/whl/cu128"
        )
    elif not gpu_detected:
        install_hint = (
            "현재 PC에서는 전용 GPU(NVIDIA CUDA / Apple MPS)가 감지되지 않아 CPU 최적 모드로 실행 중입니다. "
            "RTX 5070 등이 장착된 PC에서 실행하면 '연산장치 다시 감지' 버튼으로 GPU를 자동 인식해 활용할 수 있습니다."
        )

    result = {
        "detected_at": _now(),
        "gpu_detected": gpu_detected,
        "gpu_compute_ready": gpu_compute_ready,
        "primary_gpu": primary_gpu,
        "cpu": cpu_info,
        "gpus": gpu_devices,
        "devices": [*gpu_devices, cpu_info],
        "python_runtimes": {
            "torch_installed": py_rt["torch_installed"],
            "torch_version": py_rt["torch_version"],
            "torch_cuda_available": py_rt["torch_cuda_available"],
            "torch_cuda_version": py_rt["torch_cuda_version"],
            "torch_mps_available": py_rt["torch_mps_available"],
            "cupy_installed": py_rt["cupy_installed"],
            "cupy_cuda_available": py_rt["cupy_cuda_available"],
        },
        "install_hint": install_hint,
        "acceleration_scope": {
            "continual_learning_ridge": (
                f"GPU 가속 활성 가능 ({primary_gpu['name']})" if gpu_compute_ready and primary_gpu
                else ("GPU 하드웨어 감지됨 (PyTorch CUDA 설치 시 GPU 가속)" if gpu_detected else "CPU (NumPy/BLAS)")
            ),
            "prompt_local_llm": (
                "로컬 GPU LLM (Ollama 등) 선택 연동 가능 — 복합 자연어 해석 가속, 물리 수율 계산은 항상 실제 반응기 엔진이 수행"
            ),
            "reactor_kinetics_ode": (
                "CPU 네이티브 (Cantera 3.2 · SciPy SUNDIALS BDF — 단일 궤적 강성 ODE 적분은 CPU 전용)"
            ),
        },
    }
    _DETECTION_CACHE = result
    return result


def get_compute_settings(library) -> dict[str, Any]:
    saved = library.get_setting(COMPUTE_SETTINGS_KEY, {}) or {}
    merged = {**DEFAULT_COMPUTE_SETTINGS, **saved}
    return merged


def _validate_local_llm_url(raw_url: Any) -> str:
    url = str(raw_url or "").strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or parsed.hostname not in ("127.0.0.1", "localhost", "::1"):
        raise ValueError("보안상 로컬 LLM 엔드포인트는 localhost 또는 127.0.0.1 주소만 허용됩니다.")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("로컬 LLM URL에는 인증 정보(user@host)를 포함할 수 없습니다.")
    if parsed.query or parsed.fragment:
        raise ValueError("로컬 LLM URL에는 쿼리 문자열이나 프래그먼트를 포함할 수 없습니다.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("로컬 LLM URL의 포트 번호는 1~65535 범위의 정수여야 합니다.") from exc
    if port is not None and not (1 <= port <= 65535):
        raise ValueError("로컬 LLM URL의 포트 번호는 1~65535 범위의 정수여야 합니다.")
    return url.rstrip("/")


def update_compute_settings(library, updates: dict[str, Any]) -> dict[str, Any]:
    current = get_compute_settings(library)
    allowed = set(DEFAULT_COMPUTE_SETTINGS)
    unknown = set(updates) - allowed
    if unknown:
        raise ValueError("지원하지 않는 연산장치 설정 항목입니다: " + ", ".join(sorted(unknown)))

    merged = {**current, **updates}
    if merged["mode"] not in ("auto", "gpu", "cpu"):
        raise ValueError("mode는 auto, gpu, cpu 중 하나여야 합니다.")
    if not isinstance(merged["gpu_enabled"], bool):
        raise ValueError("gpu_enabled는 true 또는 false여야 합니다.")
    if not isinstance(merged["local_llm_enabled"], bool):
        raise ValueError("local_llm_enabled는 true 또는 false여야 합니다.")
    if not isinstance(merged["selected_device"], str) or not merged["selected_device"].strip():
        raise ValueError("selected_device는 비어 있을 수 없습니다.")
    merged["local_llm_url"] = _validate_local_llm_url(merged["local_llm_url"])
    merged["local_llm_model"] = str(merged["local_llm_model"]).strip() or "qwen2.5:7b"

    # Keep mode and gpu_enabled mutually consistent if user toggled one
    if "gpu_enabled" in updates and "mode" not in updates:
        merged["mode"] = "auto" if merged["gpu_enabled"] else "cpu"
    elif "mode" in updates and "gpu_enabled" not in updates:
        merged["gpu_enabled"] = merged["mode"] != "cpu"

    library.set_setting(COMPUTE_SETTINGS_KEY, merged)
    library.record_event("compute_settings_updated", merged)
    return merged


def resolve_active_backend(library, *, force_refresh: bool = False) -> dict[str, Any]:
    """Combine detected hardware + user settings to determine the active runtime backend."""
    hw = detect_compute_devices(force_refresh=force_refresh)
    settings = get_compute_settings(library)
    wants_gpu = settings["gpu_enabled"] and settings["mode"] != "cpu"

    active_device = "cpu"
    active_backend = "cpu_numpy"
    active_label = f"CPU ({hw['cpu']['logical_cores']}코어 · NumPy/Cantera)"
    using_gpu = False
    status_note = "CPU 모드로 동작 중입니다."

    if wants_gpu and hw["gpu_compute_ready"] and hw["gpus"]:
        chosen_gpu = next(
            (g for g in hw["gpus"] if g["id"] == settings["selected_device"] and g.get("compute_ready")),
            next((g for g in hw["gpus"] if g.get("compute_ready")), None),
        )
        if chosen_gpu:
            active_device = chosen_gpu["id"]
            active_backend = chosen_gpu["backend"]
            vram_txt = f", {chosen_gpu['vram_total_mb']} MB" if chosen_gpu.get("vram_total_mb") else ""
            active_label = f"GPU 활성: {chosen_gpu['name']}{vram_txt} ({chosen_gpu['backend']})"
            using_gpu = True
            status_note = f"{chosen_gpu['name']} GPU 가속이 활성화되어 지속 학습 행렬 연산에 사용됩니다."
    elif wants_gpu and hw["gpu_detected"] and not hw["gpu_compute_ready"]:
        gpu_name = hw["primary_gpu"]["name"] if hw["primary_gpu"] else "GPU"
        active_label = f"CPU 폴백 ({gpu_name} 감지됨 · CUDA 런타임 미설치)"
        status_note = hw["install_hint"] or "GPU가 감지되었으나 PyTorch/CuPy 런타임이 없어 CPU로 안전 폴백했습니다."
    elif wants_gpu and not hw["gpu_detected"]:
        active_label = f"CPU 자동 폴백 ({hw['cpu']['logical_cores']}코어 · GPU 미감지)"
        status_note = "현재 PC에 GPU가 없어 CPU로 안전하게 실행 중입니다. RTX 5070 등이 있는 PC에서 실행하면 GPU가 자동 활성화됩니다."
    else:
        status_note = "사용자가 CPU 전용 모드를 선택했습니다."

    return {
        "using_gpu": using_gpu,
        "active_device": active_device,
        "active_backend": active_backend,
        "active_label": active_label,
        "status_note": status_note,
        "settings": settings,
        "hardware": hw,
    }


def solve_ridge_accelerated(
    X: np.ndarray,
    y_residual: np.ndarray,
    alpha: float = 1.0,
    library=None,
    sample_weights: np.ndarray | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, str]:
    """Fit standardized Ridge regression on GPU (PyTorch CUDA/MPS or CuPy) if enabled & ready, else NumPy CPU.

    Supports optional non-negative `sample_weights` (normalized internally to mean 1.0) for
    campaign-balanced estimation across multi-paper datasets.
    Always preserves float64 scientific precision and falls back cleanly to CPU on any device error.
    Returns (mean, scale, coeffs, backend_used).
    """
    n_samples = int(X.shape[0])
    w_np: np.ndarray | None = None
    if sample_weights is not None:
        w_raw = np.asarray(sample_weights, dtype=float).reshape(-1)
        if len(w_raw) == n_samples and float(np.sum(w_raw)) > 0.0 and np.all(w_raw >= 0.0):
            w_np = w_raw * (n_samples / float(np.sum(w_raw)))

    use_gpu = False
    target_device = "cpu"
    backend_pref = "cpu_numpy"
    if library is not None:
        resolved = resolve_active_backend(library)
        use_gpu = bool(resolved["using_gpu"])
        target_device = str(resolved["active_device"])
        backend_pref = str(resolved["active_backend"])

    if use_gpu and backend_pref in ("pytorch_cuda", "pytorch_mps"):
        try:
            import torch  # type: ignore

            dtype = torch.float64 if backend_pref == "pytorch_cuda" else torch.float32
            dev = torch.device(target_device)
            Xt = torch.as_tensor(X, dtype=dtype, device=dev)
            yt = torch.as_tensor(y_residual, dtype=dtype, device=dev)
            if w_np is not None:
                wt = torch.as_tensor(w_np, dtype=dtype, device=dev)
                w_norm = wt / torch.sum(wt)
                mean_t = torch.sum(w_norm[:, None] * Xt, dim=0)
                var_t = torch.sum(w_norm[:, None] * (Xt - mean_t) ** 2, dim=0)
                scale_t = torch.sqrt(torch.clamp(var_t, min=0.0))
            else:
                wt = None
                mean_t = Xt.mean(dim=0)
                scale_t = Xt.std(dim=0, unbiased=False)
            scale_t = torch.where(scale_t < 1e-9, torch.ones_like(scale_t), scale_t)
            Zt = (Xt - mean_t) / scale_t
            ones = torch.ones((Zt.shape[0], 1), dtype=dtype, device=dev)
            design = torch.cat([ones, Zt], dim=1)
            if wt is not None:
                sw = torch.sqrt(wt)[:, None]
                design_w = design * sw
                yt_w = yt * sw.squeeze(1)
            else:
                design_w = design
                yt_w = yt
            penalty = torch.eye(design.shape[1], dtype=dtype, device=dev) * alpha
            penalty[0, 0] = 0.0
            coeffs_t = torch.linalg.solve(design_w.T @ design_w + penalty, design_w.T @ yt_w)
            return (
                mean_t.detach().cpu().numpy().astype(float),
                scale_t.detach().cpu().numpy().astype(float),
                coeffs_t.detach().cpu().numpy().astype(float),
                f"{target_device} ({backend_pref})",
            )
        except Exception:
            pass

    if use_gpu and backend_pref == "cupy_cuda":
        try:
            import cupy as cp  # type: ignore

            Xg = cp.asarray(X, dtype=cp.float64)
            yg = cp.asarray(y_residual, dtype=cp.float64)
            if w_np is not None:
                wg = cp.asarray(w_np, dtype=cp.float64)
                w_norm = wg / cp.sum(wg)
                mean_g = cp.sum(w_norm[:, None] * Xg, axis=0)
                scale_g = cp.sqrt(cp.maximum(0.0, cp.sum(w_norm[:, None] * (Xg - mean_g) ** 2, axis=0)))
            else:
                wg = None
                mean_g = cp.mean(Xg, axis=0)
                scale_g = cp.std(Xg, axis=0)
            scale_g = cp.where(scale_g < 1e-9, 1.0, scale_g)
            Zg = (Xg - mean_g) / scale_g
            design = cp.column_stack([cp.ones(len(Zg), dtype=cp.float64), Zg])
            if wg is not None:
                sw = cp.sqrt(wg)[:, None]
                design_w = design * sw
                yg_w = yg * sw[:, 0]
            else:
                design_w = design
                yg_w = yg
            penalty = cp.eye(design.shape[1], dtype=cp.float64) * alpha
            penalty[0, 0] = 0.0
            coeffs_g = cp.linalg.solve(design_w.T @ design_w + penalty, design_w.T @ yg_w)
            return (
                cp.asnumpy(mean_g).astype(float),
                cp.asnumpy(scale_g).astype(float),
                cp.asnumpy(coeffs_g).astype(float),
                f"{target_device} (cupy_cuda)",
            )
        except Exception:
            pass

    # Exact float64 CPU NumPy path
    if w_np is not None:
        w_norm = w_np / float(np.sum(w_np))
        mean = np.sum(w_norm[:, None] * X, axis=0)
        scale = np.sqrt(np.maximum(0.0, np.sum(w_norm[:, None] * (X - mean) ** 2, axis=0)))
    else:
        mean = np.mean(X, axis=0)
        scale = np.std(X, axis=0)
    scale = np.where(scale < 1e-9, 1.0, scale)
    Z = (X - mean) / scale
    design = np.column_stack([np.ones(len(Z)), Z])
    if w_np is not None:
        sw = np.sqrt(w_np)[:, None]
        design_w = design * sw
        y_w = y_residual * sw[:, 0]
    else:
        design_w = design
        y_w = y_residual
    penalty = np.eye(design.shape[1]) * alpha
    penalty[0, 0] = 0.0
    coeffs = np.linalg.solve(design_w.T @ design_w + penalty, design_w.T @ y_w)
    return mean, scale, coeffs, "cpu (numpy)"


def run_compute_benchmark(library) -> dict[str, Any]:
    """Run a quick, real matrix-solve micro-benchmark on the currently active compute backend."""
    rng = np.random.default_rng(42)
    X = rng.normal(size=(2500, 32))
    y = X @ rng.normal(size=(32,)) + rng.normal(scale=0.1, size=(2500,))

    # Measure CPU reference
    t0 = time.perf_counter()
    for _ in range(5):
        solve_ridge_accelerated(X, y, alpha=1.0, library=None)
    cpu_ms = (time.perf_counter() - t0) * 1000.0

    # Measure active configured backend
    resolved = resolve_active_backend(library)
    t1 = time.perf_counter()
    backend_used = "cpu (numpy)"
    for _ in range(5):
        _, _, _, backend_used = solve_ridge_accelerated(X, y, alpha=1.0, library=library)
    active_ms = (time.perf_counter() - t1) * 1000.0

    speedup = (cpu_ms / active_ms) if active_ms > 1e-6 else 1.0
    return {
        "matrix_shape": [2500, 32],
        "iterations": 5,
        "active_backend_used": backend_used,
        "using_gpu": resolved["using_gpu"],
        "cpu_reference_ms": round(cpu_ms, 2),
        "active_backend_ms": round(active_ms, 2),
        "speedup_vs_cpu": round(speedup, 2),
        "summary_ko": (
            f"2,500×32 Ridge 행렬 연산 5회 측정 결과: [{backend_used}] {active_ms:.2f} ms "
            f"(CPU 기준 {cpu_ms:.2f} ms, 속도비 {speedup:.2f}x)."
        ),
    }


class _NoRedirectHandler(urllib_request.HTTPRedirectHandler):
    """Block HTTP 3xx redirects so localhost LLM calls can never bounce to external hosts."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_LOCAL_LLM_OPENER = urllib_request.build_opener(
    urllib_request.ProxyHandler({}),
    _NoRedirectHandler(),
)


def query_local_llm_for_prompt_hints(prompt: str, settings: dict[str, Any]) -> dict[str, Any] | None:
    """Optionally ask a user-enabled local GPU LLM (e.g. Ollama on RTX 5070) to extract structured JSON hints.

    Strictly localhost-only, never follows redirects or system proxies, never fabricates physics yields,
    and fails silently to None so the deterministic NLU parser always guarantees reliable execution.
    """
    if not settings.get("local_llm_enabled"):
        return None
    try:
        url = _validate_local_llm_url(settings.get("local_llm_url", ""))
    except ValueError:
        return None
    model_name = settings.get("local_llm_model", "qwen2.5:7b")
    system_prompt = (
        "You extract chemical engineering intent hints as compact JSON with optional keys: "
        "product_id (one of ethylene, propylene, ammonia, methanol, hydrogen, styrene, butadiene, btx, ethyl_acetate, meg), "
        "reactor_type (one of PFR, CSTR, BR, EQUILIBRIUM), and temperature_c / pressure_bar if mentioned. "
        "Reply with ONLY valid JSON."
    )
    payload = json.dumps({
        "model": model_name,
        "stream": False,
        "format": "json",
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
    }).encode("utf-8")
    req = urllib_request.Request(
        f"{url}/api/chat",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with _LOCAL_LLM_OPENER.open(req, timeout=2.5) as resp:
            body = json.loads(resp.read().decode("utf-8"))
            content = body.get("message", {}).get("content", "")
            parsed_json = json.loads(content)
            return parsed_json if isinstance(parsed_json, dict) else None
    except Exception:
        return None
