import json
import sys
import types
import io
import stat
import urllib.error
from email.message import Message
from pathlib import Path
from urllib.request import Request

import pytest

from yoddha.errors import PipelineError, ProviderError
from yoddha import elevenlabs, http_client, pexels, tiktok, youtube


def test_openai_compatible_http_requests_use_project_user_agent(monkeypatch):
    observed = {}

    class Response:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"choices": []}'

    def fake_urlopen(request, timeout):
        observed["user_agent"] = request.get_header("User-agent")
        return Response()

    monkeypatch.setattr(http_client.urllib.request, "urlopen", fake_urlopen)
    http_client.request_json(
        "POST", "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": "Bearer test"}, body={"model": "test"},
    )
    assert observed["user_agent"] == "YODDHA-X77/1.0"


def test_explicit_provider_user_agent_is_preserved(monkeypatch):
    observed = {}

    class Response:
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b'{"ok": true}'

    def fake_urlopen(request, timeout):
        observed["user_agent"] = request.get_header("User-agent")
        return Response()

    monkeypatch.setattr(http_client.urllib.request, "urlopen", fake_urlopen)
    http_client.request_json(
        "GET", "https://example.test/health",
        headers={"User-Agent": "Custom-App/2.0"},
    )
    assert observed["user_agent"] == "Custom-App/2.0"


def test_elevenlabs_uses_multilingual_model_and_writes_audio(monkeypatch, tmp_path):
    calls = {}

    def request(method, url, headers, body, timeout):
        calls.update(method=method, url=url, headers=headers, body=json.loads(body))
        return b"mp3", {"Content-Type": "audio/mpeg"}

    monkeypatch.setattr(elevenlabs, "request_bytes", request)
    destination = tmp_path / "voice.mp3"
    elevenlabs.synthesize_voice("secret", "nepali voice", "नमस्ते", destination)
    assert destination.read_bytes() == b"mp3"
    assert calls["method"] == "POST"
    assert calls["url"].endswith("/nepali%20voice?output_format=mp3_44100_128")
    assert calls["headers"]["xi-api-key"] == "secret"
    assert calls["body"]["model_id"] == "eleven_multilingual_v2"


