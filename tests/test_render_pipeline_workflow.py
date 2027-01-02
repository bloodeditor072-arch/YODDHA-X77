import json
import array
import subprocess
import wave
from pathlib import Path

import pytest

from yoddha.config import Settings
from yoddha.errors import PipelineError
from yoddha import cli, pipeline, render
from yoddha.text import subtitle_lines


def test_generated_music_and_transition_effects_are_valid_audio(tmp_path):
    duration = 3
    music = tmp_path / "music.wav"
    effects = tmp_path / "effects.wav"
    render._write_background_music(music, duration)
    render._write_sound_effects(effects, duration, [1.0])

    with wave.open(str(music), "rb") as audio:
        assert audio.getframerate() == 22050
        assert audio.getnframes() == 22050 * duration
        music_samples = array.array("h", audio.readframes(audio.getnframes()))
    assert max(map(abs, music_samples[2205:])) > 100

    with wave.open(str(effects), "rb") as audio:
        assert audio.getnframes() == 22050 * duration
        effect_samples = array.array("h", audio.readframes(audio.getnframes()))
    assert not any(effect_samples[: int(0.9 * 22050)])
    assert max(map(abs, effect_samples[int(1.05 * 22050) : int(1.2 * 22050)])) > 100


def test_srt_uses_utf8_and_timed_cues(tmp_path):
    srt = tmp_path / "story.srt"
    render.write_srt("नेपालमा कथा।", 3, srt)
    content = srt.read_text(encoding="utf-8")
    assert "नेपालमा कथा।" in content
    assert "00:00:00,000 --> 00:00:03,000" in content


def test_srt_keeps_nepali_words_intact_and_ends_at_audio_duration(tmp_path):
    narration = "नेपालमा राम्रो कथा। " * 8
    expected_lines = subtitle_lines(narration)
    subtitle_file = tmp_path / "long-story.srt"
    render.write_srt(narration, 12, subtitle_file)
    cues = subtitle_file.read_text(encoding="utf-8").strip().split("\n\n")
    cue_lines = [cue.splitlines()[2] for cue in cues]
    assert cue_lines == expected_lines
    assert " ".join(cue_lines) == narration.strip()
    assert cues[-1].splitlines()[1].endswith("00:00:12,000")


def test_srt_rejects_empty_text_and_nonpositive_duration(tmp_path):
    with pytest.raises(ValueError, match="text and a positive duration"):
        render.write_srt("", 1, tmp_path / "empty.srt")
    with pytest.raises(ValueError, match="text and a positive duration"):
        render.write_srt("नेपाली कथा", 0, tmp_path / "zero.srt")


def test_render_creates_landscape_video_without_burned_in_subtitles(tmp_path):
    image = tmp_path / "scene.png"
    image.write_bytes(b"image")
    voice = tmp_path / "voice.wav"
    voice.write_bytes(b"audio")
    output = tmp_path / "video.mp4"
    commands = []

    def fake_runner(command, **kwargs):
        commands.append(command)
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(command, 0, stdout="5\n", stderr="")
        target = Path(command[-1])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"generated")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    result = render.render_video(
        {"narration": "नेपाली कथा।"},
        [image],
        voice,
        output,
        runner=fake_runner,
    )
    assert result == output
    assert output.exists()
    assert not output.with_suffix(".srt").exists()
    final_command = commands[-1]
    assert "subtitles=" not in " ".join(final_command)
    assert "-vf" not in final_command
    assert "amix=inputs=3" in final_command[final_command.index("-filter_complex") + 1]
    assert "loudnorm=I=-16" in final_command[final_command.index("-filter_complex") + 1]


def test_short_render_uses_portrait_9_16_output(tmp_path):
    image = tmp_path / "scene.png"
    image.write_bytes(b"image")
    voice = tmp_path / "voice.wav"
    voice.write_bytes(b"audio")
    output = tmp_path / "short.mp4"
    commands = []

    def fake_runner(command, **kwargs):
        commands.append(command)
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(command, 0, stdout="5\\n", stderr="")
        target = Path(command[-1])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"generated")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    render.render_video({"narration": "नेपाली कथा।"}, [image], voice, output,
                        runner=fake_runner, orientation="portrait")
    scene_command = next(command for command in commands if "-loop" in command)
    assert "1080x1920" in scene_command[scene_command.index("-vf") + 1]


