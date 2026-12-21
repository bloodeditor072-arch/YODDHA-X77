import base64
import struct

import pytest

from yoddha.config import Settings
from yoddha.errors import PipelineError
from yoddha.image_provider import CHARACTER_REGISTRY, ImageProvider, KaggleBundleProvider, character_identity, scene_prompt
from yoddha.local_story import generate_story as generate_offline_story
from yoddha.video_provider import ReplicateVideoProvider, ShutterVideoProvider


def _png(width, height):
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + struct.pack(">II", width, height) + b"\x00" * 12


def test_character_identity_is_structured_and_reused_by_scene_prompts():
    identity = character_identity("red panda")
    assert set(identity) == {"name", "species", "gender", "face", "fur_colors", "body_shape", "clothes", "accessories", "voice", "personality"}
    prompt = scene_prompt({"description": "crosses a river"}, identity)
    assert "red panda" in prompt
    assert "rust red fur" in prompt
    assert identity["clothes"] in prompt
    assert "crosses a river" in prompt


def test_scene_prompt_keeps_identity_for_each_scene():
    identity = character_identity("Bengal tiger")
    first = scene_prompt({"description": "in a forest"}, identity)
    second = scene_prompt({"description": "at a village"}, identity)
    for field in ("face", "fur colors", "body shape", "clothes", "accessories"):
        assert field in first and field in second


def test_thumbnail_generation_enforces_1280_by_720_dimensions(monkeypatch, tmp_path):
    provider = ImageProvider("http://127.0.0.1:7860")
    monkeypatch.setattr(provider, "verify", lambda: "test checkpoint")
    monkeypatch.setattr(provider, "_request", lambda *args: {"images": [base64.b64encode(_png(1280, 720)).decode()]})
    destination = provider.generate("thumbnail", tmp_path / "thumbnail.png", 1280, 720)
    assert destination.read_bytes()[16:24] == struct.pack(">II", 1280, 720)


def test_provider_errors_when_not_configured():
    with pytest.raises(PipelineError, match="IMAGE_PROVIDER=sd-webui"):
        ImageProvider("").verify()


def test_provider_errors_when_no_checkpoint_is_installed(monkeypatch):
    provider = ImageProvider("http://127.0.0.1:7860")
    monkeypatch.setattr(provider, "_request", lambda *args: [])
    with pytest.raises(PipelineError, match="no loaded Stable Diffusion checkpoint"):
        provider.verify()


def test_stock_fallback_requires_explicit_configuration():
    settings = Settings.from_env({})
    assert settings.image_provider == "none"
    assert settings.image_fallback == "none"
    enabled = Settings.from_env({"IMAGE_FALLBACK": "stock"})
    assert enabled.image_fallback == "stock"


def test_registry_has_12_species_two_genders_and_24_distinct_identities():
    assert len(CHARACTER_REGISTRY) == 24
    assert {item["gender"] for item in CHARACTER_REGISTRY.values()} == {"male", "female"}
    assert len({item["species"] for item in CHARACTER_REGISTRY.values()}) == 12
    assert len({item["name"] for item in CHARACTER_REGISTRY.values()}) == 24
    assert len({tuple(sorted(item.items())) for item in CHARACTER_REGISTRY.values()}) == 24


def test_scene_prompts_preserve_every_registered_identity_field():
    identity = character_identity("Elephant", "female")
    prompts = [scene_prompt({"description": scene}, identity) for scene in ("crosses a bridge", "returns to the village")]
    for key, value in identity.items():
        assert all(value in prompt for prompt in prompts), key


def test_offline_story_is_animal_led_and_uses_registry(monkeypatch):
    monkeypatch.setattr("yoddha.local_story.random.choice", lambda options: options[0])
    story = generate_offline_story("लोककथा")
    assert story["character"] == character_identity("Lion", "male")
    assert story["animal"] == story["character"]["species"]
    assert 1200 <= len(story["narration"].split()) <= 1400
    assert any("वन" in word or "उसले" in word for word in story["narration"].split())
    assert "Aarav" in story["narration"]
    assert all(story["character"]["name"] in scene["description"] for scene in story["scenes"])
    assert any("कथा" in word or "वन" in word for word in story["narration"].split())


def test_ai_video_provider_fails_clearly_without_configuration(tmp_path):
    with pytest.raises(PipelineError, match="VIDEO_API_TOKEN and VIDEO_MODEL_VERSION"):
        ReplicateVideoProvider("", "").generate("cinematic scene", tmp_path / "scene.mp4")


