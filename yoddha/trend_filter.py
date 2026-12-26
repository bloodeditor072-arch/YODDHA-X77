import re

KEYWORDS = {
    "comedy": ["comedy", "funny", "comedy story", "जोक", "हास्य", "हँस"],
    "emotional": ["emotional", "heart touching", "heartbreaking", "tear jerking", "sad story", "sad", "दुःख", "दुखद", "रुवाउने", "बिछोड", "त्याग", "बलिदान", "गरिबी", "संघर्ष", "आमा", "बुबा", "परिवार", "माया"],
    "horror": ["horror", "ghost", "भूत", "डर", "रहस्य", "mystery"],
    "ai_animals": ["animal", "cat", "dog", "monkey", "जनावर", "बाँदर"],
    "love_family": ["love story", "relationship", "wedding", "बिहे", "प्रेम"],
    "moral": ["moral story", "inspiring", "motivation", "इमानदार", "सहयोग"],
}

REJECT = ["standings", " vs ", "विनिमयदर", "मौसम", "weather", "cricket"]

def classify_topic(title):
    text = re.sub(r"\s+", " ", (title or "").lower()).strip()
    if not text or any(word in text for word in REJECT):
        return None
    for style, words in KEYWORDS.items():
        if any(word in text for word in words):
            return style
    return None

def filter_story_topics(topics):
    return [
        {**item, "story_style": style}
        for item in topics
        if (style := classify_topic(item.get("title", "")))
    ]
