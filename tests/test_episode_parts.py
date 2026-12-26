from pathlib import Path

from yoddha import pipeline


def test_episode_split_creates_three_validated_parts(monkeypatch, tmp_path):
    master = tmp_path / "final.mp4"
    master.write_bytes(b"master-video" * 200)
    settings = type("Settings", (), {"ffmpeg": "ffmpeg", "ffprobe": "ffprobe"})()
    durations = iter([480.0, 160.0, 160.0, 160.0])
    monkeypatch.setattr(pipeline, "media_duration", lambda *args, **kwargs: next(durations))
    validations = []
    monkeypatch.setattr(
        pipeline, "validate_video",
        lambda path, *args, **kwargs: validations.append((Path(path), kwargs)) or {"duration": 160},
    )

    def fake_media(command):
        Path(command[-1]).write_bytes(b"episode-video" * 200)

    monkeypatch.setattr(pipeline, "_run_media", fake_media)
    parts = pipeline._create_youtube_episode_parts(settings, {"title": "कथा"}, master)

    assert [part.name for part in parts] == [
        "episode-part-01.mp4", "episode-part-02.mp4", "episode-part-03.mp4"
    ]
    assert len(validations) == 3
    assert all(item[1]["min_duration"] == 60 for item in validations)
    assert all(item[1]["max_duration"] == 180 for item in validations)


def test_short_master_is_returned_as_one_validated_upload(monkeypatch, tmp_path):
    master = tmp_path / "final.mp4"
    master.write_bytes(b"master-video" * 200)
    settings = type("Settings", (), {"ffmpeg": "ffmpeg", "ffprobe": "ffprobe"})()
    monkeypatch.setattr(pipeline, "media_duration", lambda *args, **kwargs: 110.0)
    validations = []
    monkeypatch.setattr(
        pipeline, "validate_video",
        lambda path, *args, **kwargs: validations.append((Path(path), kwargs)) or {"duration": 110},
    )
    parts = pipeline._create_youtube_episode_parts(settings, {"title": "कथा"}, master, short_mode=True)
    assert parts == [master]
    assert len(validations) == 1
    assert validations[0][1]["min_duration"] == 75
    assert validations[0][1]["max_duration"] == 135


def test_episode_story_has_sequential_title_and_its_own_narration():
    story = {
        "title": "आमाको सपना",
        "narration": "एक दुई तीन चार पाँच छ सात आठ नौ दस",
        "category": "भावनात्मक कथा",
    }
    first = pipeline._episode_story(story, 0, 3)
    second = pipeline._episode_story(story, 1, 3)
    third = pipeline._episode_story(story, 2, 3)

    assert first["title"] == "आमाको सपना | भाग 1/3"
    assert second["title"] == "आमाको सपना | भाग 2/3"
    assert third["title"] == "आमाको सपना | भाग 3/3"
    assert first["narration"] != second["narration"]
    assert second["narration"] != third["narration"]
    assert first["episode_count"] == 3


def test_episode_description_mentions_part_sequence():
    description = pipeline._youtube_description({
        "title": "आमाको सपना | भाग 2/3",
        "category": "भावनात्मक कथा",
        "narration": "आमाले छोराका लागि त्याग गरिन्।",
        "episode_number": 2,
        "episode_count": 3,
    })
    assert "भाग 2/3" in description
    assert "अर्को भागमा" in description



def test_youtube_description_uses_real_line_breaks():
    description = pipeline._youtube_description({
        "title": "कथा",
        "category": "भावनात्मक कथा",
        "narration": "पहिलो वाक्य। दोस्रो वाक्य।",
    })
    assert "\\n" not in description
    assert "\n" in description


def test_shorts_do_not_burn_text_into_generated_footage(monkeypatch, tmp_path):
    import subprocess

    settings = type("Settings", (), {"ffmpeg": "ffmpeg", "ffprobe": "ffprobe"})()
    master = tmp_path / "master.mp4"
    master.write_bytes(b"master-video" * 200)
    commands = []

    monkeypatch.setattr(
        pipeline.subprocess, "run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 0, stdout="120", stderr=""
        ),
    )

    def fake_media(command):
        commands.append(command)
        Path(command[-1]).write_bytes(b"short-video" * 200)

    monkeypatch.setattr(pipeline, "_run_media", fake_media)
    monkeypatch.setattr(pipeline, "validate_video", lambda *args, **kwargs: {"duration": 55})
    short = pipeline._create_youtube_shorts(settings, {"title": "कथा"}, master)[0]

    assert short.is_file()
    video_filter = commands[0][commands[0].index("-vf") + 1]
    assert "drawtext" not in video_filter
