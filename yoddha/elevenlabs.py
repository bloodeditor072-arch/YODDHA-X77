import json
from pathlib import Path
from urllib.parse import quote

from yoddha.errors import ProviderError
from yoddha.http_client import HttpResponseError
from yoddha.http_client import request_bytes


def synthesize_voice(api_key: str, voice_id: str, text: str, destination: Path) -> None:
    url = (
        f"https://api.elevenlabs.io/v1/text-to-speech/{quote(voice_id, safe='')}"
        "?output_format=mp3_44100_128"
    )
    body = json.dumps(
        {"text": text, "model_id": "eleven_multilingual_v2"}
    ).encode("utf-8")
    try:
        audio, headers = request_bytes(
            "POST",
            url,
            {
                "xi-api-key": api_key,
                "Accept": "audio/mpeg",
                "Content-Type": "application/json",
            },
            body,
            timeout=180,
        )
    except HttpResponseError as error:
        raise ProviderError(f"ElevenLabs synthesis failed: {error}") from error
    if not audio or not headers.get("Content-Type", "").startswith("audio/"):
        raise ProviderError("ElevenLabs returned an empty or non-audio response")
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(audio)
