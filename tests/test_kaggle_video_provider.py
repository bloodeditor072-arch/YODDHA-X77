import json
import subprocess

import pytest
from pathlib import Path

from yoddha.errors import PipelineError
from yoddha.kaggle_video import (
    KaggleWanVideoProvider,
    kaggle_cli_environment,
    missing_kaggle_credentials,
    redact_kaggle_output,
    require_kaggle_credentials,
)


def _write_kernel_metadata(root, machine_shape="NvidiaTeslaT4"):
    kernel_dir = root / "kaggle/yoddha-animal-scenes"
    kernel_dir.mkdir(parents=True, exist_ok=True)
    (kernel_dir / "yoddha-animal-scenes.ipynb").write_text("{}", encoding="utf-8")
    (kernel_dir / "kernel-metadata.json").write_text(
        json.dumps({
            "id": "sandysharma1/yoddha-x77-animal-scene-generator",
            "title": "Yoddha X77 Animal Scene Generator",
            "code_file": "yoddha-animal-scenes.ipynb",
            "kernel_type": "notebook",
            "enable_gpu": True,
            "machine_shape": machine_shape,
            "dataset_sources": [
                "sandysharma1/yoddha-story",
                "sandysharma1/yoddha-worker",
            ],
        }),
        encoding="utf-8",
    )


def test_kaggle_preflight_reports_missing_names_without_values():
    assert missing_kaggle_credentials({
        "KAGGLE_API_TOKEN": "test-kaggle-api-token",
    }) == []
    assert missing_kaggle_credentials({
        "KAGGLE_USERNAME": "legacy-user",
        "KAGGLE_KEY": "legacy-key",
    }) == []
    assert missing_kaggle_credentials({
        "KAGGLE_USERNAME": "private-user",
        "KAGGLE_KEY": "",
    }) == ["KAGGLE_KEY"]
    with pytest.raises(PipelineError, match="KAGGLE_USERNAME") as error:
        require_kaggle_credentials({
            "KAGGLE_USERNAME": "",
            "KAGGLE_KEY": "private-token",
        })
    assert "private-token" not in str(error.value)


def test_kaggle_cli_environment_prefers_modern_token_and_trims_legacy_pair():
    modern = kaggle_cli_environment({
        "KAGGLE_API_TOKEN": " test-kaggle-api-token ",
        "KAGGLE_USERNAME": "legacy-user",
        "KAGGLE_KEY": "legacy-key",
    })
    assert modern["KAGGLE_API_TOKEN"] == "test-kaggle-api-token"
    assert "KAGGLE_USERNAME" not in modern
    assert "KAGGLE_KEY" not in modern

    legacy = kaggle_cli_environment({
        "KAGGLE_USERNAME": " legacy-user ",
        "KAGGLE_KEY": " legacy-key ",
    })
    assert legacy["KAGGLE_USERNAME"] == "legacy-user"
    assert legacy["KAGGLE_KEY"] == "legacy-key"


def test_kaggle_cli_environment_reports_missing_credentials():
    with pytest.raises(PipelineError, match="KAGGLE_USERNAME, KAGGLE_KEY"):
        kaggle_cli_environment({})


def test_kaggle_output_redaction_handles_trimmed_token_values():
    token = "test-kaggle-api-token"

    output = redact_kaggle_output(
        f"CLI echoed {token}", {"KAGGLE_API_TOKEN": f" {token} "}
    )

    assert token not in output
    assert "[REDACTED]" in output


def test_free_kaggle_preflight_rejects_non_t4_machine_shapes(tmp_path):
    _write_kernel_metadata(tmp_path, machine_shape="NvidiaA100")
    provider = KaggleWanVideoProvider(project_root=tmp_path)

    with pytest.raises(PipelineError, match="NvidiaTeslaT4 only"):
        provider.validate_free_gpu_configuration()


