import json
import subprocess
from pathlib import Path
from typing import Any

from yoddha.config import Settings
from yoddha.errors import PipelineError
from yoddha.elevenlabs import synthesize_voice
from yoddha.pexels import fetch_scene_image
from yoddha.render import render_video, validate_video
from yoddha.state import StateStore
from yoddha.story import generate_story
from yoddha.tiktok import upload_video as upload_tiktok
from yoddha.text import story_fingerprint
from yoddha.youtube import build_youtube_service, content_hash, upload_video as upload_youtube


DRY_RUN_STORY = {
    "id": "dry-run-preview",
    "created_at": "dry-run",
    "category": "नैतिक कथा",
    "title": "दया र सहयोग",
    "narration": "यो परीक्षण कथा हो। सहयोग र दयाले हाम्रो समाजलाई बलियो बनाउँछ।",
    "scenes": [
        {"description": "sunrise over green hills"},
        {"description": "people helping their community"},
    ],
}


def _run_media(command: list[str]) -> None:
    try:
        subprocess.run(command, check=True, capture_output=True, text=True)
    except FileNotFoundError as error:
        raise PipelineError(f"Required media tool is unavailable: {command[0]}") from error
    except subprocess.CalledProcessError as error:
        details = error.stderr[-2000:] if error.stderr else str(error)
        raise PipelineError(f"Dry-run media generation failed: {details}") from error


def _create_dry_run_assets(settings: Settings) -> tuple[Path, list[Path], Path]:
    directory = settings.output_directory / "dry-run"
    directory.mkdir(parents=True, exist_ok=True)
    images = [directory / "scene-1.png", directory / "scene-2.png"]
    colors = ["0x356859", "0x947d52"]
    for image, color in zip(images, colors):
        _run_media(
            [
                settings.ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s=540x960:d=1",
                "-frames:v",
                "1",
                str(image),
            ]
        )
    voice = directory / "synthetic-voice.wav"
    _run_media(
        [
            settings.ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=5",
            "-c:a",
            "pcm_s16le",
            str(voice),
        ]
    )
    return directory, images, voice


