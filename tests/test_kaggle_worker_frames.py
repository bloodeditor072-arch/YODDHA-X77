import importlib.util
from pathlib import Path

import numpy as np
from PIL import Image

WORKER_PATH = Path(__file__).parents[1] / "kaggle" / "yoddha-animal-scenes" / "worker.py"
SPEC = importlib.util.spec_from_file_location("yoddha_kaggle_worker", WORKER_PATH)
worker = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(worker)


def _frames(count=12):
    return [
        Image.fromarray(np.full((24, 24, 3), index * 15, dtype=np.uint8))
        for index in range(count)
    ]


def test_extract_video_frames_accepts_flat_pil_frame_list():
    frames = _frames()
    assert worker.extract_video_frames(frames) == frames


def test_extract_video_frames_unwraps_diffusers_batch_list():
    frames = _frames()
    assert worker.extract_video_frames([frames]) == frames


def test_extract_video_frames_unwraps_batched_numpy_video():
    frames = np.stack([np.asarray(frame) for frame in _frames()])
    result = worker.extract_video_frames(frames[np.newaxis, ...])
    assert len(result) == 12
    assert np.array_equal(result[0], frames[0])


def test_extract_video_frames_rejects_empty_or_single_frame_output():
    import pytest

    with pytest.raises(RuntimeError, match="at least 8"):
        worker.extract_video_frames([])
    with pytest.raises(RuntimeError, match="at least 8"):
        worker.extract_video_frames(_frames(1))


def test_motion_validation_accepts_temporally_changing_frames():
    assert worker.measure_motion(_frames()) >= 2.0
