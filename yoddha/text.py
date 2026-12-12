import unicodedata


def tokenize_nepali(text: str) -> list[str]:
    """Split text into words without separating Devanagari vowel signs or marks."""
    words: list[str] = []
    current: list[str] = []
    for character in text:
        category = unicodedata.category(character)
        if category[0] in {"L", "M", "N"} or character in {"\u200c", "\u200d"}:
            current.append(character)
        elif current:
            words.append("".join(current))
            current.clear()
    if current:
        words.append("".join(current))
    return words


def subtitle_lines(text: str, max_characters: int = 42) -> list[str]:
    if max_characters < 1:
        raise ValueError("max_characters must be positive")
    lines: list[str] = []
    current: list[str] = []
    width = 0
    for word in text.split():
        if current and width + len(word) + 1 > max_characters:
            lines.append(" ".join(current))
            current = []
            width = 0
        current.append(word)
        width += len(word) + (1 if len(current) > 1 else 0)
    if current:
        lines.append(" ".join(current))
    return lines
