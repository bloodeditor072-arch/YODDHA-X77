import json
import re
import random
import uuid
from datetime import datetime, timezone
from typing import Any

from yoddha.errors import ProviderError
from yoddha.http_client import request_json
from yoddha.image_provider import character_identity

RETRY_LIMIT = 3
CHARACTER_FIELDS = ("species", "name", "face", "fur_colors", "body_shape", "clothes", "accessories")


def _parse_story(response: dict[str, Any]) -> dict[str, Any]:
    try:
        content = response["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not isinstance(content, str):
            raise ValueError("response content is not text")
        content = content.strip()
        lines = content.splitlines()
        if lines and lines[0].strip().startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        content = "\n".join(lines).strip()
        start, end = content.find("{"), content.rfind("}")
        if start < 0 or end < start:
            raise ValueError("no JSON object found")
        raw_json = content[start:end + 1]
        try:
            story = json.loads(raw_json)
        except json.JSONDecodeError:
            story = json.loads(re.sub(r'\\(?!["\\/bfnrtu])', r"\\\\", raw_json))
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as error:
        raise ValueError(f"invalid JSON response: {error}") from error
    if not isinstance(story, dict):
        raise ValueError("response must be a JSON object")
    return story


def _validate_story(story: dict[str, Any], expected_animal: str) -> list[str]:
    problems = []
    if not isinstance(story.get("title"), str) or not story["title"].strip():
        problems.append("title is missing")
    narration = story.get("narration")
    if not isinstance(narration, str) or not narration.strip():
        problems.append("narration is missing")
    elif not 950 <= len(narration.split()) <= 1100:
        problems.append(f"narration has {len(narration.split())} words; required range is 950–1100")
    animal = story.get("animal")
    if not isinstance(animal, str) or not animal.strip():
        problems.append("animal protagonist is missing")
    elif animal.strip().lower() != expected_animal.lower():
        problems.append(f"animal must be the selected protagonist {expected_animal!r}")
    character = story.get("character")
    if not isinstance(character, dict):
        problems.append("character identity object is missing")
    else:
        missing = [key for key in CHARACTER_FIELDS if not isinstance(character.get(key), str) or not character[key].strip()]
        if missing:
            problems.append("character identity fields missing or empty: " + ", ".join(missing))
        elif isinstance(animal, str) and character["species"].strip().lower() != animal.strip().lower():
            problems.append("character species does not match animal protagonist")
    scenes = story.get("scenes")
    if not isinstance(scenes, list):
        problems.append("scenes must be a list")
    elif not 12 <= len(scenes) <= 18:
        problems.append(f"there are {len(scenes)} scenes; required range is 12–18")
    elif isinstance(character, dict) and not any(not isinstance(character.get(k), str) or not character[k].strip() for k in CHARACTER_FIELDS):
        protagonist = animal.strip().lower() if isinstance(animal, str) else ""
        name = character["name"].strip().lower()
        traits = [character[k].strip().lower() for k in CHARACTER_FIELDS if k != "species"]
        for index, scene in enumerate(scenes, 1):
            desc = scene.get("description") if isinstance(scene, dict) else None
            if not isinstance(desc, str) or len(desc.split()) < 18:
                problems.append(f"scene {index} needs a detailed English description of at least 18 words")
                continue
            lower = desc.lower()
            if not all(word.isascii() for word in desc.split()):
                problems.append(f"scene {index} description must be in English")
            if "camera" not in lower or "light" not in lower:
                problems.append(f"scene {index} must specify camera framing and lighting")
            if protagonist not in lower and name not in lower:
                problems.append(f"scene {index} does not identify protagonist {animal!r} or {character['name']!r}")
            absent = [trait for trait in traits if trait not in lower]
            if absent:
                problems.append(f"scene {index} omits consistent character traits: " + ", ".join(absent))
    return problems


def generate_story(base_url: str, api_key: str, model: str, category: str, topic: str | None = None) -> dict[str, Any]:

    # ANIMAL_CHARACTER_SYSTEM_V1
    animals = [
        "white lion", "rhesus monkey", "Bengal tiger",
        "red panda", "Asian elephant", "snow leopard",
        "Himalayan black bear", "red fox", "rabbit",
        "wolf", "deer", "leopard", "giant panda",
        "raccoon", "horse", "golden eagle"
    ]
    animal = random.choice(animals)

    messages = [
                {
                    "role": "system",
                    "content": ("You are an experienced Nepali storyteller. Return only valid JSON. The title and a complete 950–1100 word narration must be in Nepali Devanagari; write the story in नेपाली देवनागरीमा. "
                        "Use exactly one clearly identified animal protagonist and 12–18 detailed English scene descriptions. "
                        "JSON schema: title, narration, animal, character (species,name,face,fur_colors,body_shape,clothes,accessories), scenes (each with description). "
                        "Every scene must explicitly include the same protagonist and repeat the exact identity traits, with action, environment, camera framing and lighting. "
                        f"The protagonist animal is {animal}. Scenes must follow the narration in order.")
                },
                {"role": "user", "content": f"कथा विधा: {category}" + (f"\nट्रेन्डिङ विषयबाट प्रेरणा: {topic.strip()}\nत्यस विषयलाई नक्कल नगरी मौलिक कथा बनाउनुहोस्।" if topic and topic.strip() else "")},
            ]
    last_error = "unknown validation error"
    story = None
    for attempt in range(RETRY_LIMIT):
        response = request_json(
            "POST", f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}"},
            body={
            "model": model,
            "temperature": 0.8,
            "max_tokens": 8192,
            "messages": messages,
            }, timeout=600,
        )
        try:
            story = _parse_story(response)
            problems = _validate_story(story, animal)
        except ValueError as error:
            problems = [str(error)]
        if not problems:
            break
        last_error = "; ".join(problems)
        messages.append({"role": "assistant", "content": "The previous response failed validation."})
        messages.append({"role": "user", "content": "Correct the previous response. These exact requirements failed: " + last_error + ". Return a complete corrected JSON object satisfying every listed requirement."})
    else:
        raise ProviderError(f"Story generation failed validation after {RETRY_LIMIT} attempts: {last_error}")
    title, narration, scenes = story["title"], story["narration"], story["scenes"]
    character = story["character"]
    normalized_scenes = [{"description": scene["description"].strip()} for scene in scenes]
    identity = {key: character[key].strip() for key in CHARACTER_FIELDS}
    return {
        "id": str(uuid.uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "category": category,
        "animal": animal,
        "character": identity,
        "title": title.strip(),
        "narration": narration.strip(),
        "scenes": normalized_scenes,
    }
