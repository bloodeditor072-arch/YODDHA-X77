import hashlib
import time
from pathlib import Path
from typing import Any, Callable

from yoddha.errors import PipelineError


YOUTUBE_SCOPE = ["https://www.googleapis.com/auth/youtube.upload"]


def build_youtube_service(client_secrets: Path, token_path: Path):
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from google_auth_oauthlib.flow import InstalledAppFlow
        from googleapiclient.discovery import build
    except ImportError as error:
        raise PipelineError("Install the Google API dependencies to upload to YouTube") from error

    credentials = None
    if token_path.exists():
        credentials = Credentials.from_authorized_user_file(str(token_path), YOUTUBE_SCOPE)
    if credentials and credentials.expired and credentials.refresh_token:
        credentials.refresh(Request())
    if not credentials or not credentials.valid:
        if not client_secrets.is_file():
            raise PipelineError(
                f"YouTube OAuth client file is missing: {client_secrets}. "
                "Provide valid OAuth credentials before enabling publishing."
            )
        flow = InstalledAppFlow.from_client_secrets_file(str(client_secrets), YOUTUBE_SCOPE)
        credentials = flow.run_local_server(port=0)
    token_path.parent.mkdir(parents=True, exist_ok=True)
    token_path.write_text(credentials.to_json(), encoding="utf-8")
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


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

    verification = _request_with_retries(
        service.videos().list(part="status", id=video_id)
    )
    items = verification.get("items", [])
    if not items:
        raise PipelineError(f"YouTube could not verify uploaded video {video_id}")
    actual_privacy = items[0].get("status", {}).get("privacyStatus")
    if actual_privacy != privacy_status:
        raise PipelineError(
            f"YouTube privacy verification failed for {video_id}: "
            f"expected {privacy_status}, got {actual_privacy}"
        )
    return {"video_id": video_id, "status": "uploaded", "privacy_status": actual_privacy}


def content_hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while chunk := file.read(1024 * 1024):
            digest.update(chunk)
    return digest.hexdigest()
