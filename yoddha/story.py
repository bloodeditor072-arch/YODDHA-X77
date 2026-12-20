import json
import re
import random
import uuid
from datetime import datetime, timezone
from typing import Any

from yoddha.errors import ProviderError
from yoddha.http_client import request_json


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

    response = request_json(
        "POST",
        f"{base_url}/chat/completions",
        headers={"Authorization": f"Bearer {api_key}"},
        body={
            "model": model,
            "temperature": 0.8,
            "max_tokens": 8192,
            "messages": [
                {
                    "role": "system",
                    "content": ((
                        "तपाईं अनुभवी नेपाली कथाकार हुनुहुन्छ। नेपाली देवनागरीमा "
                        "मनोरञ्जक नेपाली कथा देवनागरी लिपिमा लेख्नुहोस्। "
                        "कथा र narration पूर्ण रूपमा नेपाली भाषामा हुनुपर्छ। "
                        "अंग्रेजी शब्द narration मा प्रयोग नगर्नुहोस्। "
                        "कथा ८ देखि १० मिनेटमा सुनाउन मिल्ने विस्तृत र पूर्ण हुनुपर्छ। Narration करिब ९५० देखि ११०० नेपाली शब्दको हुनुपर्छ। "
                        "कथामा स्पष्ट सुरुवात, समस्या वा रोचक घटना, उत्कर्ष र "
                        "सन्तोषजनक अन्त्य हुनुपर्छ। पात्रको नाम, उमेर, सम्बन्ध र "
                        "घटनाक्रम सुरुदेखि अन्त्यसम्म मिल्नुपर्छ। बालबालिकालाई "
                        "वयस्कको वैवाहिक सम्बन्धमा नदेखाउनुहोस्। अस्वाभाविक "
                        "सम्बन्ध, अर्थहीन वाक्य, बनावटी शब्द र अनावश्यक दोहोराइ "
                        "नलेख्नुहोस्। संवाद नेपाली बोलचालको स्वाभाविक शैलीमा "
                        "लेख्नुहोस्। विधाअनुसार हास्य, भावना, रहस्य, डर, प्रेम, "
                        "पारिवारिक वा नैतिक सन्देश समावेश गर्नुहोस्। "
                        "केवल valid JSON दिनुहोस्, Markdown code fence नदिनुहोस्। "
                        "JSON संरचना: "
                        '{"title":"नेपाली शीर्षक","narration":"नेपाली कथा","scenes":[{"description":"English visual description"}]}। '
                        f"यस कथाको मुख्य जनावर पात्र {animal} हुनेछ। "
                            "कथाको मुख्य पात्र जनावर नै हुनुपर्छ। "
                            "हरेक scene मा त्यही जनावर प्रयोग गर्नुहोस्। "
                            "उसको अनुहार, आँखाको रङ, शरीर, फर, उचाइ, कपडा र accessories "
                            "सबै दृश्यमा समान राख्नुहोस्। "
                            "हरेक scene description मा मुख्य जनावरको पूरा visual identity "
                            "दोहोऱ्याएर लेख्नुहोस्। "
                            "Photorealistic cinematic 3D animated movie quality, "
                            "detailed realistic fur, expressive eyes, natural lighting, "
                            "professional character design र vertical composition वर्णन गर्नुहोस्। "
                            "कथाअनुसार अन्य जनावर पात्र पनि थप्न सकिन्छ। "
                            + "१२ देखि १८ वटा English scene descriptions दिनुहोस्। "
                        "हरेक दृश्य narration सँग मिल्नुपर्छ। कथा छोट्याएर समाप्त नगर्नुहोस् र सबै दृश्यमा कथाको क्रम कायम राख्नुहोस्।"
                    )
                    ),
                },
                {"role": "user", "content": f"कथा विधा: {category}" + (f"\nट्रेन्डिङ विषयबाट प्रेरणा: {topic.strip()}\nत्यस विषयलाई नक्कल नगरी मौलिक, रोचक नेपाली कथा बनाउनुहोस्।" if topic and topic.strip() else "")},
            ],
        },
        timeout=600,
    )
    try:
        content = response["choices"][0]["message"]["content"]
        if isinstance(content, list):
            content = ''.join(
                part.get('text', '') for part in content
                if isinstance(part, dict)
            )
        if not isinstance(content, str):
            raise TypeError('AI response content is not text')
        content = content.strip()
        lines = content.splitlines()
        if lines and lines[0].strip().startswith('```'):
            lines = lines[1:]
        if lines and lines[-1].strip() == '```':
            lines = lines[:-1]
        content = '\n'.join(lines).strip()
        start = content.find('{')
        end = content.rfind('}')
        if start < 0 or end < start:
            raise ValueError('No JSON object found in AI response')
        raw_json = content[start:end + 1]
        try:
            story = json.loads(raw_json)
        except json.JSONDecodeError:
            repaired_json = re.sub(
                r'\\(?!["\\/bfnrtu])',
                r'\\\\',
                raw_json
            )
            story = json.loads(repaired_json)
    except (KeyError, IndexError, TypeError, ValueError, json.JSONDecodeError) as error:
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
        "animal": animal,
        "title": title.strip(),
        "narration": narration.strip(),
        "scenes": normalized_scenes,
    }