def test_elevenlabs_sends_nepali_text_and_accepts_audio_over_http(monkeypatch, tmp_path):
    observed = {}

    class Response:
        headers = {"Content-Type": "audio/mpeg"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"fake-mp3-audio"

    def fake_urlopen(request, timeout):
        assert isinstance(request, Request)
        observed["method"] = request.get_method()
        observed["url"] = request.full_url
        observed["headers"] = {
            key.lower(): value for key, value in request.header_items()
        }
        observed["body"] = json.loads(request.data)
        return Response()

    monkeypatch.setattr(http_client.urllib.request, "urlopen", fake_urlopen)
    target = tmp_path / "voice.mp3"
    elevenlabs.synthesize_voice("test-token", "voice-id", "नेपाली कथा।", target)
    assert observed["method"] == "POST"
    assert observed["url"] == (
        "https://api.elevenlabs.io/v1/text-to-speech/voice-id"
        "?output_format=mp3_44100_128"
    )
    assert observed["headers"]["xi-api-key"] == "test-token"
    assert observed["headers"]["accept"] == "audio/mpeg"
    assert observed["body"] == {
        "text": "नेपाली कथा।",
        "model_id": "eleven_multilingual_v2",
    }
    assert target.read_bytes() == b"fake-mp3-audio"


def test_elevenlabs_surfaces_provider_errors(monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise elevenlabs.HttpResponseError(401, "invalid API key")

    monkeypatch.setattr(elevenlabs, "request_bytes", fail)
    with pytest.raises(ProviderError, match="ElevenLabs synthesis failed"):
        elevenlabs.synthesize_voice("secret", "voice", "कथा", tmp_path / "voice.mp3")


def test_pexels_rejects_non_image_download(monkeypatch, tmp_path):
    monkeypatch.setattr(
        pexels,
        "request_json",
        lambda *args, **kwargs: {"photos": [{"src": {"portrait": "https://example.test/image"}}]},
    )

    def download(url, path, **kwargs):
        path.write_bytes(b"html")
        return {"content-type": "text/html"}

    monkeypatch.setattr(pexels, "download_to_file", download)
    with pytest.raises(ProviderError, match="non-image"):
        pexels.fetch_scene_image("secret", "a forest", tmp_path / "scene.jpg")
    assert not (tmp_path / "scene.jpg").exists()


def test_pexels_fetches_portrait_image_for_a_render_scene(monkeypatch, tmp_path):
    observed = {}

    def search(method, url, headers):
        observed["method"] = method
        observed["url"] = url
        observed["headers"] = headers
        return {"photos": [{"src": {"portrait": "https://images.pexels.com/scene.jpg"}}]}

    def download(url, destination, **kwargs):
        observed["image_url"] = url
        observed["allowed_hosts"] = kwargs["allowed_hosts"]
        destination.write_bytes(b"fake-jpeg")
        return {"content-type": "image/jpeg"}

    monkeypatch.setattr(pexels, "request_json", search)
    monkeypatch.setattr(pexels, "download_to_file", download)
    destination = tmp_path / "scene.jpg"
    pexels.fetch_scene_image("test-token", "sunrise over hills", destination)
    assert observed["method"] == "GET"
    assert "orientation=portrait" in observed["url"]
    assert "per_page=1" in observed["url"]
    assert observed["headers"] == {"Authorization": "test-token"}
    assert observed["image_url"] == "https://images.pexels.com/scene.jpg"
    assert observed["allowed_hosts"] == {"images.pexels.com"}
    assert destination.read_bytes() == b"fake-jpeg"


def test_image_download_rejects_non_allowlisted_urls(tmp_path):
    with pytest.raises(ProviderError, match="HTTPS host allowlist"):
        http_client.download_to_file(
            "http://127.0.0.1/private", tmp_path / "image.jpg", allowed_hosts={"images.pexels.com"}
        )


def test_tiktok_uploads_chunks_and_persists_publish_id(monkeypatch, tmp_path):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"0123456789")
    monkeypatch.setattr(tiktok, "CHUNK_SIZE", 4)
    monkeypatch.setattr(tiktok, "MAX_CHUNK_SIZE", 8)
    monkeypatch.setattr(
        tiktok,
        "request_json",
        lambda *args, **kwargs: {
            "data": {"publish_id": "publish-1", "upload_url": "https://upload.test/file"}
        },
    )
    chunks = []
    monkeypatch.setattr(
        tiktok,
        "upload_chunk",
        lambda url, data, headers: chunks.append((data, headers)) or (b"", {}),
    )
    monkeypatch.setattr(
        tiktok,
        "wait_for_status",
        lambda token, publish_id: {"publish_id": publish_id, "status": "PUBLISH_COMPLETE"},
    )
    initialized = []
    result = tiktok.upload_video(
        "secret",
        video,
        "कथा",
        privacy_level="SELF_ONLY",
        on_initialized=initialized.append,
    )
    assert initialized == ["publish-1"]
    assert result["status"] == "PUBLISH_COMPLETE"
    assert [chunk for chunk, _ in chunks] == [b"0123", b"4567", b"89"]
    assert [headers["Content-Range"] for _, headers in chunks] == [
        "bytes 0-3/10",
        "bytes 4-7/10",
        "bytes 8-9/10",
    ]


def test_tiktok_retry_checks_existing_publish_instead_of_initializing(monkeypatch, tmp_path):
    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    monkeypatch.setattr(tiktok, "request_json", lambda *args, **kwargs: pytest.fail("duplicate init"))
    monkeypatch.setattr(
        tiktok,
        "wait_for_status",
        lambda token, publish_id: {"publish_id": publish_id, "status": "PUBLISH_COMPLETE"},
    )
    assert tiktok.upload_video("secret", video, "title", existing_publish_id="existing") == {
        "publish_id": "existing",
        "status": "PUBLISH_COMPLETE",
    }


def test_tiktok_status_failure_is_explicit(monkeypatch):
    monkeypatch.setattr(
        tiktok,
        "request_json",
        lambda *args, **kwargs: {
            "data": {"status": "FAILED", "fail_reason": "video rejected"}
        },
    )
    with pytest.raises(PipelineError, match="video rejected"):
        tiktok.check_status("secret", "publish-1")


def test_tiktok_status_check_uses_publish_status_endpoint(monkeypatch):
    observed = {}

    def request(method, url, headers, body, **kwargs):
        observed.update(method=method, url=url, headers=headers, body=body, **kwargs)
        return {
            "data": {
                "status": "PUBLISH_COMPLETE",
                "publicaly_available_post_id": ["post-1"],
            }
        }

    monkeypatch.setattr(tiktok, "request_json", request)
    result = tiktok.check_status("test-token", "publish-1")
    assert observed == {
        "method": "POST",
        "url": "https://open.tiktokapis.com/v2/post/publish/status/fetch/",
        "headers": {"Authorization": "Bearer test-token"},
        "body": {"publish_id": "publish-1"},
        "retry_safe": True,
    }
    assert result == {
        "publish_id": "publish-1",
        "status": "PUBLISH_COMPLETE",
        "publicaly_available_post_id": ["post-1"],
    }


def test_tiktok_waits_for_terminal_status(monkeypatch):
    states = iter(
        [
            {"publish_id": "p1", "status": "PROCESSING_UPLOAD"},
            {"publish_id": "p1", "status": "PUBLISH_COMPLETE"},
        ]
    )
    monkeypatch.setattr(tiktok, "check_status", lambda *args: next(states))
    monkeypatch.setattr(tiktok.time, "sleep", lambda delay: None)
    assert tiktok.wait_for_status("secret", "p1", timeout_seconds=1)["status"] == "PUBLISH_COMPLETE"


def test_http_client_retries_transient_provider_responses(monkeypatch):
    response_headers = Message()
    retry = urllib.error.HTTPError(
        "https://example.test", 503, "temporarily unavailable", response_headers, io.BytesIO(b"retry")
    )

    class Response:
        headers = {"Content-Type": "application/json"}

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return b"ok"

    calls = iter([retry, Response()])

    def fake_urlopen(*args, **kwargs):
        response = next(calls)
        if isinstance(response, BaseException):
            raise response
        return response

    monkeypatch.setattr(http_client.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(http_client.time, "sleep", lambda delay: None)
    body, headers = http_client.request_bytes("GET", "https://example.test")
    assert body == b"ok"
    assert headers["Content-Type"] == "application/json"


def test_http_client_does_not_retry_non_idempotent_post(monkeypatch):
    transient = urllib.error.HTTPError(
        "https://example.test",
        503,
        "temporary failure",
        Message(),
        io.BytesIO(b"retry"),
    )
    attempts = 0

    def fake_urlopen(*args, **kwargs):
        nonlocal attempts
        attempts += 1
        raise transient

    monkeypatch.setattr(http_client.urllib.request, "urlopen", fake_urlopen)
    with pytest.raises(http_client.HttpResponseError, match="HTTP 503"):
        http_client.request_bytes("POST", "https://example.test", body=b"publish")
    assert attempts == 1


def test_http_errors_redact_authorization_values(monkeypatch):
    error = urllib.error.HTTPError(
        "https://example.test",
        401,
        "unauthorized",
        Message(),
        io.BytesIO(b"bad token test-secret"),
    )
    monkeypatch.setattr(http_client.urllib.request, "urlopen", lambda *args, **kwargs: (_ for _ in ()).throw(error))
    with pytest.raises(http_client.HttpResponseError) as raised:
        http_client.request_bytes(
            "GET",
            "https://example.test",
            headers={"Authorization": "Bearer test-secret"},
        )
    assert "test-secret" not in str(raised.value)


def test_youtube_streaming_upload_and_privacy_readback(monkeypatch, tmp_path):
    import googleapiclient.errors

    class MediaFileUpload:
        def __init__(self, path, **kwargs):
            self.path = path
            self.options = kwargs

    package = types.ModuleType("googleapiclient")
    package.__path__ = []
    media_module = types.ModuleType("googleapiclient.http")
    media_module.MediaFileUpload = MediaFileUpload
    monkeypatch.setitem(sys.modules, "googleapiclient", package)
    monkeypatch.setitem(sys.modules, "googleapiclient.http", media_module)
    monkeypatch.setitem(sys.modules, "googleapiclient.errors", googleapiclient.errors)

    class UploadRequest:
        def next_chunk(self):
            return None, {"id": "youtube-1"}

    class ReadRequest:
        def execute(self):
            return {
                "items": [
                    {
                        "status": {
                            "privacyStatus": "private",
                            "uploadStatus": "processed",
                        },
                        "processingDetails": {"processingStatus": "succeeded"},
                    }
                ]
            }

    class Videos:
        def insert(self, **kwargs):
            self.insert_options = kwargs
            self.upload_request = UploadRequest()
            return self.upload_request

        def list(self, **kwargs):
            return ReadRequest()

    class Service:
        def __init__(self):
            self.api = Videos()

        def videos(self):
            return self.api

    video = tmp_path / "video.mp4"
    video.write_bytes(b"video")
    service = Service()
    result = youtube.upload_video(service, video, "कथा", "description", privacy_status="private")
    media = service.api.insert_options["media_body"]
    assert media.options == {"mimetype": "video/mp4", "chunksize": 8 * 1024 * 1024, "resumable": True}
    assert result == {
        "video_id": "youtube-1",
        "status": "uploaded",
        "privacy_status": "private",
        "upload_status": "processed",
        "processing_status": "succeeded",
    }


def test_youtube_api_readback_retries_transient_errors(monkeypatch):
    import httplib2
    from googleapiclient.errors import HttpError

    class Request:
        def __init__(self):
            self.attempts = 0

        def execute(self):
            self.attempts += 1
            if self.attempts == 1:
                raise HttpError(httplib2.Response({"status": "503"}), b"temporary failure")
            return {"items": []}

    monkeypatch.setattr(youtube.time, "sleep", lambda delay: None)
    request = Request()
    assert youtube._request_with_retries(request) == {"items": []}
    assert request.attempts == 2


def test_youtube_rejects_unverified_privacy(monkeypatch, tmp_path):
    class ReadRequest:
        def execute(self):
            return {
                "items": [
                    {
                        "status": {
                            "privacyStatus": "public",
                            "uploadStatus": "processed",
                        },
                        "processingDetails": {"processingStatus": "succeeded"},
                    }
                ]
            }

    class Videos:
        def list(self, **kwargs):
            return ReadRequest()

    class Service:
        def videos(self):
            return Videos()

    with pytest.raises(PipelineError, match="privacy verification failed"):
        youtube.upload_video(
            Service(), tmp_path / "unused.mp4", "title", "", existing_video_id="id"
        )


def test_youtube_refresh_token_is_written_with_private_permissions(tmp_path):
    token_file = tmp_path / "credentials" / "token.json"
    youtube._write_private_token(token_file, '{"refresh_token":"test-token"}')
    assert stat.S_IMODE(token_file.stat().st_mode) == 0o600
    assert json.loads(token_file.read_text(encoding="utf-8")) == {
        "refresh_token": "test-token"
    }


def test_youtube_waits_for_processing_and_reports_failure(monkeypatch, tmp_path):
    states = iter(
        [
            {
                "items": [
                    {
                        "status": {"privacyStatus": "private", "uploadStatus": "processed"},
                        "processingDetails": {"processingStatus": "processing"},
                    }
                ]
            },
            {
                "items": [
                    {
                        "status": {"privacyStatus": "private", "uploadStatus": "processed"},
                        "processingDetails": {"processingStatus": "succeeded"},
                    }
                ]
            },
        ]
    )

    class ReadRequest:
        def execute(self):
            return next(states)

    class Videos:
        def list(self, **kwargs):
            assert kwargs["part"] == "status,processingDetails"
            return ReadRequest()

    class Service:
        def videos(self):
            return Videos()

    monkeypatch.setattr(youtube.time, "sleep", lambda delay: None)
    result = youtube.upload_video(
        Service(),
        tmp_path / "unused.mp4",
        "title",
        "",
        existing_video_id="id",
        status_timeout=1,
        poll_interval=0,
    )
    assert result["processing_status"] == "succeeded"

    class FailedRequest:
        def execute(self):
            return {
                "items": [
                    {
                        "status": {"privacyStatus": "private", "uploadStatus": "failed"},
                        "processingDetails": {"processingStatus": "failed"},
                    }
                ]
            }

    class FailedVideos:
        def list(self, **kwargs):
            return FailedRequest()

    class FailedService:
        def videos(self):
            return FailedVideos()

    with pytest.raises(PipelineError, match="ended with status failed"):
        youtube.upload_video(
            FailedService(), tmp_path / "unused.mp4", "title", "", existing_video_id="id"
        )
