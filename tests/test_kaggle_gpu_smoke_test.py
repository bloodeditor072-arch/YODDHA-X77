import importlib.util
import json
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from scripts import kaggle_gpu_smoke_test
from yoddha.errors import PipelineError
from yoddha.kaggle_video import KaggleWanVideoProvider, kaggle_cli_environment


ROOT = Path(__file__).resolve().parents[1]
GPU_TEST_PATH = ROOT / "kaggle/yoddha-gpu-test/gpu-test.py"


def _load_gpu_test_script():
    spec = importlib.util.spec_from_file_location("yoddha_gpu_test_script", GPU_TEST_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_smoke_kernel_metadata_is_free_t4_and_uses_existing_script():
    smoke_test = kaggle_gpu_smoke_test.KaggleSmokeTest(
        ROOT, ROOT / "artifacts/kaggle-gpu-smoke-test"
    )

    kernel_dir = smoke_test._validate_kernel_config()

    assert kernel_dir == ROOT / "kaggle/yoddha-gpu-test"
    assert kaggle_gpu_smoke_test.KERNEL_ID == "sandysharma1/yoddha-x77-gpu-smoke-test"
    assert kaggle_gpu_smoke_test.GPU_SHAPE == "NvidiaTeslaT4"


def test_smoke_test_does_not_push_when_credentials_are_missing(monkeypatch, tmp_path):
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    monkeypatch.delenv("KAGGLE_API_TOKEN", raising=False)
    smoke_test = kaggle_gpu_smoke_test.KaggleSmokeTest(ROOT, tmp_path / "output")
    calls = []
    smoke_test._run = lambda *args, **kwargs: calls.append(args)

    with pytest.raises(PipelineError, match="Kaggle GPU generation is not configured"):
        smoke_test.run()

    assert calls == []
    assert not (tmp_path / "output").exists()


def test_smoke_test_uses_modern_token_and_redacts_success_output(
    monkeypatch, tmp_path
):
    token = "test-kaggle-api-token"
    monkeypatch.setenv("KAGGLE_API_TOKEN", token)
    monkeypatch.setenv("KAGGLE_USERNAME", "legacy-user")
    monkeypatch.setenv("KAGGLE_KEY", "legacy-key")
    captured = {}

    def run_command(command, **kwargs):
        captured["env"] = kwargs["env"]
        return subprocess.CompletedProcess(command, 0, stdout=f"accepted {token}")

    monkeypatch.setattr(subprocess, "run", run_command)
    smoke_test = kaggle_gpu_smoke_test.KaggleSmokeTest(ROOT, tmp_path / "output")

    output = smoke_test._run(["kernels", "status", "example/kernel"])

    assert captured["env"]["KAGGLE_API_TOKEN"] == token
    assert "KAGGLE_USERNAME" not in captured["env"]
    assert "KAGGLE_KEY" not in captured["env"]
    assert token not in output
    assert "[REDACTED]" in output


def test_smoke_test_does_not_push_when_kernel_is_already_running(monkeypatch, tmp_path):
    monkeypatch.setenv("KAGGLE_USERNAME", "test-user")
    monkeypatch.setenv("KAGGLE_KEY", "test-key")
    smoke_test = kaggle_gpu_smoke_test.KaggleSmokeTest(ROOT, tmp_path / "output")
    calls = []

    def run_command(args, timeout=1800):
        calls.append(args)
        return "KernelWorkerStatus.RUNNING"

    smoke_test._run = run_command

    with pytest.raises(RuntimeError, match="already RUNNING"):
        smoke_test.run()

    assert calls == [["kernels", "status", kaggle_gpu_smoke_test.KERNEL_ID]]


def test_smoke_test_runs_and_verifies_output_without_uploading(monkeypatch, tmp_path):
    monkeypatch.setenv("KAGGLE_USERNAME", "test-user")
    monkeypatch.setenv("KAGGLE_KEY", "test-key")
    output_dir = tmp_path / "output"
    smoke_test = kaggle_gpu_smoke_test.KaggleSmokeTest(
        ROOT, output_dir, poll_interval=0
    )
    calls = []

    def run_command(args, timeout=1800):
        calls.append(args)
        if args[:2] == ["kernels", "status"]:
            return "KernelWorkerStatus.COMPLETE"
        if args[:2] == ["kernels", "output"]:
            (output_dir / "yoddha-gpu-test-report.json").write_text(
                json.dumps({
                    "ok": True,
                    "started_at_utc": datetime.now(timezone.utc).isoformat(),
                    "cuda_available": True,
                    "matrix_test_passed": True,
                    "gpu_devices": [{"name": "NVIDIA Tesla T4"}],
                    "ffmpeg_version": "ffmpeg version 7",
                }),
                encoding="utf-8",
            )
        return ""

    smoke_test._run = run_command

    report_path = smoke_test.run()

    assert report_path.is_file()
    assert [call[:2] for call in calls] == [
        ["kernels", "status"],
        ["kernels", "push"],
        ["kernels", "status"],
        ["kernels", "output"],
    ]
    assert all("youtube" not in str(call).lower() for call in calls)


def test_production_kernel_configuration_is_restricted_to_free_t4():
    KaggleWanVideoProvider(project_root=ROOT).validate_free_gpu_configuration()


def test_smoke_status_parser_distinguishes_active_and_unknown_states():
    assert kaggle_gpu_smoke_test.parse_kernel_status(
        'KernelWorkerStatus.RUNNING'
    ) == "RUNNING"
    assert kaggle_gpu_smoke_test.parse_kernel_status(
        'KernelWorkerStatus.COMPLETE'
    ) == "COMPLETE"
    assert kaggle_gpu_smoke_test.parse_kernel_status("INCOMPLETE") is None


def test_smoke_report_requires_gpu_matrix_and_ffmpeg_success():
    kaggle_gpu_smoke_test.validate_smoke_report({
        "ok": True,
        "cuda_available": True,
        "matrix_test_passed": True,
        "gpu_devices": [{"name": "NVIDIA Tesla T4"}],
        "ffmpeg_version": "ffmpeg version 7",
        "started_at_utc": datetime.now(timezone.utc).isoformat(),
    })

    with pytest.raises(RuntimeError, match="passing GPU smoke report"):
        kaggle_gpu_smoke_test.validate_smoke_report({
            "ok": False,
            "cuda_available": False,
        })

    current = datetime.now(timezone.utc)
    stale = {
        "ok": True,
        "cuda_available": True,
        "matrix_test_passed": True,
        "gpu_devices": [{"name": "NVIDIA Tesla T4"}],
        "ffmpeg_version": "ffmpeg version 7",
        "started_at_utc": (current - timedelta(minutes=1)).isoformat(),
    }
    with pytest.raises(RuntimeError, match="stale smoke-test report"):
        kaggle_gpu_smoke_test.validate_smoke_report(
            stale, not_before=current, now=current
        )


def test_gpu_test_script_returns_report_for_successful_cuda_and_ffmpeg():
    class Matrix:
        shape = (4096, 4096)

        def __matmul__(self, other):
            return self

    class Cuda:
        @staticmethod
        def is_available():
            return True

        @staticmethod
        def device_count():
            return 1

        @staticmethod
        def get_device_properties(index):
            assert index == 0
            return SimpleNamespace(total_memory=8 * 1024**3)

        @staticmethod
        def get_device_name(index):
            return "NVIDIA Tesla T4"

        @staticmethod
        def synchronize():
            pass

    class Torch:
        __version__ = "test"
        cuda = Cuda()

        @staticmethod
        def randn(shape, device):
            assert shape == (4096, 4096)
            assert device == "cuda"
            return Matrix()

    def ffmpeg_runner(command, **kwargs):
        assert command == ["ffmpeg", "-version"]
        return subprocess.CompletedProcess(
            command, 0, stdout="ffmpeg version test\n", stderr=""
        )

    report = _load_gpu_test_script().run_checks(Torch(), ffmpeg_runner)

    assert report["ok"] is True
    assert report["cuda_available"] is True
    assert report["matrix_test_passed"] is True
    assert report["gpu_devices"][0]["name"] == "NVIDIA Tesla T4"


def test_gpu_test_script_fails_closed_without_cuda():
    class Cuda:
        @staticmethod
        def is_available():
            return False

    class Torch:
        __version__ = "test"
        cuda = Cuda()

    report = _load_gpu_test_script().run_checks(
        Torch(),
        lambda *args, **kwargs: pytest.fail("FFmpeg check should not run without CUDA"),
    )

    assert report["ok"] is False
    assert report["cuda_available"] is False
    assert "CUDA GPU is unavailable" in report["error"]


def test_gpu_smoke_workflow_is_manual_gated_and_never_publishes():
    workflow = (ROOT / ".github/workflows/kaggle-gpu-smoke-test.yml").read_text(
        encoding="utf-8"
    )

    assert "workflow_dispatch:" in workflow
    assert "run_gpu_smoke_test:" in workflow
    assert "default: false" in workflow
    assert "if: inputs.run_gpu_smoke_test == true" in workflow
    assert "KAGGLE_USERNAME: ${{ secrets.KAGGLE_USERNAME }}" in workflow
    assert "KAGGLE_KEY: ${{ secrets.KAGGLE_KEY }}" in workflow
    assert "KAGGLE_API_TOKEN: ${{ secrets.KAGGLE_API_TOKEN }}" in workflow
    assert "kaggle==2.2.6" in workflow
    assert "python scripts/kaggle_gpu_smoke_test.py" in workflow
    assert "YOUTUBE_TOKEN" not in workflow
    assert "YOUTUBE_CLIENT_SECRETS" not in workflow