def test_preview_render_turns_stills_into_ken_burns_clips(tmp_path):
    photo = tmp_path / "scene.jpg"
    photo.write_bytes(b"photo")
    voice = tmp_path / "voice.wav"
    voice.write_bytes(b"audio")
    output = tmp_path / "video.mp4"

    commands = []
    def fake_runner(command, **kwargs):
        commands.append(command)
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(command, 0, stdout="5\n", stderr="")
        target = Path(command[-1])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"generated")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
    render.render_video({"narration": "नेपाली कथा।"}, [photo], voice, output,
                        runner=fake_runner)
    still_command = next(command for command in commands if "-loop" in command)
    assert "zoompan=" in still_command[still_command.index("-vf") + 1]
    assert "1920x1080" in still_command[still_command.index("-vf") + 1]
    assert "-frames:v" in still_command


def test_production_render_keeps_video_scene_support(tmp_path):
    video, voice = tmp_path / "scene.mp4", tmp_path / "voice.wav"
    video.write_bytes(b"video")
    voice.write_bytes(b"audio")
    commands = []
    def fake_runner(command, **kwargs):
        commands.append(command)
        if command[0] == "ffprobe" and "-select_streams" in command:
            return subprocess.CompletedProcess(command, 0, stdout='{"streams":[{"codec_type":"video"}]}', stderr="")
        if command[0] == "ffprobe":
            return subprocess.CompletedProcess(command, 0, stdout="5\n", stderr="")
        Path(command[-1]).parent.mkdir(parents=True, exist_ok=True)
        Path(command[-1]).write_bytes(b"generated")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
    render.render_video({"narration": "कथा"}, [video], voice, tmp_path / "out.mp4",
                        runner=fake_runner, require_video_only=True)
    assert not any("-stream_loop" in command for command in commands)


def test_render_rejects_missing_and_invalid_scene_inputs(tmp_path):
    voice = tmp_path / "voice.wav"
    voice.write_bytes(b"audio")
    with pytest.raises(PipelineError, match="unsupported input type"):
        render.render_video({"narration": "कथा"}, [tmp_path / "scene.gif"], voice, tmp_path / "out.mp4")
    missing = tmp_path / "missing.png"
    with pytest.raises(PipelineError, match="missing"):
        render.render_video({"narration": "कथा"}, [missing], voice, tmp_path / "out.mp4",
                            runner=lambda command, **kwargs: subprocess.CompletedProcess(command, 0, stdout="5\n", stderr=""))


def test_video_validation_requires_landscape_video_and_audio(tmp_path):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"x" * 2048)
    metadata = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "30/1",
                "duration": "30.0",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "sample_rate": "44100",
                "channels": 1,
                "duration": "30.0",
            },
        ],
        "format": {"duration": "30.0", "size": str(video.stat().st_size)},
    }

    def fake_runner(command, **kwargs):
        if command[0] == "ffmpeg" and "volumedetect" in command:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="",
                stderr="mean_volume: -20.0 dB\nmax_volume: -3.0 dB\n",
            )
        if command[0] == "ffmpeg":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(metadata), stderr="")

    assert render.validate_video(video, runner=fake_runner)["duration"] == 30
    metadata["streams"].pop()
    with pytest.raises(PipelineError, match="both video and audio"):
        render.validate_video(video, runner=fake_runner)


def test_video_validation_accepts_portrait_short_video(tmp_path):
    video = tmp_path / "short.mp4"
    video.write_bytes(b"x" * 2048)
    metadata = {
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 1080, "height": 1920,
             "avg_frame_rate": "30/1", "duration": "90.0"},
            {"codec_type": "audio", "codec_name": "aac", "sample_rate": "44100", "channels": 1,
             "duration": "90.0"},
        ],
        "format": {"duration": "90.0", "size": str(video.stat().st_size)},
    }

    def fake_runner(command, **kwargs):
        if command[0] == "ffmpeg" and "volumedetect" in command:
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="mean_volume: -20 dB\\nmax_volume: -2 dB")
        if command[0] == "ffmpeg":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(metadata), stderr="")

    assert render.validate_video(video, runner=fake_runner, max_duration=135,
                                 min_duration=75, orientation="portrait")["duration"] == 90


