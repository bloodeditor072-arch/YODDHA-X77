import json
import subprocess

import pytest
from pathlib import Path

from yoddha.kaggle_video import KaggleWanVideoProvider


def test_provider_versions_current_worker_dataset_before_kernel_push(monkeypatch, tmp_path):
    root = tmp_path / "project"
    (root / "kaggle-dataset-upload/yoddha-story").mkdir(parents=True)
    (root / "kaggle-dataset-upload/yoddha-worker").mkdir(parents=True)
    (root / "kaggle/yoddha-animal-scenes").mkdir(parents=True)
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
    statuses = iter(["KernelWorkerStatus.RUNNING", "INCOMPLETE", "COMPLETE"])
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
