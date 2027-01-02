import hashlib
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from yoddha.errors import PipelineError


YOUTUBE_SCOPE = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly"]


def _write_private_token(token_path: Path, token_json: str) -> None:
    token_path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=token_path.parent, delete=False
        ) as file:
            temporary_path = Path(file.name)
            os.fchmod(file.fileno(), 0o600)
            file.write(token_json)
            file.write("\n")
            file.flush()
            os.fsync(file.fileno())
        temporary_path.replace(token_path)
        os.chmod(token_path, 0o600)
    except OSError as error:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
        raise PipelineError(f"Unable to securely persist YouTube OAuth token: {error}") from error


def build_youtube_service(
    client_secrets: Path,
    token_path: Path,
    *,
    allow_interactive: bool | None = None,
):
    try:
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as error:
        raise PipelineError("Install the Google API dependencies to upload to YouTube") from error

    if allow_interactive is None:
        allow_interactive = os.getenv("GITHUB_ACTIONS", "").lower() != "true"

    credentials = None
    if token_path.is_file():
        try:
            credentials = Credentials.from_authorized_user_file(str(token_path), YOUTUBE_SCOPE)
        except (OSError, ValueError) as error:
            raise PipelineError("YouTube OAuth token file is invalid") from error
    if credentials and credentials.expired and credentials.refresh_token:
        try:
            credentials.refresh(Request())
        except (GoogleAuthError, OSError) as error:
            raise PipelineError(
                "YouTube OAuth token could not be refreshed. Reauthorize the account "
                "and replace YOUTUBE_TOKEN_JSON before publishing."
            ) from error
    if not credentials or not credentials.valid:
        if not client_secrets.is_file():
            raise PipelineError(
                f"YouTube OAuth client file is missing: {client_secrets}. "
                "Provide valid OAuth credentials before enabling publishing."
            )
        if not allow_interactive:
            raise PipelineError(
                "YouTube OAuth is not authorized for non-interactive publishing. "
                "Provide a valid authorized-user token with a refresh token; "
                "interactive OAuth is disabled in CI."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets), YOUTUBE_SCOPE)
        credentials = flow.run_local_server(port=0)
    _write_private_token(token_path, credentials.to_json())
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def verify_youtube_access(
    client_secrets: Path, token_path: Path, expected_channel_id: str
) -> None:
    """Verify read-only channel access before spending GPU time on a publish run."""
    if not token_path.is_file():
        raise PipelineError(
            f"YouTube authorized-user token is missing: {token_path}. "
            "Provide YOUTUBE_TOKEN_JSON before starting a publish run."
        )
    if not expected_channel_id.strip():
        raise PipelineError(
            "YOUTUBE_CHANNEL_ID is not configured; refusing to start a publish run."
        )
    service = build_youtube_service(
        client_secrets, token_path, allow_interactive=False
    )
    response = _request_with_retries(
        service.channels().list(part="id", mine=True, maxResults=50)
    )
    items = response.get("items")
    if not isinstance(items, list) or not items:
        raise PipelineError(
            "YouTube OAuth was accepted but no channel is accessible to this account."
        )
    if not any(
        isinstance(item, dict) and item.get("id") == expected_channel_id
        for item in items
    ):
        raise PipelineError(
            "YouTube OAuth does not resolve to the configured YOUTUBE_CHANNEL_ID. "
            "No story generation or upload was started."
        )


def _request_with_retries(request: Any, attempts: int = 3) -> Any:
    try:
        import httplib2
        from googleapiclient.errors import HttpError
    except ImportError as error:
        raise PipelineError("Install the Google API dependencies to upload to YouTube") from error
    for attempt in range(attempts):
        try:
            return request.execute()
        except (HttpError, httplib2.HttpLib2Error, OSError) as error:
            status = getattr(getattr(error, "resp", None), "status", None)
            retryable = status in {408, 429, 500, 502, 503, 504} or isinstance(
                error, (httplib2.HttpLib2Error, OSError)
            )
            if not retryable or attempt == attempts - 1:
                raise PipelineError(f"YouTube API request failed: {error}") from error
            time.sleep(min(2**attempt, 8))
    raise PipelineError("YouTube request exhausted retry attempts")