def test_video_validation_rejects_wrong_dimensions(tmp_path):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"x" * 2048)
    metadata = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1080,
                "height": 1920,
                "avg_frame_rate": "30/1",
                "duration": "30.0",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "sample_rate": "44100",
                "channels": 1,
                "duration": "30.0",
            },
        ],
        "format": {"duration": "30.0", "size": str(video.stat().st_size)},
    }
    def runner(command, **kwargs):
        if command[0] == "ffmpeg" and "volumedetect" in command:
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="mean_volume: -20 dB\nmax_volume: -2 dB")
        if command[0] == "ffmpeg":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(metadata), stderr="")
    with pytest.raises(PipelineError, match="landscape 1920x1080"):
        render.validate_video(video, runner=runner)


def test_video_validation_rejects_silent_audio(tmp_path):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"x" * 2048)
    metadata = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "30/1",
                "duration": "30.0",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "sample_rate": "44100",
                "channels": 1,
                "duration": "30.0",
            },
        ],
        "format": {"duration": "30.0", "size": str(video.stat().st_size)},
    }

    def runner(command, **kwargs):
        if command[0] == "ffmpeg" and "volumedetect" in command:
            return subprocess.CompletedProcess(
                command,
                0,
                stdout="",
                stderr="mean_volume: -inf dB\nmax_volume: -inf dB\n",
            )
        if command[0] == "ffmpeg":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(metadata), stderr="")

    with pytest.raises(PipelineError, match="silent or too quiet"):
        render.validate_video(video, runner=runner)


def test_video_validation_fails_on_decode_error(tmp_path):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"x" * 2048)
    metadata = {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "30/1",
                "duration": "30.0",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "sample_rate": "44100",
                "channels": 1,
                "duration": "30.0",
            },
        ],
        "format": {"duration": "30.0", "size": str(video.stat().st_size)},
    }

    def runner(command, **kwargs):
        if command[0] == "ffmpeg":
            raise subprocess.CalledProcessError(1, command, stderr="corrupt frame")
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(metadata), stderr="")

    with pytest.raises(PipelineError, match="Media command failed"):
        render.validate_video(video, runner=runner)


def test_dry_run_never_publishes_or_calls_providers(monkeypatch, tmp_path):
    settings = Settings.from_env({"OUTPUT_DIRECTORY": str(tmp_path)}, dry_run=True)
    monkeypatch.setattr(
        pipeline,
        "_create_dry_run_assets",
        lambda settings: (tmp_path, [], tmp_path / "voice.wav"),
    )
    monkeypatch.setattr(pipeline, "render_video", lambda *args, **kwargs: tmp_path / "preview.mp4")
    monkeypatch.setattr(pipeline, "validate_video", lambda *args, **kwargs: {"duration": 5})
    result = pipeline.run_pipeline(settings)
    assert result["status"] == "dry_run_validated"
    assert result["published"] is False
    with pytest.raises(PipelineError, match="cannot publish"):
        pipeline.run_pipeline(settings, publish=True)


def test_cli_defaults_to_no_publication(monkeypatch):
    observed = {}
    settings = Settings.from_env({}, dry_run=False)
    monkeypatch.setattr(cli.Settings, "from_env", lambda dry_run=False: settings)
    monkeypatch.setattr(
        cli,
        "run_pipeline",
        lambda value, publish=False: observed.update(settings=value, publish=publish) or {"status": "published"},
    )
    assert cli.main([]) == 0
    assert observed == {"settings": settings, "publish": False}
    assert settings.dry_run is False


def test_upload_retry_without_remote_id_is_blocked(tmp_path):
    store = pipeline.StateStore(tmp_path / "state")
    store.update_upload("digest", "youtube", {"status": "in_progress"})
    with pytest.raises(PipelineError, match="could duplicate"):
        pipeline._upload_once(store, "digest", "youtube", lambda existing: pytest.fail("retry"))


def _publishing_settings(tmp_path):
    client_secrets = tmp_path / "youtube-client.json"
    client_secrets.write_text(
        json.dumps({"installed": {"client_id": "client", "client_secret": "secret"}}),
        encoding="utf-8",
    )
    token_file = tmp_path / "youtube-token.json"
    token_file.write_text(json.dumps({"refresh_token": "refresh"}), encoding="utf-8")
    return Settings.from_env(
        {
            "OPENAI_API_KEY": "test-key",
            "PEXELS_API_KEY": "test-key",
            "ELEVENLABS_API_KEY": "test-key",
            "ELEVENLABS_VOICE_ID": "test-voice",
            "YOUTUBE_CLIENT_SECRETS": str(client_secrets),
            "YOUTUBE_TOKEN": str(token_file),
            "YOUTUBE_CHANNEL_ID": "channel-id",
            "OUTPUT_DIRECTORY": str(tmp_path / "output"),
            "STATE_DIRECTORY": str(tmp_path / "state"),
        }
    )


