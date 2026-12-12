import json
import subprocess
from pathlib import Path

import pytest

from yoddha.config import Settings
from yoddha.errors import PipelineError
from yoddha import cli, pipeline, render


def test_srt_uses_utf8_and_timed_cues(tmp_path):
    srt = tmp_path / "story.srt"
    render.write_srt("नेपालमा कथा।", 3, srt)
    content = srt.read_text(encoding="utf-8")
    assert "नेपालमा कथा।" in content
    assert "00:00:00,000 --> 00:00:03,000" in content


def test_render_creates_portrait_video_and_subtitles_with_ffmpeg(tmp_path):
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
    assert output.with_suffix(".srt").exists()
    final_command = commands[-1]
    assert "subtitles=" in final_command[final_command.index("-vf") + 1]
    assert "amix=inputs=3" in final_command[final_command.index("-filter_complex") + 1]


def test_video_validation_requires_portrait_video_and_audio(tmp_path):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"x" * 2048)
    metadata = {
        "streams": [
            {"codec_type": "video", "width": 1080, "height": 1920},
            {"codec_type": "audio"},
        ],
        "format": {"duration": "30.0", "size": str(video.stat().st_size)},
    }

    def fake_runner(command, **kwargs):
        return subprocess.CompletedProcess(command, 0, stdout=json.dumps(metadata), stderr="")

    assert render.validate_video(video, runner=fake_runner)["duration"] == 30
    metadata["streams"].pop()
    with pytest.raises(PipelineError, match="both video and audio"):
        render.validate_video(video, runner=fake_runner)


def test_video_validation_rejects_wrong_dimensions(tmp_path):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"x" * 2048)
    metadata = {
        "streams": [
            {"codec_type": "video", "width": 1920, "height": 1080},
            {"codec_type": "audio"},
        ],
        "format": {"duration": "30.0", "size": str(video.stat().st_size)},
    }
    runner = lambda command, **kwargs: subprocess.CompletedProcess(
        command, 0, stdout=json.dumps(metadata), stderr=""
    )
    with pytest.raises(PipelineError, match="portrait 1080x1920"):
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


def test_cli_defaults_to_safe_dry_run(monkeypatch):
    observed = {}
    settings = Settings.from_env({}, dry_run=True)
    monkeypatch.setattr(cli.Settings, "from_env", lambda dry_run=False: settings)
    monkeypatch.setattr(
        cli,
        "run_pipeline",
        lambda value, publish=False: observed.update(settings=value, publish=publish) or {"status": "dry_run_validated"},
    )
    assert cli.main([]) == 0
    assert observed == {"settings": settings, "publish": False}


def test_upload_retry_without_remote_id_is_blocked(tmp_path):
    store = pipeline.StateStore(tmp_path / "state")
    store.update_upload("digest", "youtube", {"status": "in_progress"})
    with pytest.raises(PipelineError, match="could duplicate"):
        pipeline._upload_once(store, "digest", "youtube", lambda existing: pytest.fail("retry"))


def test_production_pipeline_builds_story_and_persists_history(monkeypatch, tmp_path):
    settings = Settings.from_env(
        {
            "OPENAI_API_KEY": "test-key",
            "PEXELS_API_KEY": "test-key",
            "ELEVENLABS_API_KEY": "test-key",
            "ELEVENLABS_VOICE_ID": "test-voice",
            "OUTPUT_DIRECTORY": str(tmp_path / "output"),
            "STATE_DIRECTORY": str(tmp_path / "state"),
        }
    )
    story = {
        "id": "story-one",
        "created_at": "now",
        "category": "लोककथा",
        "title": "कथा",
        "narration": "नेपाली कथा।",
        "scenes": [{"description": "sunrise over hills"}],
    }
    monkeypatch.setattr(pipeline, "generate_story", lambda *args: story)
    monkeypatch.setattr(
        pipeline,
        "synthesize_voice",
        lambda *args: args[-1].write_bytes(b"voice"),
    )

    def make_image(api_key, description, destination):
        destination.write_bytes(b"image")

    monkeypatch.setattr(pipeline, "fetch_scene_image", make_image)

    def render(story_data, images, voice, output, *args):
        output.write_bytes(b"video")
        return output

    monkeypatch.setattr(pipeline, "render_video", render)
    monkeypatch.setattr(pipeline, "validate_video", lambda *args: {"duration": 30})
    result = pipeline.run_pipeline(settings)
    assert result["status"] == "validated"
    assert result["published"] is False
    assert (tmp_path / "state/history.json").is_file()
    assert (tmp_path / "output/story-one/story.json").is_file()
    assert (tmp_path / "output/story-one/scene-001.jpg").read_bytes() == b"image"


def test_publish_credentials_are_checked_before_paid_generation(monkeypatch, tmp_path):
    settings = Settings.from_env(
        {
            "OPENAI_API_KEY": "test-key",
            "PEXELS_API_KEY": "test-key",
            "ELEVENLABS_API_KEY": "test-key",
            "ELEVENLABS_VOICE_ID": "test-voice",
            "OUTPUT_DIRECTORY": str(tmp_path / "output"),
            "STATE_DIRECTORY": str(tmp_path / "state"),
        }
    )
    monkeypatch.setattr(
        pipeline,
        "generate_story",
        lambda *args: pytest.fail("paid generation should not run without upload credentials"),
    )
    with pytest.raises(PipelineError, match="TIKTOK_ACCESS_TOKEN"):
        pipeline.run_pipeline(settings, publish=True)


def test_workflow_schedule_publishes_and_manual_default_is_safe():
    workflow = Path(".github/workflows/production.yml").read_text(encoding="utf-8")
    assert 'cron: "15 2 * * *"' in workflow
    assert "github.event_name == 'schedule' || inputs.publish" in workflow
    assert "default: false" in workflow
    assert "python -m yoddha --dry-run" in workflow
    assert "actions/cache/save@v4" in workflow
    assert "if: always()" in workflow