def upload_video(
    service: Any,
    video_path: Path,
    title: str,
    description: str,
    privacy_status: str = "private",
    existing_video_id: str | None = None,
    on_uploaded: Callable[[str], None] | None = None,
    status_timeout: int = 300,
    poll_interval: int = 5,
) -> dict[str, Any]:
    if privacy_status not in {"private", "unlisted", "public"}:
        raise ValueError(f"Unsupported YouTube privacy status: {privacy_status}")
    try:
        from googleapiclient.http import MediaFileUpload
        from googleapiclient.errors import HttpError
        import httplib2
    except ImportError as error:
        raise PipelineError("Install google-api-python-client to upload to YouTube") from error

    video_id = existing_video_id
    if not video_id:
        media = MediaFileUpload(
            str(video_path),
            mimetype="video/mp4",
            chunksize=8 * 1024 * 1024,
            resumable=True,
        )
        request = service.videos().insert(
            part="snippet,status",
            body={
                "snippet": {
                    "title": title[:100],
                    "description": description[:5000],
                    "categoryId": "24",
                },
                "status": {"privacyStatus": privacy_status, "selfDeclaredMadeForKids": False},
            },
            media_body=media,
        )
        response = None
        retry_count = 0
        while response is None:
            try:
                _, response = request.next_chunk()
                retry_count = 0
            except (HttpError, httplib2.HttpLib2Error, OSError) as error:
                status = getattr(getattr(error, "resp", None), "status", None)
                retryable = status in {408, 429, 500, 502, 503, 504} or isinstance(
                    error, (httplib2.HttpLib2Error, OSError)
                )
                if not retryable or retry_count >= 3:
                    raise PipelineError(f"YouTube resumable upload failed: {error}") from error
                time.sleep(min(2**retry_count, 8))
                retry_count += 1
        video_id = response.get("id")
        if not video_id:
            raise PipelineError("YouTube upload response did not contain a video ID")
        if on_uploaded is not None:
            on_uploaded(video_id)

    deadline = time.monotonic() + status_timeout
    while True:
        verification = _request_with_retries(
            service.videos().list(part="status,processingDetails", id=video_id)
        )
        items = verification.get("items", [])
        if not items:
            raise PipelineError(f"YouTube could not verify uploaded video {video_id}")
        item = items[0]
        status = item.get("status", {})
        actual_privacy = status.get("privacyStatus")
        if actual_privacy != privacy_status:
            raise PipelineError(
                f"YouTube privacy verification failed for {video_id}: "
                f"expected {privacy_status}, got {actual_privacy}"
            )
        upload_status = status.get("uploadStatus")
        processing_status = item.get("processingDetails", {}).get("processingStatus")
        if upload_status in {"failed", "rejected", "deleted"}:
            raise PipelineError(f"YouTube upload {video_id} ended with status {upload_status}")
        if processing_status in {"failed", "terminated"}:
            raise PipelineError(
                f"YouTube processing failed for {video_id}: {processing_status}"
            )
        if processing_status == "succeeded" or (
            upload_status == "processed" and processing_status is None
        ):
            return {
                "video_id": video_id,
                "url": f"https://www.youtube.com/watch?v={video_id}",
                "status": "uploaded",
                "privacy_status": actual_privacy,
                "upload_status": upload_status,
                "processing_status": processing_status,
            }
        if upload_status not in {"uploaded", "processed"} or processing_status not in {
            None,
            "processing",
        }:
            raise PipelineError(
                f"YouTube returned an unexpected upload status for {video_id}: "
                f"{upload_status}/{processing_status}"
            )
        if time.monotonic() >= deadline:
            raise PipelineError(f"Timed out checking YouTube processing status for {video_id}")
        time.sleep(poll_interval)


def upload_thumbnail(service: Any, video_id: str, thumbnail_path: Path) -> None:
    """Set a custom thumbnail on an already uploaded video."""
    if not video_id or not thumbnail_path.is_file():
        raise PipelineError("YouTube thumbnail upload requires a video ID and an image file")
    try:
        from googleapiclient.http import MediaFileUpload
    except ImportError as error:
        raise PipelineError("Install google-api-python-client to upload to YouTube") from error
    media = MediaFileUpload(str(thumbnail_path), mimetype="image/png", resumable=False)
    _request_with_retries(service.thumbnails().set(videoId=video_id, media_body=media))


def content_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()