def test_youtube_upload_retry_reuses_existing_video_id(monkeypatch, tmp_path):
    settings = _publishing_settings(tmp_path)
    store = pipeline.StateStore(settings.state_directory)
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    digest = pipeline.content_hash(video)
    store.update_upload(
        digest, "youtube",
        {"status": "uploaded_unverified", "video_id": "existing-youtube-id"},
    )
    monkeypatch.setattr(pipeline, "build_youtube_service", lambda *args: object())
    observed = {}

    def fake_upload(service, path, title, description, **kwargs):
        observed.update(kwargs)
        return {
            "video_id": kwargs["existing_video_id"],
            "status": "uploaded",
            "privacy_status": "public",
        }

    monkeypatch.setattr(pipeline, "upload_youtube", fake_upload)
    result = pipeline._publish_youtube(
        settings, store,
        {"title": "नेपाली कथा", "category": "कथा"},
        video,
    )
    assert observed["existing_video_id"] == "existing-youtube-id"
    assert result["status"] == "uploaded"
    assert store.uploads()[digest]["youtube"]["status"] == "uploaded"



def test_youtube_incomplete_upload_without_video_id_is_blocked(tmp_path):
    settings = _publishing_settings(tmp_path)
    store = pipeline.StateStore(settings.state_directory)
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    digest = pipeline.content_hash(video)
    store.update_upload(digest, "youtube", {"status": "uploading"})

    with pytest.raises(PipelineError, match="no verified video ID"):
        pipeline._publish_youtube(
            settings, store,
            {"title": "कथा", "category": "नेपाली कथा"},
            video,
        )



def test_uploaded_youtube_state_without_video_id_is_blocked(tmp_path):
    settings = _publishing_settings(tmp_path)
    store = pipeline.StateStore(settings.state_directory)
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    digest = pipeline.content_hash(video)
    store.update_upload(digest, "youtube", {"status": "uploaded"})

    with pytest.raises(PipelineError, match="no verified video ID"):
        pipeline._publish_youtube(
            settings, store,
            {"title": "कथा", "category": "नेपाली कथा"},
            video,
        )



def test_production_pipeline_rejects_stock_fallback(monkeypatch, tmp_path):
    settings = Settings.from_env({
        "OUTPUT_DIRECTORY": str(tmp_path / "output"),
        "STATE_DIRECTORY": str(tmp_path / "state"),
        "IMAGE_FALLBACK": "stock",
    })
    monkeypatch.setattr(
        pipeline, "fetch_trending_topics",
        lambda limit: pytest.fail("stock fallback must be rejected before story generation"),
    )
    with pytest.raises(PipelineError, match="Stock footage fallback is disabled"):
        pipeline.run_pipeline(settings)


def test_pipeline_uses_local_shutter_with_registered_character_prompt(monkeypatch, tmp_path):
    settings = Settings.from_env({
        "OUTPUT_DIRECTORY": str(tmp_path / "output"),
        "STATE_DIRECTORY": str(tmp_path / "state"),
        "VIDEO_PROVIDER": "shutter",
        "OPENAI_API_KEY": "test-key",
    })
    identity = pipeline.generate_local_story("लोककथा")["character"]
    story = {
        "id": "shutter-story", "created_at": "now", "category": "लोककथा",
        "title": "कथा", "narration": "यो मौलिक कथा हो।",
        "character": identity, "scenes": [{"description": "crosses a mountain bridge"}],
    }
    monkeypatch.setattr(pipeline, "fetch_trending_topics", lambda limit: [])
    monkeypatch.setattr(pipeline, "_generate_long_ai_story", lambda *args: story)
    monkeypatch.setattr(pipeline, "generate_motion_scenes", lambda *args: [{"description": "The red panda crosses a mountain bridge carrying her mother's bag, camera follows the walking action, warm morning light illuminates the scene."} for _ in range(96)])
    monkeypatch.setattr(pipeline, "edge_voice", lambda text, destination, **kwargs: destination.write_bytes(b"voice"))
    monkeypatch.setattr(pipeline, "media_duration", lambda *args, **kwargs: 570.0)
    monkeypatch.setattr(
        pipeline, "_run_media",
        lambda command: Path(command[-1]).write_bytes(b"thumbnail" * 200),
    )
    generated = []
    class Provider:
        def __init__(self, executable, model, ffprobe):
            assert executable == "shutter"
            assert model == "wan2.1-t2v-1.3b-8bit"
        def generate(self, prompt, destination):
            generated.append((prompt, destination))
            destination.write_bytes(b"generated mp4")
    monkeypatch.setattr(pipeline, "ShutterVideoProvider", Provider)
    monkeypatch.setattr(pipeline, "render_video", lambda story_data, clips, voice, output, *args, **kwargs: output.write_bytes(b"rendered"))
    monkeypatch.setattr(pipeline, "validate_video", lambda *args, **kwargs: {"duration": 30})
    result = pipeline.run_pipeline(settings)
    assert result["status"] == "validated"
    assert len(generated) == 96
    prompt, clip = generated[0]
    assert str(tmp_path / "output/shutter-story/scene-001.mp4") == str(clip)
    for value in identity.values():
        assert value in prompt
    assert "crosses a mountain bridge" in prompt



