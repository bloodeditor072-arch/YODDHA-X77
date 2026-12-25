from __future__ import annotations

import math

import pytest

from yoddha.config import Settings
from yoddha.local_story import generate_story
from yoddha.shot_planner import plan_motion_scenes


def test_story_provider_defaults_to_api_for_backward_compatibility():
    settings = Settings.from_env({})
    assert settings.story_provider == "api"


def test_story_provider_can_be_set_to_offline_without_api_key():
    settings = Settings.from_env({"STORY_PROVIDER": "offline"})
    assert settings.story_provider == "offline"
    assert settings.openai_api_key == ""


def test_offline_story_is_full_length_and_has_registered_character():
    story = generate_story("दुःखद भावनात्मक पारिवारिक कथा")
    words = len(story["narration"].split())
    assert 1200 <= words <= 1400
    assert story["character"]["species"] == story["animal"]
    assert len(story["scenes"]) >= 12
    assert all(story["character"]["name"] in scene["description"] for scene in story["scenes"])


def test_short_story_mode_is_compact_and_keeps_registered_character():
    story = generate_story("दुःखद भावनात्मक पारिवारिक कथा", short_mode=True)
    words = len(story["narration"].split())
    assert 150 <= words < 1200
    assert story["character"]["species"] == story["animal"]
    assert len(story["scenes"]) >= 12
    assert "अरूको सम्मान गर्नु र आफ्नो जिम्मेवारी पूरा गर्नु" in story["narration"]


def test_offline_motion_planner_creates_96_distinct_action_prompts():
    scenes = [
        {"description": f"Registered protagonist scene {index}; Nepali home setting, camera framing and natural light."}
        for index in range(12)
    ]
    planned = plan_motion_scenes(scenes, narration_seconds=480)
    assert len(planned) == 96
    descriptions = [item["description"] for item in planned]
    assert len(set(descriptions)) == 96
    assert all("camera framing" in item for item in descriptions)
    assert all("continuous believable body movement" in item for item in descriptions)


def test_offline_motion_planner_rejects_capacity_overflow():
    scenes = [{"description": f"Scene {index}"} for index in range(2)]
    with pytest.raises(ValueError, match="capacity"):
        plan_motion_scenes(scenes, narration_seconds=130)


def test_offline_motion_planner_rejects_invalid_duration():
    with pytest.raises(ValueError, match="positive finite"):
        plan_motion_scenes([{"description": "valid scene"}], math.inf)
