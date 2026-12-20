import base64
import struct

import pytest

from yoddha.config import Settings
from yoddha.errors import PipelineError
from yoddha.image_provider import ImageProvider, KaggleBundleProvider, character_identity, scene_prompt


def _png(width, height):
    return b"\x89PNG\r\n\x1a\n" + b"\x00" * 8 + struct.pack(">II", width, height) + b"\x00" * 12


def test_character_identity_is_structured_and_reused_by_scene_prompts():
    identity = character_identity("red panda")
    assert set(identity) == {"species", "face", "fur_colors", "body_shape", "clothes", "accessories"}
    prompt = scene_prompt({"description": "crosses a river"}, identity)
    assert "red panda" in prompt
    assert "rust red fur" in prompt
    assert "teal waistcoat" in prompt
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