def test_provider_rejects_missing_credentials_before_creating_output(monkeypatch, tmp_path):
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)
    output = tmp_path / "not-created"
    provider = KaggleWanVideoProvider(project_root=tmp_path)

    with pytest.raises(PipelineError, match="KAGGLE_USERNAME, KAGGLE_KEY"):
        provider.generate(
            {"scenes": [{"description": "A character walks"}], "character": {}},
            output,
        )

    assert not output.exists()


def test_provider_stops_before_mutations_when_readonly_auth_check_fails(
    monkeypatch, tmp_path
):
    _write_kernel_metadata(tmp_path)
    monkeypatch.setenv("KAGGLE_USERNAME", "test-user")
    monkeypatch.setenv("KAGGLE_KEY", "test-key")
    monkeypatch.setattr("yoddha.kaggle_video.time.sleep", lambda _: None)
    calls = []

    def fail_status(self, args, timeout=1800):
        calls.append(list(args))
        raise RuntimeError("Kaggle authentication failed")

    monkeypatch.setattr(KaggleWanVideoProvider, "_run", fail_status)
    provider = KaggleWanVideoProvider(project_root=tmp_path)

    with pytest.raises(RuntimeError, match="refusing to upload datasets"):
        provider.generate(
            {"scenes": [{"description": "A character walks"}], "character": {}},
            tmp_path / "output",
        )

    assert calls == [["kernels", "status", provider.kernel_id]]
    assert not (tmp_path / "output").exists()


def test_provider_does_not_retry_rejected_kaggle_credentials(monkeypatch, tmp_path):
    provider = KaggleWanVideoProvider(project_root=tmp_path)
    calls = []

    def fail_auth(args, *, timeout=1800):
        calls.append(list(args))
        raise RuntimeError("401 Unauthorized")

    monkeypatch.setattr(provider, "_run", fail_auth)
    monkeypatch.setattr(
        "yoddha.kaggle_video.time.sleep",
        lambda _: pytest.fail("authentication failures must not be retried"),
    )

    with pytest.raises(RuntimeError, match="Verify KAGGLE_API_TOKEN"):
        provider._run_readonly_with_retry(["kernels", "status", provider.kernel_id])

    assert len(calls) == 1


def test_provider_fails_closed_on_unrecognized_kernel_status(
    monkeypatch, tmp_path
):
    _write_kernel_metadata(tmp_path)
    monkeypatch.setenv("KAGGLE_USERNAME", "test-user")
    monkeypatch.setenv("KAGGLE_KEY", "test-key")
    monkeypatch.setattr(KaggleWanVideoProvider, "_run", lambda *args, **kwargs: "UNKNOWN")
    provider = KaggleWanVideoProvider(project_root=tmp_path)

    with pytest.raises(RuntimeError, match="unrecognized kernel status"):
        provider.generate(
            {"scenes": [{"description": "A character walks"}], "character": {}},
            tmp_path / "output",
        )

    assert not (tmp_path / "output").exists()


def test_provider_redacts_kaggle_credentials_from_command_errors(monkeypatch, tmp_path):
    monkeypatch.setenv("KAGGLE_USERNAME", "private-user")
    monkeypatch.setenv("KAGGLE_KEY", "private-token")

    def failed_command(command, **kwargs):
        return subprocess.CompletedProcess(
            command, 1, stdout="private-user private-token rejected", stderr=""
        )

    monkeypatch.setattr(subprocess, "run", failed_command)
    provider = KaggleWanVideoProvider(project_root=tmp_path)

    with pytest.raises(RuntimeError) as error:
        provider._run(["datasets", "list"])

    assert "private-user" not in str(error.value)
    assert "private-token" not in str(error.value)
    assert "[REDACTED]" in str(error.value)


