"""Plan distinct AI-generated motion shots to cover a narration without looping footage."""
from __future__ import annotations

import math
from typing import Any

# Each generated Wan2.1 clip is 81 frames at 16 fps (about 5.06 seconds).
DEFAULT_CLIP_SECONDS = 5.0

SHOT_DIRECTIONS = (
    "wide establishing composition; character enters the location with purposeful movement; slow camera dolly forward",
    "medium side-tracking composition; character walks naturally while performing the scene action",
    "close-up on the character's expressive face; subtle eye movement and a clear emotional reaction",
    "over-the-shoulder composition; character looks toward the other people or important object in the scene",
    "low-angle medium composition; character makes a readable hand gesture while speaking or acting",
    "detail shot of the character's hands interacting with a relevant prop, followed by a natural head turn",
    "three-quarter profile composition; character pauses, looks around, then continues the scene action",
    "two-shot composition with a supporting character; natural conversational gestures and eye contact",
    "moving follow shot from behind; character crosses the environment with believable body mechanics",
    "medium frontal composition; character reacts to a new event with a distinct facial expression",
    "side close-up; character makes a deliberate decision and begins a new physical action",
    "wide closing composition; character completes the action as the camera slowly pulls back",
)

SHOT_CYCLE_BEATS = (
    "begin the action with a visible change in posture and a purposeful first step",
    "continue the same story beat while interacting with a meaningful nearby object",
    "show a restrained emotional reaction, then make a clear physical decision",
    "perform a distinct two-handed action with natural weight and follow-through",
    "turn toward another character and communicate through expressive eye contact",
    "move through the environment while reacting to a new story detail",
    "pause, notice a consequence, and respond with a different readable gesture",
    "complete the beat with a decisive action that leads into the next moment",
)


def plan_motion_scenes(
    scenes: list[dict[str, Any]],
    narration_seconds: float,
    clip_seconds: float = DEFAULT_CLIP_SECONDS,
) -> list[dict[str, str]]:
    """Expand story beats into unique short shots sufficient for the full voice track.

    The renderer must play every generated clip once. This planner deliberately
    creates enough separately prompted shots instead of relying on repeated clips.
    """
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("At least one story scene is required")
    if not math.isfinite(narration_seconds) or narration_seconds <= 0:
        raise ValueError("Narration duration must be a positive finite number")
    if not math.isfinite(clip_seconds) or clip_seconds <= 0:
        raise ValueError("Clip duration must be a positive finite number")

    descriptions = []
    for index, scene in enumerate(scenes):
        if not isinstance(scene, dict) or not isinstance(scene.get("description"), str) or not scene["description"].strip():
            raise ValueError(f"Story scene {index + 1} has no valid description")
        descriptions.append(scene["description"].strip())

    shot_count = math.ceil(narration_seconds / clip_seconds)
    planned: list[dict[str, str]] = []
    for index in range(shot_count):
        story_beat_index = index % len(descriptions)
        cycle_index = index // len(descriptions)
        base = descriptions[story_beat_index]
        # Rotate camera direction on each return to a story beat; otherwise a 12-beat
        # story would repeat the same camera/action pairing every 12 generated clips.
        direction_index = (index + cycle_index * 5) % len(SHOT_DIRECTIONS)
        direction = SHOT_DIRECTIONS[direction_index]
        cycle_beat = SHOT_CYCLE_BEATS[cycle_index % len(SHOT_CYCLE_BEATS)]
        beat_number = index + 1
        planned.append({
            "description": (
                f"{base} Shot {beat_number} of {shot_count}; story beat "
                f"{story_beat_index + 1}, variation {cycle_index + 1}. "
                f"Physical acting variation: {cycle_beat}. "
                f"Camera and acting direction: {direction}. "
                "Create a new continuous moving 3D animated film take with a distinct "
                "body action and camera composition; do not reuse an earlier take."
            )
        })
    return planned
