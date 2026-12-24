import json
import uuid
from datetime import datetime, timezone
from typing import Any

from yoddha.errors import ProviderError
from yoddha.http_client import request_json


def generate_story(base_url: str, api_key: str, model: str, category: str) -> dict[str, Any]:
    response = request_json(
        "POST",
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        body={
            "model": model,
            "temperature": 0.8,
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "तपाईं नेपाली कथाकार हुनुहुन्छ। नेपाली देवनागरीमा मौलिक, "
                        "परिवारमैत्री र दृश्यात्मक कथा लेख्नुहोस्। केवल JSON दिनुहोस्: "
                        '{"title":"...","narration":"...","scenes":[{"description":"..."}]}। '
                        "कथा ६० देखि १८० सेकेन्डको वाचनका लागि हो। कथा १ देखि ३ मिनेटभित्र सकिने गरी लेख्नुहोस्; १० मिनेटको लामो कथा नलेख्नुहोस्। प्रत्येक scene को "
                        "description छोटो English visual description हो, stock-photo "
                        "खोज्न मिल्ने गरी।"
                    ),
                },
                {"role": "user", "content": f"कथा विधा: {category}"},
            ],
        },
    )
    try:
        content = response["choices"][0]["message"]["content"]
        story = json.loads(content)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError) as error:
        raise ProviderError("Story provider returned an invalid chat completion") from error
    if not isinstance(story, dict):
        raise ProviderError("Generated story must be a JSON object")
    title = story.get("title")
    narration = story.get("narration")
    scenes = story.get("scenes")
    if not isinstance(title, str) or not title.strip():
        raise ProviderError("Generated story is missing a title")
    if not isinstance(narration, str) or not narration.strip():
        raise ProviderError("Generated story is missing narration")
    if not isinstance(scenes, list) or not scenes:
        raise ProviderError("Generated story must contain at least one scene")
    normalized_scenes = []
    for scene in scenes:
        description = scene.get("description") if isinstance(scene, dict) else None
        if not isinstance(description, str) or not description.strip():
            raise ProviderError("Every generated scene must have a description")
        normalized_scenes.append({"description": description.strip()})
    return {
        "id": str(uuid.uuid4()),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "category": category,
        "title": title.strip(),
        "narration": narration.strip(),
        "scenes": normalized_scenes,
    }