def test_ai_video_provider_surfaces_remote_generation_failure(monkeypatch, tmp_path):
    import json

    class Response:
        def __enter__(self): return self
        def __exit__(self, *args): return False
        def read(self): return json.dumps({"status": "failed", "error": "GPU unavailable"}).encode()

    monkeypatch.setattr("yoddha.video_provider.urllib.request.urlopen", lambda *args, **kwargs: Response())
    monkeypatch.setattr("yoddha.video_provider.time.sleep", lambda *args: None)
    monkeypatch.setattr("yoddha.video_provider.urllib.request.Request", lambda *args, **kwargs: object())
    provider = ReplicateVideoProvider("secret", "version-id")
    with pytest.raises(PipelineError, match="GPU unavailable"):
        provider.generate("cinematic scene", tmp_path / "scene.mp4")


def test_shutter_provider_constructs_local_command_and_validates_video(monkeypatch, tmp_path):
    import json
    calls = []
    destination = tmp_path / "scene-001.mp4"
    def run(command, **kwargs):
        calls.append((command, kwargs))
        if command[0] == "shutter":
            destination.write_bytes(b"mock mp4")
            return type("Result", (), {"stdout": "", "stderr": ""})()
        return type("Result", (), {"stdout": json.dumps({"streams": [{"codec_type": "video"}]}), "stderr": ""})()
    monkeypatch.setattr("yoddha.video_provider.subprocess.run", run)
    result = ShutterVideoProvider().generate("character crosses a forest", destination)
    assert result == destination
    command, options = calls[0]
    assert command == ["shutter", "submit", "--model", "wan2.1-t2v-1.3b-8bit", "--prompt-file", str(tmp_path / "scene-001.prompt.txt"), "--output", str(destination), "--width", "320", "--height", "512", "--frames", "33", "--fps", "16", "--mode", "low_memory", "--wait"]
    assert options["timeout"] == 1800
    assert (tmp_path / "scene-001.prompt.txt").read_text() == "character crosses a forest"


@pytest.mark.parametrize("failure,match", [
    (FileNotFoundError(), "executable is unavailable"),
    (__import__("subprocess").CalledProcessError(2, ["shutter"], stderr="GPU failed"), "GPU failed"),
    (__import__("subprocess").TimeoutExpired(["shutter"], 1800), "timed out"),
])
def test_shutter_provider_surfaces_process_failures(monkeypatch, tmp_path, failure, match):
    monkeypatch.setattr("yoddha.video_provider.subprocess.run", lambda *args, **kwargs: (_ for _ in ()).throw(failure))
    with pytest.raises(PipelineError, match=match):
        ShutterVideoProvider().generate("prompt", tmp_path / "scene.mp4")


@pytest.mark.parametrize("output,probe,match", [
    (None, None, "missing or empty"),
    (b"not a video", {"streams": []}, "no video stream"),
])
def test_shutter_provider_rejects_missing_or_invalid_mp4(monkeypatch, tmp_path, output, probe, match):
    import json
    destination = tmp_path / "scene.mp4"
    def run(command, **kwargs):
        if command[0] == "shutter":
            if output is not None:
                destination.write_bytes(output)
            return type("Result", (), {"stdout": "", "stderr": ""})()
        return type("Result", (), {"stdout": json.dumps(probe), "stderr": ""})()
    monkeypatch.setattr("yoddha.video_provider.subprocess.run", run)
    with pytest.raises(PipelineError, match=match):
        ShutterVideoProvider().generate("prompt", destination)


def test_kaggle_bundle_provider_loads_complete_assets(tmp_path):
    for name, width, height in (
        ("scene-001.png", 768, 1024),
        ("character-reference.png", 768, 1024),
        ("thumbnail.png", 1280, 720),
    ):
        (tmp_path / name).write_bytes(_png(width, height) + b"x" * 1100)
    images, reference, thumbnail = KaggleBundleProvider().load(
        {"scenes": [{"description": "in a forest"}]}, tmp_path
    )
    assert [path.name for path in images] == ["scene-001.png"]
    assert reference.name == "character-reference.png"
    assert thumbnail.name == "thumbnail.png"


def test_kaggle_bundle_provider_fails_clearly_for_missing_or_wrong_sized_asset(tmp_path):
    with pytest.raises(PipelineError, match="incomplete or invalid: scene-001.png"):
        KaggleBundleProvider().load({"scenes": [{"description": "a river"}]}, tmp_path)
    for name, width, height in (
        ("scene-001.png", 768, 1024),
        ("character-reference.png", 768, 1024),
        ("thumbnail.png", 1280, 720),
    ):
        (tmp_path / name).write_bytes(_png(width, height) + b"x" * 1100)
    (tmp_path / "scene-001.png").write_bytes(_png(768, 768) + b"x" * 1100)
    with pytest.raises(PipelineError, match="Invalid Kaggle image asset scene-001.png"):
        KaggleBundleProvider().load({"scenes": [{"description": "a river"}]}, tmp_path)