def test_youtube_credentials_are_checked_before_story_generation(monkeypatch, tmp_path):
    settings = Settings.from_env({
        "OUTPUT_DIRECTORY": str(tmp_path / "output"),
        "STATE_DIRECTORY": str(tmp_path / "state"),
        "YOUTUBE_CLIENT_SECRETS": str(tmp_path / "missing-client.json"),
    })
    monkeypatch.setattr(
        pipeline, "generate_trend_story",
        lambda *args: pytest.fail("story generation must not run without YouTube OAuth"),
    )

    with pytest.raises(PipelineError, match="YouTube OAuth client file missing"):
        pipeline.run_pipeline(settings, publish=True)


def test_youtube_authorized_token_is_required_before_production_output(tmp_path):
    client_secrets = tmp_path / "youtube-client.json"
    client_secrets.write_text("{}", encoding="utf-8")
    settings = Settings.from_env({
        "OUTPUT_DIRECTORY": str(tmp_path / "output"),
        "STATE_DIRECTORY": str(tmp_path / "state"),
        "YOUTUBE_CLIENT_SECRETS": str(client_secrets),
        "YOUTUBE_TOKEN": str(tmp_path / "missing-token.json"),
        "YOUTUBE_CHANNEL_ID": "channel-id",
    })

    with pytest.raises(PipelineError, match="authorized-user token missing"):
        pipeline.run_pipeline(settings, publish=True)

    assert not settings.output_directory.exists()
    assert not settings.state_directory.exists()


def test_publish_requires_expected_channel_id_before_production_output(tmp_path):
    client_secrets = tmp_path / "youtube-client.json"
    client_secrets.write_text("{}", encoding="utf-8")
    token = tmp_path / "youtube-token.json"
    token.write_text(json.dumps({"refresh_token": "refresh"}), encoding="utf-8")
    settings = Settings.from_env({
        "OUTPUT_DIRECTORY": str(tmp_path / "output"),
        "STATE_DIRECTORY": str(tmp_path / "state"),
        "YOUTUBE_CLIENT_SECRETS": str(client_secrets),
        "YOUTUBE_TOKEN": str(token),
    })

    with pytest.raises(PipelineError, match="YOUTUBE_CHANNEL_ID is not configured"):
        pipeline.run_pipeline(settings, publish=True)

    assert not settings.output_directory.exists()
    assert not settings.state_directory.exists()


def test_production_fails_closed_when_ai_story_provider_is_missing(monkeypatch, tmp_path):
    settings = Settings.from_env({
        "OUTPUT_DIRECTORY": str(tmp_path / "output"),
        "STATE_DIRECTORY": str(tmp_path / "state"),
    })
    monkeypatch.setattr(pipeline, "fetch_trending_topics", lambda limit: [])
    monkeypatch.setattr(
        pipeline, "generate_local_story",
        lambda *args: pytest.fail("local story fallback must never run in production"),
    )
    with pytest.raises(PipelineError, match="OPENAI_API_KEY is required"):
        pipeline.run_pipeline(settings)


def test_production_fails_closed_when_ai_story_generation_errors(monkeypatch, tmp_path):
    settings = Settings.from_env({
        "OUTPUT_DIRECTORY": str(tmp_path / "output"),
        "STATE_DIRECTORY": str(tmp_path / "state"),
        "OPENAI_API_KEY": "test-key",
    })
    monkeypatch.setattr(pipeline, "fetch_trending_topics", lambda limit: [])
    monkeypatch.setattr(
        pipeline, "_generate_long_ai_story",
        lambda *args: (_ for _ in ()).throw(RuntimeError("provider rejected request")),
    )
    monkeypatch.setattr(
        pipeline, "generate_local_story",
        lambda *args: pytest.fail("local story fallback must never run in production"),
    )
    with pytest.raises(PipelineError, match="AI story generation failed"):
        pipeline.run_pipeline(settings)


