#!/usr/bin/env python3
"""Run the explicitly gated, free-tier Kaggle GPU smoke-test kernel."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from yoddha.errors import PipelineError
from yoddha.kaggle_video import require_kaggle_credentials


KERNEL_ID = "sandysharma1/yoddha-x77-gpu-smoke-test"
GPU_SHAPE = "NvidiaTeslaT4"
STATUS_PATTERN = re.compile(
    r"\b(RUNNING|QUEUED|COMPLETE|ERROR|CANCELLED|CANCELED|FAILED)\b",
    re.IGNORECASE,
)


def parse_kernel_status(output: str) -> str | None:
    matches = STATUS_PATTERN.findall(output)
    return matches[-1].upper() if matches else None


def validate_smoke_report(
    report: object,
    *,
    not_before: datetime | None = None,
    now: datetime | None = None,
) -> None:
    if not isinstance(report, dict) or report.get("ok") is not True:
        raise RuntimeError("Kaggle output did not contain a passing GPU smoke report.")
    if report.get("cuda_available") is not True:
        raise RuntimeError("Kaggle smoke report does not confirm CUDA availability.")
    if report.get("matrix_test_passed") is not True:
        raise RuntimeError("Kaggle smoke report does not confirm a successful GPU matrix test.")
    devices = report.get("gpu_devices")
    if (
        not isinstance(devices, list)
        or not devices
        or any(
            not isinstance(device, dict)
            or not isinstance(device.get("name"), str)
            or not device["name"].strip()
            for device in devices
        )
    ):
        raise RuntimeError("Kaggle smoke report does not identify a GPU device.")
    if not isinstance(report.get("ffmpeg_version"), str) or not report["ffmpeg_version"]:
        raise RuntimeError("Kaggle smoke report does not confirm FFmpeg availability.")
    try:
        started_at = datetime.fromisoformat(report["started_at_utc"])
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError("Kaggle smoke report has no valid UTC start time.") from error
    if started_at.tzinfo is None or started_at.utcoffset() != timedelta(0):
        raise RuntimeError("Kaggle smoke report start time must be UTC.")
    if not_before is not None and started_at < not_before - timedelta(seconds=30):
        raise RuntimeError(
            "Kaggle returned a stale smoke-test report from before this run."
        )
    if now is not None and started_at > now + timedelta(seconds=30):
        raise RuntimeError("Kaggle smoke report start time is in the future.")


class KaggleSmokeTest:
    def __init__(
        self,
        project_root: Path,
        output_dir: Path,
        timeout_seconds: int = 3600,
        poll_interval: int = 30,
        cli: str = "kaggle",
    ):
        self.root = project_root.resolve()
        self.output_dir = output_dir.resolve()
        self.timeout_seconds = timeout_seconds
        self.poll_interval = poll_interval
        self.cli = cli

    def _run(self, args: list[str], timeout: int = 1800) -> str:
        env = os.environ.copy()
        require_kaggle_credentials(env)
        api_token = env.get("KAGGLE_API_TOKEN", "").strip()
        if api_token:
            # Kaggle CLI v2 rejects KGAT_ tokens in KAGGLE_KEY. Use its
            # dedicated variable and remove legacy credentials to avoid ambiguity.
            env["KAGGLE_API_TOKEN"] = api_token
            env.pop("KAGGLE_KEY", None)
            env.pop("KAGGLE_USERNAME", None)
        else:
            env["KAGGLE_USERNAME"] = env["KAGGLE_USERNAME"].strip()
            env["KAGGLE_KEY"] = env["KAGGLE_KEY"].strip()
        try:
            result = subprocess.run(
                [self.cli, *args],
                cwd=self.root,
                env=env,
                text=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                timeout=timeout,
            )
        except FileNotFoundError as error:
            raise RuntimeError(
                "Kaggle CLI is unavailable; install the kaggle package before "
                "running the smoke test."
            ) from error
        output = result.stdout
        for name in ("KAGGLE_API_TOKEN", "KAGGLE_KEY", "KAGGLE_USERNAME"):
            value = env.get(name, "")
            if value:
                output = output.replace(value, "[REDACTED]")
        if result.returncode:
            raise RuntimeError(
                f"Kaggle command failed ({' '.join(args)}):\n{output[-8000:]}"
            )
        return output

    def _validate_kernel_config(self) -> Path:
        kernel_dir = self.root / "kaggle/yoddha-gpu-test"
        metadata_path = kernel_dir / "kernel-metadata.json"
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"Could not read Kaggle smoke-test metadata: {error}") from error
        if not isinstance(metadata, dict):
            raise RuntimeError("Kaggle smoke-test metadata must be a JSON object.")
        if metadata.get("id") != KERNEL_ID:
            raise RuntimeError(f"Smoke-test kernel ID must be {KERNEL_ID}.")
        if str(metadata.get("enable_gpu", "")).lower() != "true":
            raise RuntimeError("Kaggle smoke-test kernel must request its configured GPU.")
        if metadata.get("machine_shape") != GPU_SHAPE:
            raise RuntimeError(
                f"Smoke-test kernel must use {GPU_SHAPE}; refusing another machine shape."
            )
        if metadata.get("kernel_type") != "script":
            raise RuntimeError("Kaggle GPU smoke test must remain a script kernel.")
        code_file = metadata.get("code_file")
        if not isinstance(code_file, str) or not (kernel_dir / code_file).is_file():
            raise RuntimeError("Kaggle smoke-test script is missing.")
        return kernel_dir

    def run(self) -> Path:
        require_kaggle_credentials()
        kernel_dir = self._validate_kernel_config()
        if self.output_dir.exists() and any(self.output_dir.iterdir()):
            raise RuntimeError(
                f"Smoke-test output directory is not empty: {self.output_dir}"
            )
        self.output_dir.mkdir(parents=True, exist_ok=True)

        try:
            status_output = self._run(["kernels", "status", KERNEL_ID], timeout=120)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(
                "Read-only Kaggle smoke-kernel status check failed; no GPU run was "
                "started. Verify credentials and access, then retry: "
                f"{error}"
            ) from error
        initial_status = parse_kernel_status(status_output)
        if initial_status is None:
            raise RuntimeError(
                "Kaggle returned an unrecognized smoke-kernel status; refusing to "
                "risk a duplicate GPU session."
            )
        if initial_status in {"RUNNING", "QUEUED"}:
            raise RuntimeError(
                f"Kaggle smoke kernel is already {initial_status}; refusing a duplicate run."
            )

        push_started_at = datetime.now(timezone.utc)
        self._run(["kernels", "push", "-p", str(kernel_dir)], timeout=1800)
        deadline = time.monotonic() + self.timeout_seconds
        while time.monotonic() < deadline:
            status_output = self._run(["kernels", "status", KERNEL_ID], timeout=120)
            status = parse_kernel_status(status_output)
            if status == "COMPLETE":
                break
            if status in {"ERROR", "CANCELLED", "CANCELED", "FAILED"}:
                logs = self._kernel_logs()
                raise RuntimeError(
                    f"Kaggle GPU smoke kernel ended with {status}.\n{logs[-8000:]}"
                )
            if status not in {"RUNNING", "QUEUED"}:
                raise RuntimeError(
                    "Kaggle returned an unrecognized status while the smoke test "
                    "was running; check Kaggle before retrying."
                )
            time.sleep(self.poll_interval)
        else:
            logs = self._kernel_logs()
            raise TimeoutError(
                f"Kaggle GPU smoke test timed out after {self.timeout_seconds}s. "
                "The remote job may still be running; do not resubmit until Kaggle "
                f"shows a terminal status.\n{logs[-8000:]}"
            )

        self._run(
            ["kernels", "output", KERNEL_ID, "-p", str(self.output_dir)],
            timeout=1800,
        )
        report_path = self.output_dir / "yoddha-gpu-test-report.json"
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(
                "Kaggle output is missing the valid "
                "yoddha-gpu-test-report.json; no smoke-test success is claimed."
            ) from error
        validate_smoke_report(
            report,
            not_before=push_started_at,
            now=datetime.now(timezone.utc),
        )
        print(
            "KAGGLE GPU SMOKE TEST: VERIFIED "
            f"({report['gpu_devices'][0]['name']}; {report['ffmpeg_version']})"
        )
        return report_path

    def _kernel_logs(self) -> str:
        try:
            return self._run(["kernels", "logs", KERNEL_ID], timeout=180)
        except (RuntimeError, subprocess.TimeoutExpired) as error:
            return f"Kaggle execution logs unavailable: {error}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("artifacts/kaggle-gpu-smoke-test"),
    )
    parser.add_argument("--timeout-seconds", type=int, default=3600)
    args = parser.parse_args(argv)
    try:
        KaggleSmokeTest(
            Path(__file__).resolve().parents[1],
            args.output_dir,
            timeout_seconds=args.timeout_seconds,
        ).run()
    except (PipelineError, RuntimeError, subprocess.TimeoutExpired, TimeoutError) as error:
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
