import json
import math
import re
import subprocess
import wave
from fractions import Fraction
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


def _write_background_music(destination: Path, duration: float) -> None:
    sample_rate = 22050
    samples = int(duration * sample_rate)
    progression = [
        (130.81, 164.81, 196.00),
        (110.00, 130.81, 164.81),
        (87.31, 110.00, 130.81),
        (98.00, 123.47, 146.83),
    ]
    data = bytearray()
    for index in range(samples):
        time_seconds = index / sample_rate
        chord = progression[int(time_seconds // 4) % len(progression)]
        beat = int(time_seconds) % 4
        local_beat = time_seconds % 1
        note = chord[(0, 1, 2, 1)[beat]]
        pluck = min(local_beat / 0.04, 1) * math.exp(-local_beat * 1.7)
        fade = min(1, time_seconds / 1.5, max(duration - time_seconds, 0) / 1.5)
        tone = (
            0.055 * math.sin(2 * math.pi * note * time_seconds) * pluck
            + 0.018 * math.sin(2 * math.pi * chord[0] * time_seconds)
        )
        sample = max(-1, min(1, tone * max(0, fade)))
        data.extend(int(sample * 32767).to_bytes(2, "little", signed=True))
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
    require_video_only: bool = False,
    orientation: str = "landscape",
) -> Path:
    if orientation not in {"landscape", "portrait"}:
        raise PipelineError("Video orientation must be landscape or portrait")
    width, height = (1920, 1080) if orientation == "landscape" else (1080, 1920)
    scale_width, scale_height = (2134, 1200) if orientation == "landscape" else (1200, 2134)
    if not image_paths or not voice_path.is_file():
        raise PipelineError("Rendering requires at least one scene image and a voice track")

    video_suffixes = {".mp4", ".mov", ".m4v", ".webm"}
    image_suffixes = {".png", ".jpg", ".jpeg", ".webp"}
    for index, source in enumerate(image_paths, start=1):
        suffix = source.suffix.lower()
        if suffix not in video_suffixes | image_suffixes:
            raise PipelineError(f"Scene {index} has an unsupported input type: {source}")
        if require_video_only and suffix in image_suffixes:
            raise PipelineError(
                f"Production movie requires moving video for scene {index}; still images/slideshows are not accepted: {source}"
            )
        if require_video_only and suffix in video_suffixes:
            probe = _run(
                [
                    ffprobe, "-v", "error",
                    "-select_streams", "v:0",
                    "-show_entries", "stream=codec_type",
                    "-of", "json", str(source),
                ],
                runner,
            )
            try:
                streams = json.loads(probe.stdout).get("streams", [])
            except (TypeError, json.JSONDecodeError) as error:
                raise PipelineError(
                    f"Scene {index} has invalid video metadata: {source}"
                ) from error

            if not streams or streams[0].get("codec_type") != "video":
                raise PipelineError(
                    f"Scene {index} contains no usable video stream: {source}"
                )

    duration = media_duration(voice_path, ffprobe, runner)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    work_directory = output_path.parent / f".{output_path.stem}-render"
    work_directory.mkdir(parents=True, exist_ok=True)
    frame_rate = 30
    total_frames = max(1, round(duration * frame_rate))
    scene_duration = duration / len(image_paths)
    scene_clips: list[Path] = []
    for index, image in enumerate(image_paths):
        if not image.is_file():
            raise PipelineError(f"Scene image is missing: {image}")
        clip = work_directory / f"scene-{index:03}.mp4"
        is_video = image.suffix.lower() in video_suffixes
        if is_video:
            source_duration = media_duration(image, ffprobe, runner)
            if source_duration + 0.15 < scene_duration:
                raise PipelineError(
                    f"Scene {index + 1} is only {source_duration:.2f}s but needs "
                    f"{scene_duration:.2f}s; refusing to loop or freeze a short clip"
                )
        start_frame = round(index * total_frames / len(image_paths))
        end_frame = round((index + 1) * total_frames / len(image_paths))
        clip_frames = max(1, end_frame - start_frame)

        command = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y"
        ]

        if is_video:
            # Play each generated clip once. Never loop a short clip to fake a feature-length movie.
            command += ["-i", str(image)]
        else:
            command += ["-loop", "1", "-framerate", str(frame_rate), "-i", str(image)]

        command += [
            "-frames:v", str(clip_frames),
            "-vf",
            (f"scale={scale_width}:{scale_height}:force_original_aspect_ratio=increase,crop={scale_width}:{scale_height},"
             f"zoompan=z='min(zoom+0.0005,1.12)':x='iw/2-(iw/zoom/2)+sin(on/45)*18':"
             f"y='ih/2-(ih/zoom/2)+cos(on/60)*18':d=1:s={width}x{height}:fps=30,format=yuv420p"
             if not is_video else
             f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},fps=30,format=yuv420p"),
            "-an", "-c:v", "libx264", "-threads", "2",
            "-preset", "veryfast", "-crf", "25",
            str(clip),
        ]

        _run(command, runner)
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
    _write_background_music(music, duration)
    effects = work_directory / "effects.wav"
    _write_sound_effects(effects, duration, [scene_duration * index for index in range(1, len(image_paths))])
    # Keep the picture clean: do not burn subtitles into cinematic footage.
    audio_filter = (
        "[1:a]volume=1[voice];[2:a]volume=0.8[music];[3:a]volume=0.7[effects];"
        "[voice][music][effects]amix=inputs=3:duration=first:dropout_transition=2,"
        "loudnorm=I=-16:LRA=11:TP=-1.5[a]"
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
            "-filter_complex",
            audio_filter,
            "-map",
            "0:v:0",
            "-map",
            "[a]",
            "-c:v",
            "libx264",
            "-threads",
            "2",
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
    max_duration: float = 900,
    ffmpeg: str = "ffmpeg",
    min_duration: float = 0,
    orientation: str = "landscape",
) -> dict[str, Any]:
    if orientation not in {"landscape", "portrait"}:
        raise PipelineError("Video orientation must be landscape or portrait")
    expected_dimensions = (1920, 1080) if orientation == "landscape" else (1080, 1920)
    if not video_path.is_file() or video_path.stat().st_size == 0:
        raise PipelineError(f"Rendered video is missing or empty: {video_path}")
    result = _run(
        [
            ffprobe,
            "-v",
            "error",
            "-show_entries",
            "stream=codec_type,codec_name,width,height,duration,avg_frame_rate,sample_rate,channels",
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
    video_stream = video_streams[0]
    audio_stream = audio_streams[0]
    if video_stream.get("codec_name") != "h264" or audio_stream.get("codec_name") != "aac":
        raise PipelineError("Rendered video must use H.264 video and AAC audio")
    if (video_stream.get("width"), video_stream.get("height")) != expected_dimensions:
        raise PipelineError(
            f"Rendered video must be {orientation} {expected_dimensions[0]}x{expected_dimensions[1]}"
        )
    if not min_duration <= duration <= max_duration:
        raise PipelineError(
            f"Rendered duration {duration:.2f}s is outside the allowed range "
            f"({min_duration:.0f}–{max_duration:.0f}s)"
        )
    try:
        frame_rate = float(Fraction(video_stream["avg_frame_rate"]))
        audio_duration = float(audio_stream["duration"])
        sample_rate = int(audio_stream["sample_rate"])
        channels = int(audio_stream["channels"])
    except (KeyError, TypeError, ValueError, ZeroDivisionError) as error:
        raise PipelineError("Rendered video is missing valid frame-rate or audio metadata") from error
    if frame_rate < 24:
        raise PipelineError(f"Rendered frame rate {frame_rate:g} fps is below 24 fps")
    if abs(audio_duration - duration) > 1:
        raise PipelineError("Rendered audio and video durations differ by more than one second")
    if sample_rate < 22050 or channels < 1:
        raise PipelineError("Rendered audio has an unsupported sample rate or channel count")
    if video_path.stat().st_size < 1024:
        raise PipelineError("Rendered video is unexpectedly small")
    _run(
        [ffmpeg, "-hide_banner", "-v", "error", "-xerror", "-i", str(video_path), "-f", "null", "-"],
        runner,
    )
    volume_result = _run(
        [
            ffmpeg,
            "-hide_banner",
            "-nostats",
            "-i",
            str(video_path),
            "-map",
            "0:a:0",
            "-af",
            "volumedetect",
            "-f",
            "null",
            "-",
        ],
        runner,
    )
    mean_match = re.search(r"mean_volume:\s*(-inf|-?\d+(?:\.\d+)?)\s*dB", volume_result.stderr)
    peak_match = re.search(r"max_volume:\s*(-inf|-?\d+(?:\.\d+)?)\s*dB", volume_result.stderr)
    if not mean_match or not peak_match:
        raise PipelineError("Could not measure the rendered audio level")
    mean_volume = float("-inf") if mean_match.group(1) == "-inf" else float(mean_match.group(1))
    peak_volume = float("-inf") if peak_match.group(1) == "-inf" else float(peak_match.group(1))
    if mean_volume < -50:
        raise PipelineError(f"Rendered audio is silent or too quiet (mean {mean_volume:g} dB)")
    if peak_volume > 0.5:
        raise PipelineError(f"Rendered audio is clipping (peak {peak_volume:g} dB)")
    return {
        "duration": duration,
        "size": video_path.stat().st_size,
        "streams": len(streams),
        "frame_rate": frame_rate,
        "audio_mean_db": mean_volume,
        "audio_peak_db": peak_volume,
    }