def test_provider_uses_and_redacts_modern_api_token(monkeypatch, tmp_path):
    token = "test-kaggle-api-token"
    monkeypatch.setenv("KAGGLE_API_TOKEN", token)
    monkeypatch.setenv("KAGGLE_USERNAME", "legacy-user")
    monkeypatch.setenv("KAGGLE_KEY", "legacy-key")
    captured = {}

    def successful_command(command, **kwargs):
        captured["env"] = kwargs["env"]
        return subprocess.CompletedProcess(command, 0, stdout=f"authenticated with {token}")

    monkeypatch.setattr(subprocess, "run", successful_command)
    provider = KaggleWanVideoProvider(project_root=tmp_path)

    output = provider._run(["kernels", "status", "example/kernel"])

    assert captured["env"]["KAGGLE_API_TOKEN"] == token
    assert "KAGGLE_USERNAME" not in captured["env"]
    assert "KAGGLE_KEY" not in captured["env"]
    assert token not in output
    assert "[REDACTED]" in output


def test_provider_versions_current_worker_dataset_before_kernel_push(monkeypatch, tmp_path):
    root = tmp_path / "project"
    (root / "kaggle-dataset-upload/yoddha-story").mkdir(parents=True)
    (root / "kaggle-dataset-upload/yoddha-worker").mkdir(parents=True)
    (root / "kaggle/yoddha-animal-scenes").mkdir(parents=True)
    _write_kernel_metadata(root)
    (root / "kaggle-dataset-upload/yoddha-story/dataset-metadata.json").write_text(
        json.dumps({"id": "owner/story"}), encoding="utf-8"
    )
    (root / "kaggle-dataset-upload/yoddha-worker/dataset-metadata.json").write_text(
        json.dumps({"id": "owner/worker"}), encoding="utf-8"
    )
    current_worker = root / "kaggle/yoddha-animal-scenes/worker.py"
    current_worker.write_text("CURRENT_WORKER_REVISION = 'latest'\n", encoding="utf-8")
    monkeypatch.setenv("KAGGLE_USERNAME", "test-user")
    monkeypatch.setenv("KAGGLE_KEY", "test-key")

    calls = []
    statuses = iter(["KernelWorkerStatus.RUNNING", "COMPLETE", "COMPLETE"])
    monkeypatch.setattr("yoddha.kaggle_video.time.sleep", lambda seconds: None)

    def fake_command(self, args, timeout=1800):
        calls.append(list(args))
        if args[:2] == ["kernels", "status"]:
            return next(statuses)
        if args[:2] == ["kernels", "output"]:
            output = Path(args[-1]) / "yoddha-output"
            output.mkdir(parents=True)
            (output / "manifest.json").write_text(
                json.dumps({"test_mode": False, "completed": {"scene-001": "abc"}, "motion_scores": {"scene-001": 8.5}}),
                encoding="utf-8",
            )
            (output / "scene-001.mp4").write_bytes(b"x" * 2048)
        return "ok"

    monkeypatch.setattr(KaggleWanVideoProvider, "_run", fake_command)
    monkeypatch.setattr(
        subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0,
            stdout=json.dumps({"streams": [{"codec_type": "video", "codec_name": "h264"}], "format": {"duration": "5.0625"}}),
            stderr="",
        ),
    )
    provider = KaggleWanVideoProvider(project_root=root)
    story = {
        "id": "story-1", "character": {"name": "Mira"},
        "scenes": [{"description": "Mira walks through a village"}],
    }
    outputs = provider.generate(story, tmp_path / "output")

    worker_version = next(i for i, call in enumerate(calls) if call[:2] == ["datasets", "version"] and any(".kaggle-worker-dataset" in arg for arg in call))
    kernel_push = next(i for i, call in enumerate(calls) if call[:2] == ["kernels", "push"])
    assert worker_version < kernel_push
    assert sum(call[:2] == ["kernels", "status"] for call in calls) == 3
    uploaded_worker = tmp_path / "output/.kaggle-worker-dataset/worker.py"
    assert uploaded_worker.read_text(encoding="utf-8") == current_worker.read_text(encoding="utf-8")
    assert len(outputs) == 1 and outputs[0].is_file()