def test_kaggle_credentials_fail_before_creating_production_output(monkeypatch, tmp_path):
    settings = Settings.from_env({
        "OUTPUT_DIRECTORY": str(tmp_path / "output"),
        "STATE_DIRECTORY": str(tmp_path / "state"),
        "VIDEO_PROVIDER": "kaggle",
        "STORY_PROVIDER": "offline",
    })
    monkeypatch.delenv("KAGGLE_USERNAME", raising=False)
    monkeypatch.delenv("KAGGLE_KEY", raising=False)

    with pytest.raises(PipelineError, match="Kaggle GPU generation is not configured"):
        pipeline.run_pipeline(settings)

    assert not settings.output_directory.exists()
    assert not settings.state_directory.exists()


def test_duplicate_story_is_rejected_before_voice_images_or_render(monkeypatch, tmp_path):
    settings = Settings.from_env({
        "OUTPUT_DIRECTORY": str(tmp_path / "output"),
        "STATE_DIRECTORY": str(tmp_path / "state"),
        "OPENAI_API_KEY": "test-key",
    })
    store = pipeline.StateStore(settings.state_directory)
    narration = "गाउँमा, राम्रो कथा।"
    store.record_story({
        "id": "previous",
        "category": "नेपाली कथा",
        "fingerprint": pipeline.story_fingerprint(narration),
    })
    story = {
        "id": "duplicate",
        "created_at": "now",
        "category": "नेपाली कथा",
        "title": "फरक शीर्षक",
        "narration": "गाउँमा राम्रो कथा!",
        "scenes": [{"description": "नेपालको गाउँ"}],
    }
    monkeypatch.setattr(pipeline, "fetch_trending_topics", lambda limit: [])
    monkeypatch.setattr(pipeline, "_generate_long_ai_story", lambda *args: story)
    monkeypatch.setattr(
        pipeline, "edge_voice",
        lambda *args: pytest.fail("duplicate story must not reach voice generation"),
    )

    with pytest.raises(PipelineError, match="duplicates previously recorded"):
        pipeline.run_pipeline(settings)
    assert len(store.history()) == 1



def test_workflow_has_guarded_manual_free_only_production():
    workflow = Path(".github/workflows/production.yml").read_text(encoding="utf-8")
    assert "workflow_dispatch:" in workflow
    assert "schedule:" in workflow
    assert '- cron: "15 2 * * *"' in workflow
    assert "push:" not in workflow
    assert "free_only:" in workflow
    assert "video_mode:" in workflow
    assert "default: short" in workflow
    assert "inputs.video_mode == 'short'" in workflow
    assert "allow_paid_compute:" not in workflow
    assert "OPENAI_API_KEY" not in workflow
    assert "default: false" in workflow
    assert "if: github.event_name == 'workflow_dispatch' && inputs.free_only == true" in workflow
    assert "github.event_name == 'schedule' || github.event_name == 'workflow_dispatch'" in workflow
    assert "STORY_PROVIDER: offline" in workflow
    assert "github.ref == 'refs/heads/main'" in workflow
    assert "github.event_name == 'workflow_dispatch' && inputs.publish == true" in workflow
    assert "PUBLISH: ${{ github.ref == 'refs/heads/main' && github.event_name == 'workflow_dispatch' && inputs.publish == true }}" in workflow
    assert "github.event_name == 'schedule' || (github.event_name == 'workflow_dispatch' && inputs.free_only == true)" not in workflow
    assert "YOUTUBE_PRIVACY_STATUS: public" in workflow
    assert "vars.ENABLE_REAL_PUBLISHING" not in workflow
    assert "python scripts/kaggle_preflight.py" in workflow
    assert workflow.count("KAGGLE_USERNAME: ${{ secrets.KAGGLE_USERNAME }}") == 3
    assert workflow.count("KAGGLE_KEY: ${{ secrets.KAGGLE_KEY }}") == 3
    assert workflow.count("KAGGLE_API_TOKEN: ${{ secrets.KAGGLE_API_TOKEN }}") == 3
    assert "kaggle==2.2.6" in workflow
    assert workflow.index("Check Kaggle credentials before production setup") < workflow.index("Install media tools and fonts")
    assert workflow.index("Check Kaggle credentials before production setup") < workflow.index("Load persistent workflow state")
    assert "VIDEO_PROVIDER: replicate" not in workflow


