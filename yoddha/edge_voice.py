import asyncio
from pathlib import Path

from yoddha.errors import ProviderError

VOICE = "ne-NP-SagarNeural"
RATE = "+3%"

async def _save_audio(text: str, destination: Path, voice: str) -> None:
    import edge_tts
    communicate = edge_tts.Communicate(text, voice=voice, rate=RATE)
    await communicate.save(str(destination))

def synthesize_voice(text: str, destination: Path, voice: str = VOICE) -> None:
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        asyncio.run(_save_audio(text, destination, voice))
        if not destination.is_file() or destination.stat().st_size == 0:
            raise ProviderError("Edge TTS returned an empty audio file")
    except ProviderError:
        raise
    except Exception as error:
        raise ProviderError(f"Free Nepali Edge TTS failed: {error}") from error