def test_provider_rejects_short_test_scene_before_render(monkeypatch, tmp_path):
    root = tmp_path / "project"
    (root / "kaggle-dataset-upload/yoddha-story").mkdir(parents=True)
    (root / "kaggle-dataset-upload/yoddha-worker").mkdir(parents=True)
    (root / "kaggle/yoddha-animal-scenes").mkdir(parents=True)
    _write_kernel_metadata(root)
    (root / "kaggle-dataset-upload/yoddha-story/dataset-metadata.json").write_text(
        json.dumps({"id": "owner/story"}), encoding="utf-8"
    )
    (root / "kaggle-dataset-upload/yoddha-worker/dataset-metadata.json").write_text(
        json.dumps({"id": "owner/worker"}), encoding="utf-8"
    )
    (root / "kaggle/yoddha-animal-scenes/worker.py").write_text(
        "CURRENT_WORKER_REVISION = 'latest'\n", encoding="utf-8"
    )
    monkeypatch.setenv("KAGGLE_USERNAME", "test-user")
    monkeypatch.setenv("KAGGLE_KEY", "test-key")

    def fake_command(self, args, timeout=1800):
        if args[:2] == ["kernels", "status"]:
            return "COMPLETE"
        if args[:2] == ["kernels", "output"]:
            output = Path(args[-1]) / "yoddha-output"
            output.mkdir(parents=True)
            (output / "manifest.json").write_text(
                json.dumps({"test_mode": False, "completed": {"scene-001": "abc"}, "motion_scores": {"scene-001": 8.5}}),
                encoding="utf-8",
            )
            (output / "scene-001.mp4").write_bytes(b"x" * 2048)
        return "ok"

    monkeypatch.setattr(KaggleWanVideoProvider, "_run", fake_command)
    monkeypatch.setattr(
        subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0,
            stdout=json.dumps({
                "streams": [{"codec_type": "video", "codec_name": "h264"}],
                "format": {"duration": "1.0625"},
            }),
            stderr="",
        ),
    )
    provider = KaggleWanVideoProvider(project_root=root)
    story = {
        "id": "story-1", "character": {"name": "Mira"},
        "scenes": [{"description": "Mira walks through a village"}],
    }
    with pytest.raises(RuntimeError, match="Refusing to stretch"):
        provider.generate(story, tmp_path / "output")



def test_provider_rejects_byte_identical_repeated_scene_clips(monkeypatch, tmp_path):
    root = tmp_path / "project"
    (root / "kaggle-dataset-upload/yoddha-story").mkdir(parents=True)
    (root / "kaggle-dataset-upload/yoddha-worker").mkdir(parents=True)
    (root / "kaggle/yoddha-animal-scenes").mkdir(parents=True)
    _write_kernel_metadata(root)
    (root / "kaggle-dataset-upload/yoddha-story/dataset-metadata.json").write_text(
        json.dumps({"id": "owner/story"}), encoding="utf-8"
    )
    (root / "kaggle-dataset-upload/yoddha-worker/dataset-metadata.json").write_text(
        json.dumps({"id": "owner/worker"}), encoding="utf-8"
    )
    (root / "kaggle/yoddha-animal-scenes/worker.py").write_text(
        "CURRENT_WORKER_REVISION = 'latest'\n", encoding="utf-8"
    )
    monkeypatch.setenv("KAGGLE_USERNAME", "test-user")
    monkeypatch.setenv("KAGGLE_KEY", "test-key")

    def fake_command(self, args, timeout=1800):
        if args[:2] == ["kernels", "status"]:
            return "COMPLETE"
        if args[:2] == ["kernels", "output"]:
            output = Path(args[-1]) / "yoddha-output"
            output.mkdir(parents=True)
            (output / "manifest.json").write_text(
                json.dumps({
                    "test_mode": False,
                    "completed": {"scene-001": "a", "scene-002": "b"},
                    "motion_scores": {"scene-001": 8.5, "scene-002": 8.7},
                }),
                encoding="utf-8",
            )
            (output / "scene-001.mp4").write_bytes(b"same-video" * 300)
            (output / "scene-002.mp4").write_bytes(b"same-video" * 300)
        return "ok"

    monkeypatch.setattr(KaggleWanVideoProvider, "_run", fake_command)
    monkeypatch.setattr(
        subprocess, "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(
            args[0], 0,
            stdout=json.dumps({
                "streams": [{"codec_type": "video", "codec_name": "h264"}],
                "format": {"duration": "5.0625"},
            }),
            stderr="",
        ),
    )
    provider = KaggleWanVideoProvider(project_root=root)
    story = {
        "id": "story-1", "character": {"name": "Mira"},
        "scenes": [
            {"description": "Mira walks through a village"},
            {"description": "Mira helps her mother at home"},
        ],
    }
    with pytest.raises(RuntimeError, match="byte-identical"):
        provider.generate(story, tmp_path / "output")


