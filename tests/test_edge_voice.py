import sys
import types

from yoddha import edge_voice


def test_free_nepali_voice_uses_duration_headroom_rate(monkeypatch, tmp_path):
    observed = {}

    class Communicate:
        def __init__(self, text, voice, rate):
            observed.update(text=text, voice=voice, rate=rate)

        async def save(self, destination):
            with open(destination, "wb") as output:
                output.write(b"audio")

    monkeypatch.setitem(sys.modules, "edge_tts", types.SimpleNamespace(Communicate=Communicate))
    destination = tmp_path / "narration.mp3"

    edge_voice.synthesize_voice("नेपाली कथा", destination)

    assert observed == {
        "text": "नेपाली कथा",
        "voice": edge_voice.VOICE,
        "rate": "+8%",
    }
    assert destination.read_bytes() == b"audio"
