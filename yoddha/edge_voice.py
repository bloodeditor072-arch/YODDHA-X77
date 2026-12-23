import asyncio
from pathlib import Path

from yoddha.errors import ProviderError

VOICE = "ne-NP-SagarNeural"
# The last measured production narration exceeded the 600s ceiling at +3%.
# A modestly faster rate creates headroom while keeping the same free Nepali voice.
RATE = "+8%"


async def _save_audio(text: str, destination: Path, voice: str, rate: str) -> None:
    import edge_tts
    communicate = edge_tts.Communicate(text, voice=voice, rate=rate)
    await communicate.save(str(destination))


def synthesize_voice(
    text: str, destination: Path, voice: str = VOICE, rate: str = RATE
) -> None:
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        asyncio.run(_save_audio(text, destination, voice, rate))
        if not destination.is_file() or destination.stat().st_size == 0:
            raise ProviderError("Edge TTS returned an empty audio file")
    except ProviderError:
        raise
    except Exception as error:
        raise ProviderError(f"Free Nepali Edge TTS failed: {error}") from error
