import io
import json
from email.message import Message
from urllib.request import Request

import pytest

from yoddha.config import Settings
from yoddha.errors import PipelineError, ProviderError
from yoddha.state import StateStore
from yoddha.story import generate_story
from yoddha.image_provider import character_identity, identity_prompt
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
    store = StateStore(tmp_path)
    store.update_upload("abc", "youtube", {"status": "uploaded", "video_id": "video-123"})

    # A fresh store instance must read the atomically persisted state.
    reloaded = StateStore(tmp_path)
    assert reloaded.uploads() == {
        "abc": {
            "youtube": {"status": "uploaded", "video_id": "video-123"}
        }
    }
    assert sorted(path.name for path in tmp_path.iterdir()) == ["uploads.json"]


def test_corrupt_state_fails_explicitly(tmp_path):
    (tmp_path / "history.json").write_text("{", encoding="utf-8")
    with pytest.raises(RuntimeError, match="Unable to read state file"):
        StateStore(tmp_path).history()


def valid_online_story(scene_count=12):
    traits = character_identity("red panda")
    scene = (f"{traits['name']} the {traits['species']} {identity_prompt(traits)}, leading the rescue through a forest beside a river; "
             "wide camera framing captures the action in warm natural lighting.")
    return {"title": "मित्राको यात्रा", "narration": "कथा " * 1250, "animal": traits["species"],
            "character": traits, "scenes": [{"description": scene} for _ in range(scene_count)]}


def patch_story_responses(monkeypatch, values, bodies=None):
    calls = []
    iterator = iter(values)
    def request(*args, **kwargs):
        calls.append(kwargs["body"])
        value = next(iterator)
        return {"choices": [{"message": {"content": json.dumps(value, ensure_ascii=False)}}]}
    monkeypatch.setattr("yoddha.story.random.choice", lambda options: "red panda")
    monkeypatch.setattr("yoddha.story.request_json", request)
    return calls


def test_story_generation_validates_provider_shape(monkeypatch):
    patch_story_responses(monkeypatch, [valid_online_story()])
    story = generate_story("https://example.test/v1", "secret", "model", "लोककथा")
    assert story["title"] == "मित्राको यात्रा"
    assert story["category"] == "लोककथा"
    assert len(story["scenes"]) == 12
    assert all(story["character"]["name"] in scene["description"] and story["character"]["fur_colors"] in scene["description"] for scene in story["scenes"])
    assert all(len(scene["description"].split()) >= 18 and "camera" in scene["description"] and "lighting" in scene["description"] for scene in story["scenes"])


def test_story_generation_uses_openai_compatible_chat_contract(monkeypatch):
    observed = {}
    monkeypatch.setattr("yoddha.story.random.choice", lambda options: "red panda")
    response_body = json.dumps({"choices": [{"message": {"content": json.dumps(valid_online_story(), ensure_ascii=False)}}]}).encode("utf-8")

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
    assert len(story["narration"].split()) == 1250


def test_story_generation_rejects_missing_narration(monkeypatch):
    invalid = valid_online_story()
    del invalid["narration"]
    patch_story_responses(monkeypatch, [invalid] * 3)
    with pytest.raises(ProviderError, match="narration is missing"):
        generate_story("https://example.test/v1", "secret", "model", "लोककथा")


@pytest.mark.parametrize("mutate,expected", [
    (lambda s: s.pop("animal"), "animal protagonist is missing"),
    (lambda s: s["character"].pop("clothes"), "clothes"),
    (lambda s: s.update(scenes=s["scenes"][:11]), "11 scenes"),
    (lambda s: s.update(scenes=s["scenes"] + s["scenes"][:7]), "19 scenes"),
])
def test_story_generation_rejects_invalid_requirements(monkeypatch, mutate, expected):
    invalid = valid_online_story()
    mutate(invalid)
    patch_story_responses(monkeypatch, [invalid] * 3)
    with pytest.raises(ProviderError, match=expected):
        generate_story("https://example.test/v1", "secret", "model", "लोककथा")


