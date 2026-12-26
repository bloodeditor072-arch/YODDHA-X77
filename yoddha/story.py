import json
import re
import random
import uuid
from difflib import SequenceMatcher
from datetime import datetime, timezone
from typing import Any

from yoddha.errors import ProviderError
from yoddha.http_client import request_json
from yoddha.image_provider import character_identity, identity_prompt

RETRY_LIMIT = 3
CHARACTER_FIELDS = ("name", "species", "gender", "face", "fur_colors", "body_shape", "clothes", "accessories", "voice", "personality")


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


def _validate_story(story: dict[str, Any], expected_animal: str, expected_character: dict[str, str] | None = None) -> list[str]:
    problems = []
    if not isinstance(story.get("title"), str) or not story["title"].strip():
        problems.append("title is missing")
    narration = story.get("narration")
    if not isinstance(narration, str) or not narration.strip():
        problems.append("narration is missing")
    elif not 1200 <= len(narration.split()) <= 1400:
        problems.append(f"narration has {len(narration.split())} words; required range is 1200–1400")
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
        elif expected_character and any(character.get(key, "").strip() != expected_character[key] for key in CHARACTER_FIELDS):
            problems.append("character identity does not match the selected central registry character")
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
    animals = ["Lion", "Tiger", "Bear", "Monkey", "Fox", "Rabbit", "Dog", "Cat", "Elephant", "Deer", "Panda", "Wolf"]
    animal = random.choice(animals)
    identity = character_identity(animal)
    animal = identity["species"]

    messages = [
                {
                    "role": "system",
                    "content": ("You are an experienced Nepali screenwriter creating realistic human-life social dramas starring anthropomorphic animal people. Return only valid JSON. "
                        "The title and a complete 1200–1400 word narration must be in Nepali Devanagari; write in नेपाली देवनागरीमा. "
                        "The animal characters live like ordinary people in modern Nepali society: families, marriage, children, school, jobs, offices, shops, hospitals, rent, debt, business, friendship, relationships, responsibility and money problems. "
                        "Write a deeply moving, tear-jerking but believable Nepali family/social drama that creates empathy and emotional catharsis. The narration must open with a gripping cinematic cold-open hook in the first 1–2 sentences (a vivid emotional moment or unanswered question), then include a brief natural YODDHA-X77 channel welcome without delaying the story. End with an emotionally satisfying final beat followed by a warm, concise spoken call-to-action asking viewers to Like, Share and Subscribe to YODDHA-X77. Keep the complete narration, including the welcome and call-to-action, within 1200–1400 Nepali words. Center a vulnerable protagonist facing poverty, illness, parental sacrifice, separation, abandonment, grief, debt, a lost opportunity, or a painful family choice. Build emotion through specific scenes, restrained dialogue, sacrifice, consequences and a humane, earned resolution; do not use cheap shock, cruelty, graphic harm or manipulative false tragedy. "
                        "This is NOT an animal fable, jungle adventure, wildlife rescue, forest story, fairy tale or moral lesson for animals. No wild-animal behavior, magical powers or environmental rescue plots. The animal characters are human-like members of Nepali society. "
                        "Use exactly one registered animal protagonist and 12–18 detailed English scene descriptions. "
                        "JSON schema: title, narration, animal, character (species,name,gender,face,fur_colors,body_shape,clothes,accessories,voice,personality), scenes (each with description). "
                        "Every scene must explicitly include the same protagonist and repeat the exact identity traits, with a realistic human-life action, Nepali environment, camera framing and lighting. Visuals must contain absolutely no visible writing: no Nepali or English letters, captions, subtitles, signs, labels, watermarks, logos, UI text, or pseudo-text; keep all generated frames purely cinematic imagery. Any required Nepali on-screen text must be added later as a separate verified overlay using a Unicode Devanagari font (Noto Sans Devanagari), never generated inside the image. "
                        f"The protagonist is the registered character {identity_prompt(identity)}. Do not change any identity detail. Scenes follow narration in order.")
                },
                {"role": "user", "content": f"कथा विधा: {category}" + (f"\nट्रेन्डिङ विषयबाट प्रेरणा: {topic.strip()}\nत्यस विषयलाई नक्कल नगरी मौलिक कथा बनाउनुहोस्।" if topic and topic.strip() else "")},
            ]
    last_error = "unknown validation error"
    story = None
    for attempt in range(RETRY_LIMIT):
        response = request_json(
            "POST", f"{base_url}/chat/completions",
            headers={"Authorization": f"Bearer {api_key}", "User-Agent": "YODDHA-X77/1.0 (AI story production)"},
            body={
            "model": model,
            "temperature": 0.8,
            "max_tokens": 8192,
            "messages": messages,
            }, timeout=600,
        )
        try:
            story = _parse_story(response)
            problems = _validate_story(story, animal, identity)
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
    identity = dict(identity)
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


