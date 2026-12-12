import json
import math
import time
from pathlib import Path
from typing import Any, Callable

from yoddha.errors import PipelineError, ProviderError
from yoddha.http_client import HttpResponseError, request_json, upload_chunk


API_ROOT = "https://open.tiktokapis.com/v2"
CHUNK_SIZE = 10 * 1024 * 1024
MAX_CHUNK_SIZE = 64 * 1024 * 1024
COMPLETED_STATUSES = {"PUBLISH_COMPLETE"}
PENDING_STATUSES = {"PROCESSING_UPLOAD", "PROCESSING_DOWNLOAD", "SEND_TO_USER_INBOX"}
FAILED_STATUSES = {"FAILED"}


def _check_api_error(response: dict[str, Any], action: str) -> dict[str, Any]:
    error = response.get("error")
    if isinstance(error, dict) and error.get("code") not in {None, "ok"}:
        raise ProviderError(f"TikTok {action} failed: {error.get('message', error)}")
    return response.get("data", {})


def check_status(access_token: str, publish_id: str) -> dict[str, Any]:
    response = request_json(
        "POST",
        f"{API_ROOT}/post/publish/status/fetch/",
        headers={"Authorization": f"Bearer {access_token}"},
        body={"publish_id": publish_id},
        retry_safe=True,
    )
    data = _check_api_error(response, "status check")
    status = data.get("status")
    if status in FAILED_STATUSES:
        raise PipelineError(
            f"TikTok publish {publish_id} failed: {data.get('fail_reason', 'unknown reason')}"
        )
    return {
        "publish_id": publish_id,
        "status": status,
        "publicaly_available_post_id": data.get("publicaly_available_post_id", []),
    }


def wait_for_status(
    access_token: str,
    publish_id: str,
    timeout_seconds: int = 300,
    poll_interval: int = 5,
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout_seconds
    while True:
        result = check_status(access_token, publish_id)
        status = result.get("status")
        if status in COMPLETED_STATUSES:
            return result
        if status not in PENDING_STATUSES:
            raise PipelineError(
                f"TikTok returned an unexpected publishing status for {publish_id}: {status}"
            )
        if time.monotonic() >= deadline:
            raise PipelineError(f"Timed out checking TikTok publish status {publish_id}")
        time.sleep(poll_interval)


def upload_video(
    access_token: str,
    video_path: Path,
    title: str,
    privacy_level: str = "SELF_ONLY",
    existing_publish_id: str | None = None,
    on_initialized: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    if existing_publish_id:
        return wait_for_status(access_token, existing_publish_id)
    file_size = video_path.stat().st_size
    if file_size <= 0:
        raise ValueError("Cannot upload an empty video to TikTok")
    if privacy_level not in {
        "PUBLIC_TO_EVERYONE",
        "MUTUAL_FOLLOW_FRIENDS",
        "FOLLOWER_OF_CREATOR",
        "SELF_ONLY",
    }:
        raise ValueError(f"Unsupported TikTok privacy level: {privacy_level}")
    chunk_size = min(CHUNK_SIZE, MAX_CHUNK_SIZE, file_size)
    total_chunks = math.ceil(file_size / chunk_size)
    response = request_json(
        "POST",
        f"{API_ROOT}/post/publish/video/init/",
        headers={"Authorization": f"Bearer {access_token}"},
        body={
            "post_info": {
                "title": title[:150],
                "privacy_level": privacy_level,
                "disable_duet": False,
                "disable_comment": False,
                "disable_stitch": False,
            },
            "source_info": {
                "source": "FILE_UPLOAD",
                "video_size": file_size,
                "chunk_size": chunk_size,
                "total_chunk_count": total_chunks,
            },
        },
    )
    data = _check_api_error(response, "upload initialization")
    publish_id = data.get("publish_id")
    upload_url = data.get("upload_url")
    if not isinstance(publish_id, str) or not isinstance(upload_url, str):
        raise ProviderError("TikTok upload initialization response is missing upload details")
    if on_initialized is not None:
        on_initialized(publish_id)
    try:
        with video_path.open("rb") as video:
            for index in range(total_chunks):
                start = index * chunk_size
                chunk = video.read(chunk_size)
                end = start + len(chunk) - 1
                upload_chunk(
                    upload_url,
                    chunk,
                    {
                        "Content-Type": "video/mp4",
                        "Content-Length": str(len(chunk)),
                        "Content-Range": f"bytes {start}-{end}/{file_size}",
                    },
                )
    except (OSError, HttpResponseError, ProviderError) as error:
        raise PipelineError(
            f"TikTok upload {publish_id} was initialized but its file transfer failed; "
            "check its status before retrying to avoid duplicate posts."
        ) from error
    return wait_for_status(access_token, publish_id)