def _require_publish_credentials(settings: Settings) -> None:
    missing = []
    if not settings.tiktok_access_token:
        missing.append("TIKTOK_ACCESS_TOKEN")
    if not settings.youtube_client_secrets.is_file():
        missing.append("YOUTUBE_CLIENT_SECRETS")
    if not settings.youtube_token.is_file():
        missing.append("YOUTUBE_TOKEN")
    if missing:
        raise PipelineError(
            "Publishing requires valid credentials; missing: " + ", ".join(missing)
        )
    try:
        client = json.loads(settings.youtube_client_secrets.read_text(encoding="utf-8"))
        token = json.loads(settings.youtube_token.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise PipelineError("YouTube OAuth credential files must contain valid JSON") from error
    client_config = client.get("installed", client.get("web")) if isinstance(client, dict) else None
    if (
        not isinstance(client_config, dict)
        or not client_config.get("client_id")
        or not client_config.get("client_secret")
    ):
        raise PipelineError("YouTube client secrets JSON is missing its OAuth client configuration")
    if not isinstance(token, dict) or not token.get("refresh_token"):
        raise PipelineError("YouTube token JSON must contain an OAuth refresh_token")


def _upload_once(
    store: StateStore,
    digest: str,
    platform: str,
    upload: Any,
) -> dict[str, Any]:
    existing = store.uploads().get(digest, {}).get(platform)
    if existing is None:
        store.update_upload(digest, platform, {"status": "in_progress"})
        return upload(None)
    if existing.get("status") == "queued":
        store.update_upload(digest, platform, {"status": "in_progress"})
        return upload(None)
    if existing.get("status") == "uploaded":
        return upload(existing)
    if existing.get("video_id") or existing.get("publish_id"):
        return upload(existing)
    raise PipelineError(
        f"A previous {platform} upload attempt for this video has no verified remote ID. "
        "Check the account before clearing its upload state; retrying could duplicate a post."
    )


def _resume_incomplete_uploads(settings: Settings, store: StateStore) -> list[str]:
    recovered: list[str] = []
    expected_platforms = {"youtube", "tiktok"}
    for digest, platform_states in store.uploads().items():
        if not isinstance(platform_states, dict):
            raise PipelineError(f"Invalid upload state for content hash {digest}")
        platforms = expected_platforms.intersection(platform_states)
        if not platforms:
            continue
        for platform in platforms:
            if not isinstance(platform_states[platform], dict):
                raise PipelineError(f"Invalid {platform} upload state for {digest[:12]}")
        if platforms == expected_platforms and all(
            platform_states[platform].get("status") == "uploaded"
            and platform_states[platform].get(
                "video_id" if platform == "youtube" else "publish_id"
            )
            for platform in expected_platforms
        ):
            continue
        if platforms == expected_platforms and all(
            platform_states[platform].get("status") == "queued"
            for platform in expected_platforms
        ):
            store.remove_upload(digest)
            continue
        if platforms != expected_platforms:
            raise PipelineError(
                f"Previous publication {digest[:12]} is incomplete. The rendered media is "
                "not available for resuming the missing platform; inspect both accounts "
                "before changing this state. No new video was generated."
            )

        for platform in sorted(expected_platforms):
            entry = platform_states[platform]
            if not isinstance(entry, dict):
                raise PipelineError(f"Invalid {platform} upload state for {digest[:12]}")
            remote_id = entry.get("video_id" if platform == "youtube" else "publish_id")
            if entry.get("status") == "uploaded" and remote_id:
                continue
            if platform == "youtube" and entry.get("video_id"):
                service = build_youtube_service(
                    settings.youtube_client_secrets, settings.youtube_token
                )
                result = upload_youtube(
                    service,
                    Path("."),
                    "",
                    "",
                    privacy_status=settings.youtube_privacy_status,
                    existing_video_id=entry["video_id"],
                )
            elif platform == "tiktok" and entry.get("publish_id"):
                result = upload_tiktok(
                    settings.tiktok_access_token,
                    Path("."),
                    "",
                    privacy_level=settings.tiktok_privacy_level,
                    existing_publish_id=entry["publish_id"],
                )
            else:
                raise PipelineError(
                    f"Previous {platform} publication {digest[:12]} has no remote ID. "
                    "Check the account and resolve this state before retrying; no new "
                    "video was generated."
                )
            store.update_upload(digest, platform, {**result, "status": "uploaded"})
        recovered.append(digest)
    return recovered


def _publish(
    settings: Settings,
    store: StateStore,
    story: dict[str, Any],
    video_path: Path,
) -> dict[str, Any]:
    _require_publish_credentials(settings)
    if settings.youtube_privacy_status not in {"private", "unlisted", "public"}:
        raise PipelineError("YOUTUBE_PRIVACY_STATUS must be private, unlisted, or public")
    digest = content_hash(video_path)
    uploads: dict[str, Any] = {}
    for platform in ("youtube", "tiktok"):
        if platform not in store.uploads().get(digest, {}):
            store.update_upload(digest, platform, {"status": "queued"})
    youtube_service = build_youtube_service(
        settings.youtube_client_secrets, settings.youtube_token
    )

    def youtube_upload(existing: dict[str, Any] | None) -> dict[str, Any]:
        existing_id = existing.get("video_id") if existing else None

        def remember(video_id: str) -> None:
            store.update_upload(
                digest,
                "youtube",
                {"status": "uploaded_unverified", "video_id": video_id},
            )

        result = upload_youtube(
            youtube_service,
            video_path,
            story["title"],
            f"{story['category']} | नेपाली कथा भिडियो",
            privacy_status=settings.youtube_privacy_status,
            existing_video_id=existing_id,
            on_uploaded=remember,
        )
        store.update_upload(digest, "youtube", result)
        return result

    uploads["youtube"] = _upload_once(store, digest, "youtube", youtube_upload)

    def tiktok_upload(existing: dict[str, Any] | None) -> dict[str, Any]:
        publish_id = existing.get("publish_id") if existing else None

        def remember(publish_id: str) -> None:
            store.update_upload(
                digest,
                "tiktok",
                {"status": "uploading", "publish_id": publish_id},
            )

        result = upload_tiktok(
            settings.tiktok_access_token,
            video_path,
            story["title"],
            privacy_level=settings.tiktok_privacy_level,
            existing_publish_id=publish_id,
            on_initialized=remember,
        )
        store.update_upload(digest, "tiktok", {**result, "status": "uploaded"})
        return result

    uploads["tiktok"] = _upload_once(store, digest, "tiktok", tiktok_upload)
    return uploads


def run_pipeline(settings: Settings, publish: bool = False) -> dict[str, Any]:
    if settings.dry_run and publish:
        raise PipelineError("Dry-run mode cannot publish videos")
    settings.output_directory.mkdir(parents=True, exist_ok=True)
    if settings.dry_run:
        directory, images, voice = _create_dry_run_assets(settings)
        video_path = directory / "preview.mp4"
        render_video(
            DRY_RUN_STORY,
            images,
            voice,
            video_path,
            settings.ffmpeg,
            settings.ffprobe,
        )
        validation = validate_video(video_path, settings.ffprobe, ffmpeg=settings.ffmpeg)
        return {
            "status": "dry_run_validated",
            "video": str(video_path),
            "validation": validation,
            "published": False,
        }

    settings.require_production_credentials()
    if publish:
        _require_publish_credentials(settings)
    if not settings.categories:
        raise PipelineError("STORY_CATEGORIES must contain at least one category")
    store = StateStore(settings.state_directory)
    if publish:
        resumed = _resume_incomplete_uploads(settings, store)
        if resumed:
            return {
                "status": "recovered_uploads",
                "recovered_hashes": resumed,
                "published": False,
            }
    category = store.next_category(list(settings.categories))
    story = generate_story(
        settings.openai_base_url,
        settings.openai_api_key,
        settings.openai_model,
        category,
    )
    fingerprint = story_fingerprint(story["narration"])
    if store.has_story_fingerprint(fingerprint):
        raise PipelineError(
            f"Generated story duplicates previously recorded narration "
            f"(fingerprint {fingerprint[:12]}); it was not rendered or published."
        )
    store.record_story(
        {
            "id": story["id"],
            "created_at": story["created_at"],
            "category": story["category"],
            "title": story["title"],
            "fingerprint": fingerprint,
        }
    )
    story_directory = settings.output_directory / story["id"]
    story_directory.mkdir(parents=True, exist_ok=True)
    story_file = story_directory / "story.json"
    story_file.write_text(json.dumps(story, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    voice_path = story_directory / "narration.mp3"
    synthesize_voice(
        settings.elevenlabs_api_key,
        settings.elevenlabs_voice_id,
        story["narration"],
        voice_path,
    )
    image_paths = []
    for index, scene in enumerate(story["scenes"], start=1):
        image_path = story_directory / f"scene-{index:03}.jpg"
        fetch_scene_image(settings.pexels_api_key, scene["description"], image_path)
        image_paths.append(image_path)
    video_path = story_directory / "final.mp4"
    render_video(
        story,
        image_paths,
        voice_path,
        video_path,
        settings.ffmpeg,
        settings.ffprobe,
    )
    validation = validate_video(video_path, settings.ffprobe, ffmpeg=settings.ffmpeg)
    result: dict[str, Any] = {
        "status": "validated",
        "story_id": story["id"],
        "video": str(video_path),
        "validation": validation,
        "published": False,
    }
    if publish:
        result["uploads"] = _publish(settings, store, story, video_path)
        result["published"] = True
        result["status"] = "published"
    return result
