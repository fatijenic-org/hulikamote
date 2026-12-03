"""
inference/providers.py
─────────────────────
Centralized ONNX Runtime execution provider resolver (Strategy Pattern).

All InferenceSession creation in this codebase goes through `make_session()`.
Providers are probed once at import time and reused — GPU-first, CPU fallback.
"""

import os
import logging
from typing import Sequence, Optional

import onnxruntime as ort

log = logging.getLogger(__name__)

# Preload CUDA DLLs (pip-installed nvidia-*-cu12 packages on Windows aren't on PATH)
try:
    ort.preload_dlls(directory="")
except Exception as e:
    log.debug("[ORT] CUDA DLL preload skipped: %s", e)

# Pin CUDA to the discrete NVIDIA GPU (device_id=0 = RTX 3050).
# Without this, Windows power-saving policy silently routes ONNX Runtime
# to the integrated Intel iGPU even when CUDAExecutionProvider is listed.
_CUDA_PROVIDER_OPTIONS = {
    "device_id": 0,
    # Every model session has its own memory pool, and a pool may grow up to this limit. With 4 GB each, three or four sessions plus the
    # tracker's neural net filled the 6 GB card (5.9 GB in use while idle): Windows then moves GPU memory to RAM, a picture stalls for
    # seconds, or the allocation fails and the live feed stops. These models are small (12 MB), 1 GB is plenty. HK_ORT_GPU_MEM_MB changes it.
    "gpu_mem_limit": int(os.environ.get("HK_ORT_GPU_MEM_MB", "1024")) * 1024 * 1024,
    "arena_extend_strategy": "kSameAsRequested",     # grow by what is asked, not to the next power of two (which doubles the pool)
    "cudnn_conv_algo_search": "EXHAUSTIVE",
    "do_copy_in_default_stream": True,
}

# ── Provider probe (runs once at import) ─────────────────────────────────────
def _resolve_providers() -> list:
    """Return the best available provider list, GPU-first.

    CUDAExecutionProvider is passed as a (name, options) tuple to explicitly
    pin device_id=0, preventing the Intel iGPU from being selected.
    """
    available = ort.get_available_providers()

    if "CUDAExecutionProvider" in available:
        # Set env var so any torch/CUDA code also stays on the discrete GPU
        os.environ.setdefault("CUDA_VISIBLE_DEVICES", "0")
        log.info("[ORT] Pinned to discrete GPU (CUDAExecutionProvider device_id=0 — RTX 3050)")
        return [("CUDAExecutionProvider", _CUDA_PROVIDER_OPTIONS), "CPUExecutionProvider"]

    if "CoreMLExecutionProvider" in available:
        log.info("[ORT] Apple Silicon detected — using CoreMLExecutionProvider")
        return ["CoreMLExecutionProvider", "CPUExecutionProvider"]

    log.info("[ORT] No discrete GPU — falling back to CPUExecutionProvider")
    return ["CPUExecutionProvider"]


_DEFAULT_PROVIDERS: list = _resolve_providers()
_CURRENT_PROVIDERS: list = list(_DEFAULT_PROVIDERS)


def get_providers() -> list:
    """Return the currently configured provider list (read-only copy)."""
    return list(_CURRENT_PROVIDERS)


def override_providers(providers: Sequence) -> None:
    """Dependency injection hook: override providers globally (e.g. for testing or config)."""
    global _CURRENT_PROVIDERS
    _CURRENT_PROVIDERS = list(providers)
    log.info("[ORT] Provider override active: %s", _CURRENT_PROVIDERS)


def reset_providers() -> None:
    """Reset providers back to the auto-detected system default."""
    global _CURRENT_PROVIDERS
    _CURRENT_PROVIDERS = list(_DEFAULT_PROVIDERS)
    log.info("[ORT] Providers reset to auto-detected default: %s", _CURRENT_PROVIDERS)


# Half precision (fp16): tools/make_fp16.py writes "<model>.fp16.onnx" next to a model (same weights, half-size numbers). On the GPU it runs
# about 1.5-2x faster (the RTX cards' tensor cores) with boxes that differ only in the last digits. It is used only on the GPU, only when the copy
# exists; HK_FP16=0 turns it off. Measured 2026-12-03 on 36 real frames: detection 173 -> 119 ms and 416 -> 277 ms, 384 vs 383 boxes. Inputs / outputs stay float32 for the caller: _CastSession converts at the door.
FP16 = os.environ.get("HK_FP16", "1") != "0"


def _fp16_twin(model_path, providers):
    from pathlib import Path
    if not FP16 or not any((p[0] if isinstance(p, tuple) else p) == "CUDAExecutionProvider" for p in providers):
        return None
    p = Path(model_path)
    twin = p.with_name(p.stem + ".fp16.onnx")
    if p.name.endswith(".fp16.onnx") or not twin.exists() or twin.stat().st_mtime < p.stat().st_mtime:
        return None                       # no copy, or a copy older than the model (the model was replaced): use the model itself
    return twin


class _CastSession:
    """An InferenceSession of an fp16 model that takes and gives float32 like the normal model, so no caller changes."""

    def __init__(self, session):
        self._s = session
        self._half_in = {i.name for i in session.get_inputs() if i.type == "tensor(float16)"}

    def run(self, output_names, feed, *args, **kwargs):
        import numpy as np
        feed = {k: (v.astype(np.float16) if k in self._half_in and v.dtype != np.float16 else v) for k, v in feed.items()}
        out = self._s.run(output_names, feed, *args, **kwargs)
        return [o.astype(np.float32) if getattr(o, "dtype", None) == np.float16 else o for o in out]

    def get_inputs(self):
        return self._s.get_inputs()

    def __getattr__(self, name):
        return getattr(self._s, name)


def make_session(
    model_path: str,
    providers: Optional[Sequence] = None,
    **session_options
) -> ort.InferenceSession:
    """
    Create an InferenceSession with GPU-first priority and automatic CPU fallback.

    Args:
        model_path: Absolute or relative path to the .onnx model file.
        providers: Optional explicit provider list. If omitted, uses global DI strategy.
        **session_options: Extra kwargs forwarded to InferenceSession.

    Returns:
        A ready-to-use ort.InferenceSession.
    """
    target_providers = list(providers) if providers is not None else list(_CURRENT_PROVIDERS)
    log.debug("[ORT] Loading %s with providers=%s", model_path, target_providers)

    half = _fp16_twin(model_path, target_providers)
    if half is not None:
        try:
            session = _CastSession(ort.InferenceSession(str(half), providers=target_providers, **session_options))
            log.info("[ORT] Using the half-precision copy %s", half.name)
            return session
        except Exception as exc:
            log.warning("[ORT] Half-precision copy %s failed (%s); the normal model is used", half.name, exc)

    try:
        return ort.InferenceSession(model_path, providers=target_providers, **session_options)
    except Exception as exc:
        # If GPU provider failed at runtime (e.g., missing CUDA driver/runtime), fall back to CPU
        if target_providers != ["CPUExecutionProvider"]:
            log.warning(
                "[ORT] Failed to initialize session with providers %s (%s). Falling back to CPUExecutionProvider.",
                target_providers,
                exc,
            )
            return ort.InferenceSession(model_path, providers=["CPUExecutionProvider"], **session_options)
        raise exc


def active_provider() -> str:
    """Return the name of the currently active (highest-priority) provider."""
    p = _CURRENT_PROVIDERS[0]
    # Handle tuple form: ("CUDAExecutionProvider", {...})
    return p[0] if isinstance(p, tuple) else p