def test_video_validation_enforces_long_form_minimum_duration(tmp_path):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"x" * 2048)
    metadata = {
        "streams": [
            {"codec_type": "video", "codec_name": "h264", "width": 1920, "height": 1080,
             "avg_frame_rate": "30/1", "duration": "300.0"},
            {"codec_type": "audio", "codec_name": "aac", "sample_rate": "44100", "channels": 1,
             "duration": "300.0"},
        ],
        "format": {"duration": "300.0", "size": str(video.stat().st_size)},
    }
    def runner(command, **kwargs):
        if command[0] == "ffmpeg" and "volumedetect" in command:
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="mean_volume: -20 dB\\nmax_volume: -3 dB\\n")
        if command[0] == "ffmpeg":
            return subprocess.CompletedProcess(command, 0, stdout="", stderr="")
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(metadata), stderr="")
    with pytest.raises(PipelineError, match="outside the allowed range"):
        render.validate_video(video, runner=runner, min_duration=480, max_duration=600)


def test_cli_requires_explicit_publish_flag(monkeypatch):
    observed = {}
    settings = Settings.from_env({}, dry_run=False)
    monkeypatch.setattr(cli.Settings, "from_env", lambda dry_run=False: settings)
    monkeypatch.setattr(
        cli,
        "run_pipeline",
        lambda value, publish=False: observed.update(settings=value, publish=publish) or {"status": "validated"},
    )
    assert cli.main(["--publish"]) == 0
    assert observed == {"settings": settings, "publish": True}



def test_production_render_rejects_still_images(tmp_path):
    photo, voice = tmp_path / "scene.jpg", tmp_path / "voice.wav"
    photo.write_bytes(b"photo")
    voice.write_bytes(b"audio")
    with pytest.raises(PipelineError, match="still images/slideshows are not accepted"):
        render.render_video(
            {"narration": "कथा"}, [photo], voice, tmp_path / "out.mp4",
            require_video_only=True,
        )


def test_motion_shot_planner_creates_enough_unique_prompts():
    from yoddha.shot_planner import plan_motion_scenes

    base = [{"description": f"Nepali village story beat {index}"} for index in range(12)]
    eight_minute_shots = plan_motion_scenes(base, narration_seconds=480)
    ten_minute_shots = plan_motion_scenes(base, narration_seconds=600)
    assert len(eight_minute_shots) == 96
    assert len({shot["description"] for shot in eight_minute_shots}) == 96
    assert len(ten_minute_shots) == 120
    assert len({shot["description"] for shot in ten_minute_shots}) == 120
    assert all(
        "Distinct shot" in shot["description"]
        for shot in eight_minute_shots + ten_minute_shots
    )


def test_motion_shot_planner_rejects_invalid_duration():
    from yoddha.shot_planner import plan_motion_scenes

    with pytest.raises(ValueError, match="positive finite"):
        plan_motion_scenes([{"description": "Nepali village"}], 0)



def test_production_render_rejects_short_video_instead_of_looping(tmp_path):
    clip, voice = tmp_path / "short.mp4", tmp_path / "voice.wav"
    clip.write_bytes(b"video")
    voice.write_bytes(b"audio")

    def fake_runner(command, **kwargs):
        if command[0] == "ffprobe" and "-select_streams" in command:
            return subprocess.CompletedProcess(
                command, 0,
                stdout='{"streams":[{"codec_type":"video"}]}',
                stderr="",
            )
        if command[0] == "ffprobe":
            duration = "5" if command[-1] == str(voice) else "2"
            return subprocess.CompletedProcess(command, 0, stdout=duration, stderr="")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    with pytest.raises(PipelineError, match="refusing to loop or freeze"):
        render.render_video(
            {"narration": "कथा"}, [clip], voice, tmp_path / "out.mp4",
            runner=fake_runner, require_video_only=True,
        )