def generate_motion_scenes(
    base_url: str,
    api_key: str,
    model: str,
    story: dict[str, Any],
    shot_count: int,
) -> list[dict[str, str]]:
    """Ask the configured AI story provider for genuinely distinct chronological film shots."""
    if not isinstance(shot_count, int) or not 1 <= shot_count <= 120:
        raise ValueError("shot_count must be an integer between 1 and 120")
    narration = story.get("narration")
    scenes = story.get("scenes")
    character = story.get("character")
    if not isinstance(narration, str) or not narration.strip():
        raise ValueError("story narration is required for motion-shot expansion")
    if not isinstance(scenes, list) or not scenes:
        raise ValueError("original story scenes are required for motion-shot expansion")
    if not isinstance(character, dict) or not character.get("name") or not character.get("species"):
        raise ValueError("registered character identity is required for motion-shot expansion")

    source_beats = [
        str(item.get("description", "")).strip()
        for item in scenes
        if isinstance(item, dict) and str(item.get("description", "")).strip()
    ]
    if not source_beats:
        raise ValueError("original story has no usable scene descriptions")

    messages = [
        {
            "role": "system",
            "content": (
                "You are a feature-film storyboard director. Return only valid JSON with one key: scenes. "
                "Create exactly the requested number of chronologically ordered, individually filmable "
                "moving-video shots for the supplied Nepali social-drama narration. Every shot must depict "
                "a concrete new action or story beat that advances, reacts to, or meaningfully reframes the "
                "story. Do not merely change camera angle, zoom, framing, or lighting while repeating the "
                "same action. Vary physical actions, interactions, props, emotional reactions, locations, "
                "and supporting-character exchanges while preserving the original plot and chronological order. "
                "Each description must be 25–45 English words and include the protagonist by name or species, "
                "a visible physical action, a relevant environment or prop, camera framing, and lighting. "
                "Do not add text, captions, subtitles, signs, logos, or watermarks to the image. "
                "Do not introduce contradictory events or change character identity. "
                "JSON shape: {\"scenes\":[{\"description\":\"...\"}]}."
            ),
        },
        {
            "role": "user",
            "content": (
                f"Create exactly {shot_count} distinct film shots.\n"
                f"Story title: {story.get('title', '')}\n"
                f"Protagonist: {character.get('name')} ({character.get('species')})\n"
                f"Registered identity: {json.dumps(character, ensure_ascii=False)}\n"
                f"Full narration in chronological order:\n{narration}\n"
                f"Original story beats in order:\n{json.dumps(source_beats, ensure_ascii=False)}"
            ),
        },
    ]
    response = request_json(
        "POST",
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}", "User-Agent": "YODDHA-X77/1.0 (AI story production)"},
        body={
            "model": model,
            "temperature": 0.65,
            "max_tokens": 8192,
            "messages": messages,
        },
        timeout=600,
    )
    expanded = _parse_story(response)
    generated = expanded.get("scenes")
    if not isinstance(generated, list) or len(generated) != shot_count:
        actual = len(generated) if isinstance(generated, list) else "invalid"
        raise ProviderError(
            f"AI motion-shot expansion returned {actual} scenes; exactly {shot_count} are required"
        )

    normalized = []
    fingerprints = set()
    normalized_texts = []
    for index, item in enumerate(generated, 1):
        description = item.get("description") if isinstance(item, dict) else None
        if not isinstance(description, str) or not 25 <= len(description.split()) <= 45:
            raise ProviderError(f"AI motion shot {index} must contain 25–45 words of detailed action")
        if not description.isascii():
            raise ProviderError(f"AI motion shot {index} must use English visual instructions")
        lowered = " ".join(description.lower().split())
        if lowered in fingerprints or any(
            SequenceMatcher(None, lowered, previous).ratio() >= 0.90
            for previous in normalized_texts
        ):
            raise ProviderError(f"AI motion shot {index} duplicates or closely paraphrases another shot")
        fingerprints.add(lowered)
        normalized_texts.append(lowered)
        if character["name"].lower() not in lowered and character["species"].lower() not in lowered:
            raise ProviderError(f"AI motion shot {index} omits the registered protagonist")
        if "camera" not in lowered or "light" not in lowered:
            raise ProviderError(f"AI motion shot {index} omits camera framing or lighting")
        normalized.append({"description": description.strip()})
    return normalized