def test_provider_includes_kaggle_kernel_logs_when_kernel_errors(monkeypatch, tmp_path):
    root = tmp_path / "project"
    (root / "kaggle-dataset-upload/yoddha-story").mkdir(parents=True)
    (root / "kaggle-dataset-upload/yoddha-worker").mkdir(parents=True)
    (root / "kaggle/yoddha-animal-scenes").mkdir(parents=True)
    _write_kernel_metadata(root)
    (root / "kaggle-dataset-upload/yoddha-story/dataset-metadata.json").write_text(
        json.dumps({"id": "owner/story"}), encoding="utf-8"
    )
    (root / "kaggle-dataset-upload/yoddha-worker/dataset-metadata.json").write_text(
        json.dumps({"id": "owner/worker"}), encoding="utf-8"
    )
    (root / "kaggle/yoddha-animal-scenes/worker.py").write_text(
        "CURRENT_WORKER_REVISION = 'latest'\n", encoding="utf-8"
    )
    monkeypatch.setenv("KAGGLE_USERNAME", "test-user")
    monkeypatch.setenv("KAGGLE_KEY", "test-key")

    calls = []

    def fake_command(self, args, timeout=1800):
        calls.append(list(args))
        if args[:2] == ["kernels", "status"]:
            return 'owner/kernel has status "KernelWorkerStatus.ERROR"'
        if args[:2] == ["kernels", "logs"]:
            return "RuntimeError: CUDA out of memory while loading WanPipeline"
        return "ok"

    monkeypatch.setattr(KaggleWanVideoProvider, "_run", fake_command)
    provider = KaggleWanVideoProvider(project_root=root)
    story = {
        "id": "story-1",
        "character": {"name": "Mira"},
        "scenes": [{"description": "Mira walks through a village"}],
    }

    with pytest.raises(RuntimeError) as error:
        provider.generate(story, tmp_path / "output")

    assert "KernelWorkerStatus.ERROR" in str(error.value)
    assert "Kaggle kernel execution logs" in str(error.value)
    assert "CUDA out of memory" in str(error.value)
    assert ["kernels", "logs", provider.kernel_id] in calls


def test_provider_retries_read_only_kaggle_calls_but_stops_after_success(monkeypatch, tmp_path):
    provider = KaggleWanVideoProvider(project_root=tmp_path)
    outcomes = iter([
        RuntimeError("temporary Kaggle API error"),
        "COMPLETE",
    ])
    calls = []

    def fake_run(args, *, timeout=1800):
        calls.append((list(args), timeout))
        outcome = next(outcomes)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(provider, "_run", fake_run)
    sleeps = []
    monkeypatch.setattr("yoddha.kaggle_video.time.sleep", sleeps.append)

    result = provider._run_readonly_with_retry(["kernels", "status", provider.kernel_id], timeout=120)

    assert result == "COMPLETE"
    assert len(calls) == 2
    assert sleeps == [10]


def test_provider_read_retry_does_not_retry_mutating_commands_by_design():
    # The retry helper is intentionally named and used only for read-only operations.
    import inspect
    source = inspect.getsource(KaggleWanVideoProvider.generate)
    assert 'self._run(["datasets", "version"' in source
    assert 'self._run(["kernels", "push"' in source
    assert 'self._run_readonly_with_retry(["kernels", "status"' in source
    assert 'self._run_readonly_with_retry(["kernels", "output"' in source
