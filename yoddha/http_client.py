import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from yoddha.errors import ProviderError


class HttpResponseError(ProviderError):
    def __init__(self, status: int, body: str):
        self.status = status
        self.body = body
        super().__init__(f"HTTP {status}: {body[:1000]}")


def request_bytes(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: int = 60,
    retries: int = 2,
) -> tuple[bytes, dict[str, str]]:
    for attempt in range(retries + 1):
        request = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read(), dict(response.headers.items())
        except urllib.error.HTTPError as error:
            response_body = error.read().decode("utf-8", errors="replace")
            if error.code not in {408, 429, 500, 502, 503, 504} or attempt == retries:
                raise HttpResponseError(error.code, response_body) from error
            delay = min(2**attempt, 8)
            retry_after = error.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = min(int(retry_after), 30)
            time.sleep(delay)
        except urllib.error.URLError as error:
            if attempt == retries:
                raise ProviderError(f"Network request failed for {url}: {error.reason}") from error
            time.sleep(min(2**attempt, 8))
    raise ProviderError(f"Request failed after retries: {method} {url}")


def request_json(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: dict[str, Any] | None = None,
    timeout: int = 60,
    retries: int = 2,
) -> dict[str, Any]:
    request_headers = {"Accept": "application/json", **(headers or {})}
    encoded_body = None
    if body is not None:
        request_headers.setdefault("Content-Type", "application/json")
        encoded_body = json.dumps(body).encode("utf-8")
    response, _ = request_bytes(method, url, request_headers, encoded_body, timeout, retries)
    try:
        value = json.loads(response)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ProviderError(f"Provider returned invalid JSON for {url}") from error
    if not isinstance(value, dict):
        raise ProviderError(f"Provider returned an unexpected JSON shape for {url}")
    return value


def download_to_file(
    url: str, path: Path, headers: dict[str, str] | None = None, timeout: int = 120
) -> dict[str, str]:
    request = urllib.request.Request(url, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            content_type = response.headers.get("Content-Type", "")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as target:
                while chunk := response.read(1024 * 1024):
                    target.write(chunk)
            return {"content-type": content_type}
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise HttpResponseError(error.code, detail) from error
    except urllib.error.URLError as error:
        raise ProviderError(f"Download failed for {url}: {error.reason}") from error


def upload_chunk(url: str, data: bytes, headers: dict[str, str]) -> tuple[bytes, dict[str, str]]:
    return request_bytes("PUT", url, headers, data, timeout=180, retries=3)
