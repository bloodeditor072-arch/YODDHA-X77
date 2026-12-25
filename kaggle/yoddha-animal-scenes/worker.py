"""Generate genuine Wan2.1 text-to-video scene clips on a Kaggle GPU.

Configure YODDHA_STORY_JSON and optionally TEST_MODE=1 before execution.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import time
from pathlib import Path
from typing import Any

MODEL_ID = "Wan-AI/Wan2.1-T2V-1.3B-Diffusers"
ROOT = Path(os.environ.get("YODDHA_OUTPUT_DIR", "/kaggle/working/yoddha-output"))
STORY = Path(os.environ.get("YODDHA_STORY_JSON", "/kaggle/input/yoddha-story/story.json"))
MANIFEST_NAME = "manifest.json"
SEED = 772077
WIDTH = 480
HEIGHT = 832
FPS = 16
FRAMES = 81
TEST_FRAMES = 81
TEST_STEPS = 8
FULL_STEPS = 20
MIN_CLIP_SECONDS = 4.8
MAX_CLIP_SECONDS = 5.5


def scene_seed(index: int) -> int:
    if index < 1:
        raise ValueError("scene index must be 1 or greater")
    return SEED + index - 1


def build_prompt(scene: dict[str, Any], identity: dict[str, Any]) -> str:
    """Retain all story character identity details in every scene prompt."""
    keys = ("name", "species", "gender", "face", "fur_colors", "body_shape", "clothes", "accessories")
    missing = [key for key in keys if not isinstance(identity.get(key), str) or not identity[key].strip()]
    if missing:
        raise ValueError("character identity missing required fields: " + ", ".join(missing))
    description = scene.get("description") if isinstance(scene, dict) else None
    if not isinstance(description, str) or not description.strip():
        raise ValueError("every scene must have a non-empty description")
    traits = "; ".join(f"{key.replace('_', ' ')}: {identity[key]}" for key in keys)
    return (f"High-end realistic 3D animated feature-film scene, cinematic physically based rendering. "
            f"Main character identity, consistent throughout every shot: {traits}. "
            f"Action and setting: {description.strip()}. "
            "Anthropomorphic animal character with a natural species-accurate animal head, expressive face, "
            "detailed groomed fur, believable human-like body proportions, dressed clothing, natural hands, "
            "clear readable gestures, grounded walking and acting, emotionally expressive eyes and mouth. "
            "Authentic Nepal environment with recognizable Nepali village homes, roads, temples, shops, "
            "mountain landscapes and culturally accurate everyday details when relevant to the scene. "
            "Cinematic global illumination, realistic materials, soft natural shadows, depth of field, "
            "film-quality lighting, smooth continuous character motion, consistent character design, "
            "same face, fur pattern, body shape and clothing in every scene. "
            "No still-image composition, no slideshow, no photoreal live-action humans, no text, no watermark.")


def validate_mp4(path: Path) -> dict[str, Any]:
    """Require ffprobe to decode MP4 metadata and report a video stream."""
    if not path.is_file() or path.stat().st_size < 1024:
        raise RuntimeError(f"MP4 output is missing or empty: {path}")
    try:
        result = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=format_name,duration:stream=codec_type,codec_name,width,height,nb_frames", "-of", "json", str(path)],
            check=True, capture_output=True, text=True, timeout=60,
        )
        metadata = json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, json.JSONDecodeError) as error:
        raise RuntimeError(f"ffprobe failed for {path}: {error}") from error
    streams = metadata.get("streams", [])
    if not any(item.get("codec_type") == "video" for item in streams):
        raise RuntimeError(f"ffprobe found no video stream in {path}")
    formats = metadata.get("format", {}).get("format_name", "")
    if "mp4" not in formats.split(",") and "mov" not in formats.split(","):
        raise RuntimeError(f"ffprobe did not identify an MP4 container for {path}")
    try:
        duration = float(metadata.get("format", {}).get("duration", 0))
    except (TypeError, ValueError):
        duration = 0
    if not MIN_CLIP_SECONDS <= duration <= MAX_CLIP_SECONDS:
        raise RuntimeError(
            f"AI scene clip duration is {duration:.3f}s; expected "
            f"{MIN_CLIP_SECONDS:.1f}-{MAX_CLIP_SECONDS:.1f}s. "
            "Rejecting short/test clips instead of stretching or looping them."
        )
    return metadata




def extract_video_frames(output: Any) -> list[Any]:
    """Normalize Diffusers frame outputs across flat and batch-wrapped versions.

    WanPipelineOutput has appeared as either a flat frame sequence, a
    batch-of-frame-sequences, or a NumPy video tensor depending on the
    Diffusers release. Always hand the actual temporal sequence to validation
    and encoding; never accidentally pass only its first frame.
    """
    import numpy as np

    frames = getattr(output, "frames", output)
    if frames is None:
        raise RuntimeError("Wan2.1 returned no video frames")
    if isinstance(frames, np.ndarray):
        if frames.ndim == 5:
            if frames.shape[0] < 1:
                raise RuntimeError("Wan2.1 returned an empty video batch")
            frames = frames[0]
        if frames.ndim != 4:
            raise RuntimeError(f"Wan2.1 returned an unsupported frame tensor shape: {frames.shape}")
        sequence = list(frames)
    elif isinstance(frames, (list, tuple)):
        sequence = list(frames)
        if sequence and isinstance(sequence[0], (list, tuple)):
            if len(sequence[0]) == 0:
                raise RuntimeError("Wan2.1 returned an empty first video sequence")
            sequence = list(sequence[0])
    else:
        raise RuntimeError(f"Wan2.1 returned an unsupported frame container: {type(frames).__name__}")
    if len(sequence) < 8:
        raise RuntimeError(
            f"Wan2.1 returned {len(sequence)} temporal frames; at least 8 are required"
        )
    return sequence


def _frame_to_uint8(frame: Any):
    """Convert PIL, NumPy, or Torch video frames to HxWx3 uint8 safely."""
    import numpy as np
    from PIL import Image

    if isinstance(frame, Image.Image):
        return np.asarray(frame.convert("RGB"), dtype=np.uint8)
    if hasattr(frame, "detach"):
        frame = frame.detach().cpu().numpy()
    arr = np.asarray(frame)
    if arr.ndim != 3:
        raise RuntimeError(f"Expected an HxWxC video frame, got shape {arr.shape}")
    # Convert channel-first tensors to channel-last when clearly identifiable.
    if arr.shape[0] in (1, 3, 4) and arr.shape[-1] not in (1, 3, 4):
        arr = np.transpose(arr, (1, 2, 0))
    if arr.shape[-1] == 1:
        arr = np.repeat(arr, 3, axis=-1)
    elif arr.shape[-1] == 4:
        arr = arr[..., :3]
    elif arr.shape[-1] != 3:
        raise RuntimeError(f"Expected 1, 3, or 4 image channels, got shape {arr.shape}")
    if np.issubdtype(arr.dtype, np.floating):
        arr = np.nan_to_num(arr, nan=0.0, posinf=1.0, neginf=0.0)
        low = float(arr.min())
        high = float(arr.max())
        if low >= 0.0 and high <= 1.0:
            arr = arr * 255.0
        elif low >= -1.0 and high <= 1.0:
            arr = (arr + 1.0) * 127.5
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    elif arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    return np.ascontiguousarray(arr)


def measure_motion(frames: list[Any]) -> float:
    """Measure temporal image change so a frozen still cannot pass as AI video."""
    import numpy as np
    from PIL import Image

    if not isinstance(frames, (list, tuple)) or len(frames) < 8:
        raise RuntimeError("AI scene has too few frames for motion validation")
    indexes = sorted(set((0, len(frames) // 4, len(frames) // 2, (3 * len(frames)) // 4, len(frames) - 1)))
    samples = []
    for index in indexes:
        frame = Image.fromarray(_frame_to_uint8(frames[index]), mode="RGB")
        samples.append(np.asarray(frame.convert("L").resize((64, 64)), dtype=np.int16))
    differences = [
        float(np.mean(np.abs(samples[i] - samples[i - 1])))
        for i in range(1, len(samples))
    ]
    score = float(np.mean(differences)) if differences else 0.0
    if score < 2.0:
        raise RuntimeError(
            f"AI scene appears frozen or nearly static (motion score {score:.3f}); refusing slideshow-like footage"
        )
    return round(score, 3)


def _write_video(frames: list[Any], destination: Path) -> None:
    """Encode normalized generated Diffusers frames into a real H.264 MP4."""
    import imageio.v2 as imageio
    normalized = [_frame_to_uint8(frame) for frame in frames]
    destination.parent.mkdir(parents=True, exist_ok=True)
    imageio.mimwrite(destination, normalized, fps=FPS, codec="libx264", quality=8,
                     pixelformat="yuv420p", macro_block_size=None, ffmpeg_log_level="error")


def run(story_path: Path = STORY, output_dir: Path = ROOT, test_mode: bool | None = None) -> list[Path]:
    import torch
    from diffusers import WanPipeline

    if not torch.cuda.is_available():
        raise RuntimeError("Kaggle GPU is unavailable. Enable an eligible NVIDIA GPU accelerator and restart.")
    story = json.loads(story_path.read_text(encoding="utf-8"))
    scenes = story.get("scenes")
    identity = story.get("character")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("story.json must contain a non-empty scenes list")
    if not isinstance(identity, dict):
        raise ValueError("story.json must contain its registered character identity")
    active_test = (os.environ.get("TEST_MODE", "0").lower() in {"1", "true", "yes"}) if test_mode is None else test_mode
    selected = scenes[:1] if active_test else scenes
    gpu = torch.cuda.get_device_properties(0)
    print(f"GPU: {gpu.name}; VRAM: {gpu.total_memory / (1024**3):.2f} GiB")
    print(f"MODEL: {MODEL_ID}; TEST_MODE: {active_test}")
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / MANIFEST_NAME
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {"model": MODEL_ID, "completed": {}}
    except (OSError, json.JSONDecodeError):
        manifest = {"model": MODEL_ID, "completed": {}}
    completed = manifest.setdefault("completed", {})

    started = time.monotonic()
    dtype = torch.float16
    pipe = WanPipeline.from_pretrained(MODEL_ID, torch_dtype=dtype)
    pipe.enable_model_cpu_offload()
    if hasattr(pipe, "vae"):
        if hasattr(pipe.vae, "enable_tiling"):
            pipe.vae.enable_tiling()
        if hasattr(pipe.vae, "enable_slicing"):
            pipe.vae.enable_slicing()
    generated: list[Path] = []
    for index, scene in enumerate(selected, 1):
        scene_started = time.monotonic()
        key = f"scene-{index:03}"
        destination = output_dir / f"{key}.mp4"
        prompt = build_prompt(scene, identity)
        frames_count = TEST_FRAMES if active_test else FRAMES
        steps = TEST_STEPS if active_test else FULL_STEPS
        fingerprint_payload = json.dumps({
            "model": MODEL_ID, "prompt": prompt, "test_mode": active_test,
            "width": WIDTH, "height": HEIGHT, "fps": FPS,
            "frames": frames_count, "steps": steps, "seed": scene_seed(index),
        }, sort_keys=True)
        fingerprint = hashlib.sha256(fingerprint_payload.encode()).hexdigest()
        if (
            completed.get(key) == fingerprint
            and destination.is_file()
            and float(manifest.get("motion_scores", {}).get(key, 0)) >= 2.0
        ):
            try:
                validate_mp4(destination)
                print(f"RESUME: validated existing moving scene {destination}")
                generated.append(destination)
                continue
            except RuntimeError:
                pass
        generator = torch.Generator(device="cuda").manual_seed(scene_seed(index))
        import ftfy
        import diffusers.pipelines.wan.pipeline_wan as wan_pipeline
        wan_pipeline.ftfy = ftfy
        result = pipe(prompt=prompt, height=HEIGHT, width=WIDTH, num_frames=frames_count,
                      num_inference_steps=steps, guidance_scale=5.0, generator=generator)
        video_frames = extract_video_frames(result)
        scene_motion_score = measure_motion(video_frames)
        _write_video(video_frames, destination)
        metadata = validate_mp4(destination)
        completed[key] = fingerprint
        manifest.update({"model": MODEL_ID, "width": WIDTH, "height": HEIGHT, "fps": FPS, "frames": frames_count, "steps": steps, "test_mode": active_test})
        manifest.setdefault("motion_scores", {})[key] = scene_motion_score
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        generated.append(destination)
        print(
            f"VALIDATED: {destination} "
            f"({metadata.get('format', {}).get('duration', '?')} sec; "
            f"{time.monotonic() - scene_started:.1f}s generation)"
        )
        del result
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    print(f"GENERATION_DURATION_SECONDS: {time.monotonic() - started:.1f}")
    print("OUTPUT_PATHS:")
    for path in generated:
        print(path)
    return generated


if __name__ == "__main__":
    run()
