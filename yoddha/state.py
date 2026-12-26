import json
import os
import tempfile
from pathlib import Path
from typing import Any


class StateStore:
    def __init__(self, directory: Path):
        self.directory = directory
        self.directory.mkdir(parents=True, exist_ok=True)
        self.history_path = self.directory / "history.json"
        self.uploads_path = self.directory / "uploads.json"

    def _read(self, path: Path, default: Any) -> Any:
        if not path.exists():
            return default
        try:
            with path.open(encoding="utf-8") as file:
                return json.load(file)
        except (OSError, json.JSONDecodeError) as error:
            raise RuntimeError(f"Unable to read state file {path}: {error}") from error

    def _write(self, path: Path, value: Any) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=path.parent, delete=False
            ) as file:
                temporary_path = Path(file.name)
                json.dump(value, file, ensure_ascii=False, indent=2)
                file.write("\n")
                file.flush()
                os.fsync(file.fileno())
            temporary_path.replace(path)
        except OSError as error:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)
            raise RuntimeError(f"Unable to persist state file {path}: {error}") from error

    def history(self) -> list[dict[str, Any]]:
        value = self._read(self.history_path, [])
        if not isinstance(value, list):
            raise RuntimeError(f"Invalid history state in {self.history_path}")
        return value

    def uploads(self) -> dict[str, Any]:
        value = self._read(self.uploads_path, {})
        if not isinstance(value, dict):
            raise RuntimeError(f"Invalid upload state in {self.uploads_path}")
        return value

    def next_category(self, categories: list[str]) -> str:
        if not categories:
            raise ValueError("At least one story category is required")
        previous = self.history()
        last_category = previous[-1].get("category") if previous else None
        if last_category in categories:
            return categories[(categories.index(last_category) + 1) % len(categories)]
        return categories[0]

    def record_story(self, story: dict[str, Any]) -> None:
        history = self.history()
        history.append(story)
        self._write(self.history_path, history)

    def has_story_fingerprint(self, fingerprint: str) -> bool:
        return any(
            story.get("fingerprint") == fingerprint
            for story in self.history()
            if isinstance(story, dict)
        )

    def update_upload(self, content_hash: str, platform: str, status: dict[str, Any]) -> None:
        uploads = self.uploads()
        entry = uploads.setdefault(content_hash, {})
        entry[platform] = status
        self._write(self.uploads_path, uploads)

    def remove_upload(self, content_hash: str) -> None:
        uploads = self.uploads()
        if content_hash in uploads:
            del uploads[content_hash]
            self._write(self.uploads_path, uploads)
