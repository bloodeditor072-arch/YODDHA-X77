import json

import pytest

from yoddha.config import Settings
from yoddha.errors import PipelineError, ProviderError
from yoddha.state import StateStore
from yoddha.story import generate_story
from yoddha.text import subtitle_lines, tokenize_nepali


def test_tokenizer_keeps_devanagari_vowel_signs_and_marks_attached():
    assert tokenize_nepali("किताब राम्रो, नेपालमा!") == ["किताब", "राम्रो", "नेपालमा"]
    assert tokenize_nepali("क्षेत्रज्ञान नेपाली") == ["क्षेत्रज्ञान", "नेपाली"]


def test_subtitles_split_on_words_without_modifying_devanagari():
    text = "नेपालमा राम्रो कथा"
    assert subtitle_lines(text, max_characters=10) == ["नेपालमा", "राम्रो कथा"]


def test_category_rotation_survives_new_store_instance(tmp_path):
    store = StateStore(tmp_path)
    categories = ["लोककथा", "नैतिक कथा"]
    assert store.next_category(categories) == "लोककथा"
    store.record_story({"id": "one", "category": "लोककथा"})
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
