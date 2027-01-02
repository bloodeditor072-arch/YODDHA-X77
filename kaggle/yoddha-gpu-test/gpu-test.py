"""Small Kaggle GPU and FFmpeg smoke test; failures must return a nonzero status."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable


def _redact(message: str) -> str:
    for name in ("KAGGLE_KEY", "KAGGLE_API_TOKEN"):
        value = os.getenv(name, "")
        if value:
            message = message.replace(value, "[REDACTED]")
    return message


def run_checks(torch: Any, ffmpeg_runner: Callable[..., Any] = subprocess.run) -> dict[str, Any]:
    report: dict[str, Any] = {
        "ok": False,
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
        "cuda_available": False,
        "matrix_test_passed": False,
        "gpu_devices": [],
        "ffmpeg_version": None,
    }
    try:
        report["pytorch_version"] = str(torch.__version__)
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA GPU is unavailable; refusing CPU fallback.")
        report["cuda_available"] = True
        device_count = torch.cuda.device_count()
        if device_count < 1:
            raise RuntimeError("CUDA reported available but no GPU device was found.")
        for index in range(device_count):
            properties = torch.cuda.get_device_properties(index)
            report["gpu_devices"].append({
                "name": torch.cuda.get_device_name(index),
                "vram_gib": round(properties.total_memory / (1024**3), 2),
            })
        values = torch.randn((4096, 4096), device="cuda")
        result = values @ values
        torch.cuda.synchronize()
        report["matrix_test_passed"] = True
        report["matrix_shape"] = list(result.shape)
        ffmpeg = ffmpeg_runner(
            ["ffmpeg", "-version"], capture_output=True, text=True, check=False
        )
        if ffmpeg.returncode != 0 or not ffmpeg.stdout.strip():
            raise RuntimeError("FFmpeg is unavailable or failed its version check.")
        report["ffmpeg_version"] = ffmpeg.stdout.splitlines()[0]
        report["ok"] = True
    except Exception as error:
        report["error"] = _redact(f"{type(error).__name__}: {error}")
    return report


def main() -> int:
    print("========== YODDHA X77 KAGGLE GPU TEST ==========")
    print("Python:", sys.version)
    print("Disk free:", shutil.disk_usage("/kaggle/working").free // (1024**3), "GB")
    try:
        import torch
        report = run_checks(torch)
    except Exception as error:
        report = {
            "ok": False,
            "started_at_utc": datetime.now(timezone.utc).isoformat(),
            "cuda_available": False,
            "matrix_test_passed": False,
            "gpu_devices": [],
            "ffmpeg_version": None,
            "error": _redact(f"{type(error).__name__}: {error}"),
        }
    report_path = Path(os.environ.get(
        "YODDHA_GPU_TEST_REPORT",
        "/kaggle/working/yoddha-gpu-test-report.json",
    ))
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    print("========== TEST FINISHED ==========")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
