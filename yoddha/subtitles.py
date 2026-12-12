from pathlib import Path

from yoddha.text import subtitle_lines


def _timestamp(seconds: float) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, milliseconds = divmod(milliseconds, 3_600_000)
    minutes, milliseconds = divmod(milliseconds, 60_000)
    whole_seconds, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02}:{minutes:02}:{whole_seconds:02},{milliseconds:03}"


def write_srt(text: str, duration: float, destination: Path) -> None:
    lines = subtitle_lines(text)
    if not lines or duration <= 0:
        raise ValueError("Subtitles require text and a positive duration")
    weights = [max(1, len(line)) for line in lines]
    total_weight = sum(weights)
    elapsed = 0.0
    blocks = []
    for index, (line, weight) in enumerate(zip(lines, weights), start=1):
        start = elapsed
        elapsed += duration * weight / total_weight
        if index == len(lines):
            elapsed = duration
        blocks.append(
            f"{index}\n{_timestamp(start)} --> {_timestamp(elapsed)}\n{line}\n"
        )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text("\n".join(blocks), encoding="utf-8")
