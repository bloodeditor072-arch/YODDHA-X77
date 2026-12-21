import json
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from yoddha.errors import ProviderError


class HttpResponseError(ProviderError):
    def __init__(self, status: int, body: str):
        self.status = status
        self.body = body
        super().__init__(f"HTTP {status}: {body[:1000]}")


def _redact_response_body(body: str, headers: dict[str, str] | None) -> str:
    for name, value in (headers or {}).items():
        if not value:
            continue
        header_name = name.lower()
        if header_name in {"authorization", "xi-api-key", "x-api-key", "api-key"}:
            body = body.replace(value, "[REDACTED]")
            if header_name == "authorization" and " " in value:
                body = body.replace(value.split(" ", 1)[1], "[REDACTED]")
    return body


class _AllowedHostRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_hosts: set[str]):
        super().__init__()
        self.allowed_hosts = allowed_hosts

    def redirect_request(self, request, file, code, message, headers, new_url):
        destination = urlsplit(new_url)
        if destination.scheme != "https" or destination.hostname not in self.allowed_hosts:
            raise ProviderError("Refusing image redirect outside the HTTPS host allowlist")
        return super().redirect_request(request, file, code, message, headers, new_url)


def request_bytes(
    method: str,
    url: str,
    headers: dict[str, str] | None = None,
    body: bytes | None = None,
    timeout: int = 60,
    retries: int = 2,
    retry_safe: bool | None = None,
) -> tuple[bytes, dict[str, str]]:
    can_retry = (
        retry_safe
        if retry_safe is not None
        else method.upper() in {"GET", "HEAD", "OPTIONS", "PUT", "DELETE"}
    )
    for attempt in range(retries + 1):
        request = urllib.request.Request(url, data=body, headers=headers or {}, method=method)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read(), dict(response.headers.items())
        except urllib.error.HTTPError as error:
            response_body = error.read().decode("utf-8", errors="replace")
            if (
                not can_retry
                or error.code not in {408, 429, 500, 502, 503, 504}
                or attempt == retries
            ):
                raise HttpResponseError(
                    error.code, _redact_response_body(response_body, headers)
                ) from error
            delay = min(2**attempt, 8)
            retry_after = error.headers.get("Retry-After")
            if retry_after and retry_after.isdigit():
                delay = min(int(retry_after), 30)
            time.sleep(delay)
        except urllib.error.URLError as error:
            if not can_retry or attempt == retries:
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
    retry_safe: bool | None = None,
) -> dict[str, Any]:
    request_headers = {
        "Accept": "application/json",
        "User-Agent": "YODDHA-X77/1.0",
        **(headers or {}),
    }
    encoded_body = None
    if body is not None:
        request_headers.setdefault("Content-Type", "application/json")
        encoded_body = json.dumps(body).encode("utf-8")
    response, _ = request_bytes(
        method,
        url,
        request_headers,
        encoded_body,
        timeout,
        retries,
        retry_safe,
    )
    try:
        value = json.loads(response)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ProviderError(f"Provider returned invalid JSON for {url}") from error
    if not isinstance(value, dict):
        raise ProviderError(f"Provider returned an unexpected JSON shape for {url}")
    return value


def download_to_file(
    url: str,
    path: Path,
    headers: dict[str, str] | None = None,
    timeout: int = 120,
    allowed_hosts: set[str] | None = None,
) -> dict[str, str]:
    open_url = urllib.request.urlopen
    if allowed_hosts is not None:
        source = urlsplit(url)
        if source.scheme != "https" or source.hostname not in allowed_hosts:
            raise ProviderError("Refusing image URL outside the HTTPS host allowlist")
        opener = urllib.request.build_opener(_AllowedHostRedirectHandler(allowed_hosts))
        open_url = opener.open
    request_headers = {"User-Agent": "YODDHA-X77/1.0", **(headers or {})}
    request = urllib.request.Request(url, headers=request_headers)
    try:
        with open_url(request, timeout=timeout) as response:
            if allowed_hosts is not None:
                final_url = urlsplit(response.geturl())
                if final_url.scheme != "https" or final_url.hostname not in allowed_hosts:
                    raise ProviderError("Refusing image response outside the HTTPS host allowlist")
            content_type = response.headers.get("Content-Type", "")
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as target:
                while chunk := response.read(1024 * 1024):
                    target.write(chunk)
            return {"content-type": content_type}
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise HttpResponseError(error.code, _redact_response_body(detail, headers)) from error
    except urllib.error.URLError as error:
        raise ProviderError(f"Download failed for {url}: {error.reason}") from error


def upload_chunk(url: str, data: bytes, headers: dict[str, str]) -> tuple[bytes, dict[str, str]]:
    return request_bytes("PUT", url, headers, data, timeout=180, retries=3)
