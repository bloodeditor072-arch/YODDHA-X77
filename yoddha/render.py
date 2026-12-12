import json
import math
import subprocess
import wave
from pathlib import Path
from typing import Any, Callable

from yoddha.errors import PipelineError
from yoddha.subtitles import write_srt

Runner = Callable[..., subprocess.CompletedProcess]


def _concat_quote(path: Path) -> str:
    return path.resolve().as_posix().replace("'", "'\\''")


def _run(command: list[str], runner: Runner = subprocess.run) -> subprocess.CompletedProcess:
    try:
        result = runner(command, check=True, capture_output=True, text=True)
    except FileNotFoundError as error:
        raise PipelineError(f"Required media tool is unavailable: {command[0]}") from error
    except subprocess.CalledProcessError as error:
        details = error.stderr[-2000:] if error.stderr else str(error)
        raise PipelineError(f"Media command failed: {details}") from error
    return result


def media_duration(path: Path, ffprobe: str = "ffprobe", runner: Runner = subprocess.run) -> float:
    result = _run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path),
        ],
        runner,
    )
    try:
        duration = float(result.stdout.strip())
    except ValueError as error:
        raise PipelineError(f"Could not determine media duration for {path}") from error
    if not math.isfinite(duration) or duration <= 0:
        raise PipelineError(f"Media has an invalid duration: {path}")
    return duration


def _write_sound_effects(destination: Path, duration: float, cue_points: list[float]) -> None:
    sample_rate = 22050
    samples = int(duration * sample_rate)
    data = bytearray()
    for index in range(samples):
        time_seconds = index / sample_rate
        sample = 0.0
        for cue in cue_points:
            local = time_seconds - cue
            if 0 <= local < 0.35:
                envelope = (1 - local / 0.35) * min(local / 0.035, 1)
                sample += math.sin(2 * math.pi * (620 - 360 * local) * local) * envelope * 0.14
        data.extend(int(max(-1, min(1, sample)) * 32767).to_bytes(2, "little", signed=True))
    destination.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(destination), "wb") as audio:
        audio.setnchannels(1)
        audio.setsampwidth(2)
        audio.setframerate(sample_rate)
        audio.writeframes(data)


def _ffmpeg_path(path: Path) -> str:
    return str(path.resolve()).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def render_video(
    story: dict[str, Any],
    image_paths: list[Path],
    voice_path: Path,
    output_path: Path,
    ffmpeg: str = "ffmpeg",
    ffprobe: str = "ffprobe",
    runner: Runner = subprocess.run,
) -> Path:
    if not image_paths or not voice_path.is_file():
        raise PipelineError("Rendering requires at least one scene image and a voice track")
    duration = media_duration(voice_path, ffprobe, runner)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    work_directory = output_path.parent / f".{output_path.stem}-render"
    work_directory.mkdir(parents=True, exist_ok=True)
    scene_duration = duration / len(image_paths)
    scene_clips: list[Path] = []
    for index, image in enumerate(image_paths):
        if not image.is_file():
            raise PipelineError(f"Scene image is missing: {image}")
        clip = work_directory / f"scene-{index:03}.mp4"
        _run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-loop",
                "1",
                "-framerate",
                "30",
                "-t",
                f"{scene_duration:.3f}",
                "-i",
                str(image),
                "-vf",
                "scale=1080:1920:force_original_aspect_ratio=increase,"
                "crop=1080:1920,fps=30,format=yuv420p",
                "-an",
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "25",
                str(clip),
            ],
            runner,
        )
        scene_clips.append(clip)
    concat_file = work_directory / "scenes.txt"
    concat_file.write_text(
        "".join(f"file '{_concat_quote(path)}'\n" for path in scene_clips),
        encoding="utf-8",
    )
    silent_video = work_directory / "silent.mp4"
    _run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_file),
            "-c",
            "copy",
            str(silent_video),
        ],
        runner,
    )

    music = work_directory / "music.wav"
    _run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=196:duration={duration:.3f}",
            "-af",
            f"volume=0.035,afade=t=in:st=0:d=1.5,afade=t=out:st={max(duration - 1.5, 0):.3f}:d=1.5",
            "-c:a",
            "pcm_s16le",
            str(music),
        ],
        runner,
    )
    effects = work_directory / "effects.wav"
    _write_sound_effects(effects, duration, [scene_duration * index for index in range(1, len(image_paths))])
    subtitles = output_path.with_suffix(".srt")
    write_srt(story["narration"], duration, subtitles)
    subtitle_filter = (
        f"subtitles='{_ffmpeg_path(subtitles)}':"
        "force_style='FontName=Noto Sans Devanagari,FontSize=22,"
        "PrimaryColour=&H00FFFFFF,OutlineColour=&H00000000,"
        "BorderStyle=1,Outline=2,Alignment=2,MarginV=100'"
    )
    audio_filter = (
        "[1:a]volume=1[voice];[2:a]volume=0.8[music];[3:a]volume=0.7[effects];"
        "[voice][music][effects]amix=inputs=3:duration=first:dropout_transition=2[a]"
    )
    _run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(silent_video),
            "-i",
            str(voice_path),
            "-i",
            str(music),
            "-i",
            str(effects),
            "-vf",
            subtitle_filter,
            "-filter_complex",
            audio_filter,
            "-map",
            "0:v:0",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-movflags",
            "+faststart",
            "-shortest",
            str(output_path),
        ],
        runner,
    )
    return output_path


def validate_video(
    video_path: Path,
    ffprobe: str = "ffprobe",
    runner: Runner = subprocess.run,
    max_duration: float = 600,
) -> dict[str, Any]:
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise PipelineError(f"Rendered video is missing or empty: {video_path}")
    result = _run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,width,height",
            "-show_entries",
            "format=duration,size",
            "-of",
            "json",
            str(video_path),
        ],
        runner,
    )
    try:
        metadata = json.loads(result.stdout)
        streams = metadata["streams"]
        details = metadata["format"]
        duration = float(details["duration"])
    except (KeyError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise PipelineError(f"Could not read rendered video metadata: {video_path}") from error
    video_streams = [stream for stream in streams if stream.get("codec_type") == "video"]
    audio_streams = [stream for stream in streams if stream.get("codec_type") == "audio"]
    if not video_streams or not audio_streams:
        raise PipelineError("Rendered video must contain both video and audio streams")
    if (video_streams[0].get("width"), video_streams[0].get("height")) != (1080, 1920):
        raise PipelineError("Rendered video must be portrait 1080x1920")
    if not 0 < duration <= max_duration:
        raise PipelineError(f"Rendered duration {duration:.2f}s is outside the allowed range")
    if video_path.stat().st_size < 1024:
        raise PipelineError("Rendered video is unexpectedly small")
    return {"duration": duration, "size": video_path.stat().st_size, "streams": len(streams)}