def test_story_generation_retries_with_corrective_feedback(monkeypatch):
    invalid = valid_online_story(11)
    calls = patch_story_responses(monkeypatch, [invalid, valid_online_story()])
    story = generate_story("https://example.test/v1", "secret", "model", "लोककथा")
    assert len(story["scenes"]) == 12
    assert "there are 11 scenes" in calls[1]["messages"][-1]["content"]


def test_story_generation_retry_exhaustion_is_clear(monkeypatch):
    invalid = valid_online_story(11)
    calls = patch_story_responses(monkeypatch, [invalid] * 3)
    with pytest.raises(ProviderError, match="after 3 attempts.*11 scenes"):
        generate_story("https://example.test/v1", "secret", "model", "लोककथा")
    assert len(calls) == 3


def test_dry_run_does_not_require_paid_provider_credentials():
    settings = Settings.from_env({}, dry_run=True)
    settings.require_production_credentials()


def test_production_does_not_require_paid_provider_secrets():
    settings = Settings.from_env({})
    settings.require_production_credentials()


def test_empty_action_variables_use_provider_defaults():
    settings = Settings.from_env(
        {"OPENAI_BASE_URL": "", "OPENAI_MODEL": "", "YOUTUBE_PRIVACY_STATUS": ""}
    )
    assert settings.openai_base_url == "https://api.openai.com/v1"
    assert settings.openai_model == "gpt-4o-mini"
    assert settings.youtube_privacy_status == "private"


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
        }
    )
    rendered = repr(settings)
    assert "test-secret" not in rendered


def test_ai_motion_shot_expansion_requires_exact_unique_action_shots(monkeypatch):
    from yoddha.story import generate_motion_scenes

    identity = {
        "name": "Mina",
        "species": "Cat",
        "gender": "female",
        "face": "round face",
        "fur_colors": "silver gray",
        "body_shape": "small",
        "clothes": "teal coat",
        "accessories": "red scarf",
        "voice": "soft",
        "personality": "kind",
    }
    actions = [
        "Mina the Cat carries a heavy basket of vegetables through the crowded market while a shopkeeper waves, camera tracks her from the side, warm afternoon light fills the street.",
        "Mina the Cat kneels beside her sick mother and gently adjusts a blanket, camera frames both characters in a quiet bedroom, soft morning light enters through the window.",
        "Mina the Cat hands a school notebook to her younger brother outside their small home, camera moves closer to their smiling faces, golden evening light warms the doorway.",
        "Mina the Cat opens an old wooden box and discovers a family photograph, camera holds on her surprised expression, a narrow beam of window light crosses the room."
    ]
    scenes = [{"description": action} for action in actions]
    response = {
        "choices": [{
            "message": {
                "content": json.dumps({"scenes": scenes})
            }
        }]
    }
    monkeypatch.setattr("yoddha.story.request_json", lambda *args, **kwargs: response)
    story = {
        "title": "A Nepali family story",
        "narration": "A long story about a family.",
        "character": identity,
        "scenes": [{"description": "Mina helps her mother in their home."}],
    }
    result = generate_motion_scenes("https://example.com/v1", "key", "model", story, 4)
    assert len(result) == 4
    assert len({item["description"] for item in result}) == 4


def test_ai_motion_shot_expansion_rejects_duplicate_shots(monkeypatch):
    from yoddha.story import generate_motion_scenes

    identity = {"name": "Mina", "species": "Cat"}
    duplicate = "Mina the Cat walks through the crowded Nepali village market carrying a small basket, camera follows her moving steps, warm afternoon light illuminates her face."
    response = {
        "choices": [{
            "message": {
                "content": json.dumps({
                    "scenes": [{"description": duplicate}, {"description": duplicate}]
                })
            }
        }]
    }
    monkeypatch.setattr("yoddha.story.request_json", lambda *args, **kwargs: response)
    story = {
        "title": "Story",
        "narration": "Story narration.",
        "character": identity,
        "scenes": [{"description": "Mina walks home."}],
    }
    with pytest.raises(ProviderError, match="duplicates or closely paraphrases another shot"):
        generate_motion_scenes("https://example.com/v1", "key", "model", story, 2)