def test_video_thumbnail_is_extracted_as_landscape_and_saved_to_story(tmp_path, monkeypatch):
    scene = tmp_path / "scene-001.mp4"
    scene.write_bytes(b"video" * 500)
    story_file = tmp_path / "story.json"
    story = {"title": "नेपाली कथा", "narration": "कथा"}
    story_file.write_text("{}", encoding="utf-8")
    commands = []

    def fake_media(command):
        commands.append(command)
        Path(command[-1]).write_bytes(b"png" * 500)

    monkeypatch.setattr(pipeline, "_run_media", fake_media)
    settings = type("Settings", (), {"ffmpeg": "ffmpeg"})()
    pipeline._create_video_thumbnail(settings, story, [scene], tmp_path, story_file)

    thumbnail = tmp_path / "thumbnail.png"
    assert thumbnail.is_file()
    assert story["thumbnail"] == str(thumbnail)
    assert "1280:720" in commands[0][commands[0].index("-vf") + 1]
    assert json.loads(story_file.read_text(encoding="utf-8"))["title"] == "नेपाली कथा"



def test_youtube_description_contains_story_summary_and_hashtags():
    description = pipeline._youtube_description({
        "title": "आमाको अधुरो सपना",
        "category": "भावनात्मक कथा",
        "narration": "आमाले छोराका लागि धेरै त्याग गरिन्। छोरो वर्षौँपछि घर फर्कियो।",
        "trend_inspiration": "आमा र छोराको बिछोड",
    })
    assert "आमाको अधुरो सपना" in description
    assert "आमाले छोराका लागि" in description
    assert "आमा र छोराको बिछोड" in description
    assert "#NepaliStory" in description
    assert "#YODDHAX77" in description


def test_youtube_short_description_adds_shorts_hashtags():
    description = pipeline._youtube_description({
        "title": "घर फर्किएको छोरो",
        "category": "भावनात्मक कथा",
        "narration": "छोरो घर फर्कियो।",
    }, is_short=True)
    assert "#Shorts" in description
    assert "#YouTubeShorts" in description


def test_channel_intro_and_spoken_like_share_subscribe_outro_are_added_once():
    story = {"narration": "उसले आमाको पुरानो चिठी भेट्टायो। त्यसपछि कथा अघि बढ्यो।"}
    pipeline._add_channel_open_close(story)
    narration = story["narration"]
    assert narration.startswith("उसले आमाको पुरानो चिठी भेट्टायो।")
    assert "YODDHA-X77—जहाँ हरेक कथाले मन छुन्छ" in narration
    assert "Like गर्नुहोस्" in narration
    assert "Share गर्नुहोस्" in narration
    assert "Subscribe गर्न नभुल्नुहोला" in narration
    assert "\\n\\n" not in narration
    pipeline._add_channel_open_close(story)
    assert narration == story["narration"]


def test_narration_duration_is_measured_and_retried_before_gpu(monkeypatch, tmp_path):
    calls = []
    durations = iter([602.0, 570.0])

    def fake_voice(text, destination, rate=None):
        calls.append(rate)
        destination.write_bytes(b"audio")

    monkeypatch.setattr(pipeline, "edge_voice", fake_voice)
    monkeypatch.setattr(pipeline, "media_duration", lambda *args: next(durations))

    duration = pipeline._synthesize_narration_with_duration(
        "लामो नेपाली कथा", tmp_path / "narration.mp3", "ffprobe"
    )

    assert duration == 570.0
    assert calls[0] == "+8%"
    assert calls[1] == "+20%"


def test_narration_duration_fails_closed_after_bounded_retries(monkeypatch, tmp_path):
    calls = []

    def fake_voice(text, destination, rate=None):
        calls.append(rate)
        destination.write_bytes(b"audio")

    monkeypatch.setattr(pipeline, "edge_voice", fake_voice)
    monkeypatch.setattr(pipeline, "media_duration", lambda *args: 620.0)

    with pytest.raises(PipelineError, match="after measured TTS pacing retries"):
        pipeline._synthesize_narration_with_duration(
            "लामो नेपाली कथा", tmp_path / "narration.mp3", "ffprobe"
        )
    assert calls == ["+8%", "+24%", "+42%", "+50%"]


def test_short_narration_with_small_overrun_is_repaced_into_safe_window(monkeypatch, tmp_path):
    calls = []
    durations = iter([135.3, 124.5])

    def fake_voice(text, destination, rate=None):
        calls.append(rate)
        destination.write_bytes(b"audio")

    monkeypatch.setattr(pipeline, "edge_voice", fake_voice)
    monkeypatch.setattr(pipeline, "media_duration", lambda *args: next(durations))

    duration = pipeline._synthesize_narration_with_duration(
        "छोटो नेपाली कथा", tmp_path / "short-narration.mp3", "ffprobe",
        short_mode=True,
    )

    assert duration == 124.5
    assert calls == ["+8%", "+22%"]
