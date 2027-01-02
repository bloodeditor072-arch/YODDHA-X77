import importlib.util
import json
from pathlib import Path

import pytest


WORKER_PATH = Path(__file__).parents[1] / "kaggle/yoddha-animal-scenes/worker.py"
spec = importlib.util.spec_from_file_location("yoddha_kaggle_worker", WORKER_PATH)
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)


IDENTITY = {
    "name": "Mira", "species": "red panda", "gender": "female",
    "face": "heart muzzle, jade eyes", "fur_colors": "copper fur",
    "body_shape": "small nimble body", "clothes": "teal cape",
    "accessories": "brass compass", "voice": "warm alto", "personality": "curious",
}


def test_every_prompt_includes_character_face_fur_body_clothing_and_accessories():
    prompt = worker.build_prompt({"description": "crosses a bridge"}, IDENTITY)
    for field in ("face", "fur colors", "body shape", "clothes", "accessories"):
        assert IDENTITY[field.replace(" ", "_")] in prompt
    assert "crosses a bridge" in prompt


def test_prompt_rejects_missing_character_detail():
    identity = dict(IDENTITY)
    del identity["accessories"]
    with pytest.raises(ValueError, match="accessories"):
        worker.build_prompt({"description": "walks"}, identity)


def test_mp4_validation_checks_ffprobe_video_stream(monkeypatch, tmp_path):
    path = tmp_path / "scene-001.mp4"
    path.write_bytes(b"x" * 1100)
    class Result:
        stdout = json.dumps({"streams": [{"codec_type": "video", "codec_name": "h264"}], "format": {"format_name": "mov,mp4,m4a", "duration": "5.0625"}})
    monkeypatch.setattr(worker.subprocess, "run", lambda *args, **kwargs: Result())
    assert worker.validate_mp4(path)["streams"][0]["codec_type"] == "video"


def test_mp4_validation_rejects_short_test_clip(monkeypatch, tmp_path):
    path = tmp_path / "scene-001.mp4"
    path.write_bytes(b"x" * 1100)
    class Result:
        stdout = json.dumps({
            "streams": [{"codec_type": "video", "codec_name": "h264"}],
            "format": {"format_name": "mov,mp4,m4a", "duration": "1.0625"},
        })
    monkeypatch.setattr(worker.subprocess, "run", lambda *args, **kwargs: Result())
    with pytest.raises(RuntimeError, match="Rejecting short/test clips"):
        worker.validate_mp4(path)


def test_scene_seeds_are_deterministic_and_distinct():
    seeds = [worker.scene_seed(index) for index in range(1, 97)]
    assert len(set(seeds)) == 96
    assert seeds[0] == worker.SEED
    assert seeds[-1] == worker.SEED + 95


def test_mp4_validation_rejects_container_without_video_stream(monkeypatch, tmp_path):
    path = tmp_path / "scene-001.mp4"
    path.write_bytes(b"x" * 1100)
    class Result:
        stdout = json.dumps({"streams": [], "format": {"format_name": "mov,mp4,m4a"}})
    monkeypatch.setattr(worker.subprocess, "run", lambda *args, **kwargs: Result())
    with pytest.raises(RuntimeError, match="no video stream"):
        worker.validate_mp4(path)


def test_prompt_requests_realistic_3d_animation_not_live_action_or_stills():
    prompt = worker.build_prompt({"description": "walks through a Nepali village"}, IDENTITY).lower()
    assert "3d animated feature-film" in prompt
    assert "smooth continuous character motion" in prompt
    assert "no slideshow" in prompt
    assert "not animation" not in prompt


def test_full_generation_uses_multi_second_motion_clips():
    assert worker.FRAMES >= worker.FPS * 5


def test_full_generation_uses_landscape_16_9_frames():
    assert worker.WIDTH == 832
    assert worker.HEIGHT == 480
    assert worker.WIDTH > worker.HEIGHT


def test_motion_validator_rejects_a_frozen_scene():
    np = pytest.importorskip("numpy")
    Image = pytest.importorskip("PIL.Image")
    still = Image.fromarray(np.zeros((64, 64, 3), dtype=np.uint8))
    with pytest.raises(RuntimeError, match="appears frozen"):
        worker.measure_motion([still] * 81)


def test_motion_validator_accepts_a_visibly_changing_scene():
    np = pytest.importorskip("numpy")
    Image = pytest.importorskip("PIL.Image")
    frames = [
        Image.fromarray(np.full((64, 64, 3), index * 30, dtype=np.uint8))
        for index in range(8)
    ]
    assert worker.measure_motion(frames) >= 2.0
