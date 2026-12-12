import io
import json
from email.message import Message
from urllib.request import Request

import pytest

from yoddha.config import Settings
from yoddha.errors import PipelineError, ProviderError
from yoddha.state import StateStore
from yoddha.story import generate_story
from yoddha.text import story_fingerprint, subtitle_lines, tokenize_nepali
from yoddha import http_client


def test_tokenizer_keeps_devanagari_vowel_signs_and_marks_attached():
    assert tokenize_nepali("किताब राम्रो, नेपालमा!") == ["किताब", "राम्रो", "नेपालमा"]
    assert tokenize_nepali("क्षेत्रज्ञान नेपाली") == ["क्षेत्रज्ञान", "नेपाली"]


def test_story_fingerprint_ignores_punctuation_and_spacing():
    assert story_fingerprint("गाउँमा, राम्रो कथा।") == story_fingerprint("गाउँमा राम्रो कथा!")
    assert story_fingerprint("कथा") != story_fingerprint("नयाँ कथा")


def test_story_fingerprint_rejects_empty_narration():
    with pytest.raises(ValueError, match="at least one word"):
        story_fingerprint("— ...")


def test_subtitles_split_on_words_without_modifying_devanagari():
    text = "नेपालमा राम्रो कथा"
    assert subtitle_lines(text, max_characters=10) == ["नेपालमा", "राम्रो कथा"]


def test_category_rotation_survives_new_store_instance(tmp_path):
    store = StateStore(tmp_path)
    categories = ["लोककथा", "नैतिक कथा"]
    assert store.next_category(categories) == "लोककथा"
    store.record_story({"id": "one", "category": "लोककथा"})
    assert store.has_story_fingerprint("fingerprint-not-present") is False
    assert StateStore(tmp_path).next_category(categories) == "नैतिक कथा"
    StateStore(tmp_path).record_story({"id": "two", "category": "नैतिक कथा"})
    assert StateStore(tmp_path).next_category(categories) == "लोककथा"


def test_upload_state_is_persisted_atomically(tmp_path):
    StateStore(tmp_path).update_upload("abc", "tiktok", {"status": "uploading", "publish_id": "p1"})
    assert StateStore(tmp_path).uploads() == {
        "abc": {"tiktok": {"status": "uploading", "publish_id": "p1"}}
    }
    assert sorted(path.name for path in tmp_path.iterdir()) == ["uploads.json"]


def test_corrupt_state_fails_explicitly(tmp_path):
    (tmp_path / "history.json").write_text("{", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Unable to read state file"):
        StateStore(tmp_path).history()


def test_story_generation_validates_provider_shape(monkeypatch):
    monkeypatch.setattr(
        "yoddha.story.request_json",
        lambda *args, **kwargs: {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "title": "दया",
                                "narration": "नेपाली कथा।",
                                "scenes": [{"description": "sunrise over hills"}],
                            }
                        )
                    }
                }
            ]
        },
    )
    story = generate_story("https://example.test/v1", "secret", "model", "लोककथा")
    assert story["title"] == "दया"
    assert story["category"] == "लोककथा"
    assert story["scenes"] == [{"description": "sunrise over hills"}]


def test_story_generation_uses_openai_compatible_chat_contract(monkeypatch):
    observed = {}
    response_body = json.dumps(
        {
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "title": "गाउँको कथा",
                                "narration": "यो मौलिक नेपाली कथा हो।",
                                "scenes": [{"description": "a village in the hills"}],
                            }
                        )
                    }
                }
            ]
        }
    ).encode("utf-8")

    class Response:
        headers = Message()

        def __init__(self):
            self.headers["Content-Type"] = "application/json"

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return response_body

    def fake_urlopen(request, timeout):
        assert isinstance(request, Request)
        observed["url"] = request.full_url
        observed["authorization"] = request.get_header("Authorization")
        observed["body"] = json.loads(request.data)
        return Response()

    monkeypatch.setattr(http_client.urllib.request, "urlopen", fake_urlopen)
    story = generate_story("https://openai-compatible.test/v1", "test-token", "test-model", "लोककथा")
    assert observed["url"] == "https://openai-compatible.test/v1/chat/completions"
    assert observed["authorization"] == "Bearer test-token"
    assert observed["body"]["model"] == "test-model"
    assert observed["body"]["messages"][1]["content"] == "कथा विधा: लोककथा"
    assert "नेपाली देवनागरीमा" in observed["body"]["messages"][0]["content"]
    assert story["narration"] == "यो मौलिक नेपाली कथा हो।"


def test_story_generation_rejects_missing_narration(monkeypatch):
    monkeypatch.setattr(
        "yoddha.story.request_json",
        lambda *args, **kwargs: {
            "choices": [{"message": {"content": '{"title":"दया","scenes":[{"description":"hills"}]}'}}]
        },
    )
    with pytest.raises(ProviderError, match="missing narration"):
        generate_story("https://example.test/v1", "secret", "model", "लोककथा")


def test_dry_run_does_not_require_paid_provider_credentials():
    settings = Settings.from_env({}, dry_run=True)
    settings.require_production_credentials()


def test_production_requires_provider_secrets():
    settings = Settings.from_env({})
    with pytest.raises(PipelineError, match="OPENAI_API_KEY"):
        settings.require_production_credentials()


def test_empty_action_variables_use_provider_defaults():
    settings = Settings.from_env(
        {"OPENAI_BASE_URL": "", "OPENAI_MODEL": "", "TIKTOK_PRIVACY_LEVEL": "", "YOUTUBE_PRIVACY_STATUS": ""}
    )
    assert settings.openai_base_url == "https://api.openai.com/v1"
    assert settings.openai_model == "gpt-4o-mini"
    assert settings.tiktok_privacy_level == "SELF_ONLY"
    assert settings.youtube_privacy_status == "public"


def test_production_rejects_non_tls_remote_endpoints_and_credentials():
    settings = Settings.from_env(
        {
            "OPENAI_BASE_URL": "http://example.test/v1",
            "OPENAI_API_KEY": "test-key",
            "PEXELS_API_KEY": "test-key",
            "ELEVENLABS_API_KEY": "test-key",
            "ELEVENLABS_VOICE_ID": "voice",
        }
    )
    with pytest.raises(PipelineError, match="must use HTTPS"):
        settings.require_production_credentials()


def test_settings_repr_does_not_expose_provider_tokens():
    settings = Settings.from_env(
        {
            "OPENAI_API_KEY": "openai-test-secret",
            "PEXELS_API_KEY": "pexels-test-secret",
            "ELEVENLABS_API_KEY": "eleven-test-secret",
            "TIKTOK_ACCESS_TOKEN": "tiktok-test-secret",
        }
    )
    rendered = repr(settings)
    assert "test-secret" not in rendered
