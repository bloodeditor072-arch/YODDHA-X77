"""Create distinct chronological moving-action prompts without a paid LLM."""
from __future__ import annotations

import math
from typing import Any


DEFAULT_CLIP_SECONDS = 5.0

# Each beat changes what the protagonist physically does, not merely the camera.
ACTION_BEATS = (
    "The protagonist enters the space, slows down, and takes in the situation before moving closer.",
    "The protagonist notices a meaningful object, turns toward it, and carefully approaches it.",
    "The protagonist reaches out, picks up or examines the relevant object, and reacts to what is discovered.",
    "The protagonist turns toward a family member and communicates concern through clear natural gestures.",
    "The protagonist listens closely, lowers their gaze, and responds with a restrained emotional expression.",
    "The protagonist makes a practical decision, gathers the needed belongings, and begins carrying it out.",
    "The protagonist completes a small but meaningful task while another character watches and responds.",
    "The protagonist pauses after the difficult moment, takes a breath, and shows a visible change in emotion.",
    "The protagonist shares the next step with a supporting character, who answers with a distinct gesture.",
    "The protagonist moves through the environment carrying a relevant item, with purposeful natural body motion.",
    "The protagonist faces the immediate consequence, acknowledges it, and chooses a constructive next action.",
    "The protagonist finishes the scene action and transitions naturally toward the next story moment.",
)

CAMERA_DIRECTIONS = (
    "wide establishing camera framing",
    "medium side-tracking camera framing",
    "expressive close-up camera framing",
    "over-the-shoulder camera framing",
    "low-angle medium camera framing",
    "detail-focused camera framing",
    "three-quarter profile camera framing",
    "two-character camera framing",
    "moving follow camera framing",
    "medium frontal camera framing",
    "side close-up camera framing",
    "wide closing camera framing",
)


def plan_motion_scenes(
    scenes: list[dict[str, Any]],
    narration_seconds: float,
    clip_seconds: float = DEFAULT_CLIP_SECONDS,
) -> list[dict[str, str]]:
    """Expand chronological story beats into individually prompted action shots.

    The planner never repeats a source clip. Each output is a separate Wan prompt
    with a distinct physical action beat and camera direction.
    """
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("At least one story scene is required")
    if not math.isfinite(narration_seconds) or narration_seconds <= 0:
        raise ValueError("Narration duration must be a positive finite number")
    if not math.isfinite(clip_seconds) or clip_seconds <= 0:
        raise ValueError("Clip duration must be a positive finite number")

    descriptions: list[str] = []
    for index, scene in enumerate(scenes):
        if (
            not isinstance(scene, dict)
            or not isinstance(scene.get("description"), str)
            or not scene["description"].strip()
        ):
            raise ValueError(f"Story scene {index + 1} has no valid description")
        descriptions.append(scene["description"].strip())

    shot_count = math.ceil(narration_seconds / clip_seconds)
    if shot_count > len(descriptions) * len(ACTION_BEATS):
        raise ValueError(
            f"{shot_count} shots exceed the offline planner capacity of "
            f"{len(descriptions) * len(ACTION_BEATS)} distinct story-action beats"
        )

    planned: list[dict[str, str]] = []
    for index in range(shot_count):
        scene_index = min(
            len(descriptions) - 1,
            (index * len(descriptions)) // shot_count,
        )
        scene_start = math.ceil(scene_index * shot_count / len(descriptions))
        beat_index = index - scene_start
        action = ACTION_BEATS[beat_index]
        camera = CAMERA_DIRECTIONS[index % len(CAMERA_DIRECTIONS)]
        base = descriptions[scene_index]
        prompt = (
            f"{base} Distinct shot {index + 1} of {shot_count}. {action} Use {camera}; natural cinematic light, "
            "continuous believable body movement, expressive face and hands, "
            f"chronological story shot {index + 1} of {shot_count}. "
            "Keep the same registered protagonist identity and Nepal setting. "
            "No text, subtitles, logos, watermarks, still frames, or slideshow."
        )
        planned.append({"description": prompt})

    fingerprints = [item["description"].casefold() for item in planned]
    if len(fingerprints) != len(set(fingerprints)):
        raise ValueError("Offline motion planner produced duplicate shot prompts")
    return planned
