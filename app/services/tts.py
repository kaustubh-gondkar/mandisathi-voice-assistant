"""In-memory MP3 synthesis through an injectable edge-tts communicator."""

import io
from collections.abc import Callable
from typing import Any, Literal

import edge_tts


VoiceLanguage = Literal["hi", "mr", "en"]
VOICES: dict[VoiceLanguage, str] = {
    "hi": "hi-IN-SwaraNeural",
    "mr": "mr-IN-AarohiNeural",
    "en": "en-IN-NeerjaNeural",
}


class TTSGenerationError(Exception):
    """Speech could not be synthesized; callers may still return the text."""


class LocalizedTTSError(TTSGenerationError):
    """Replay failure with the selected audio language."""

    def __init__(self, language: VoiceLanguage) -> None:
        super().__init__("Speech synthesis failed")
        self.language = language


class TTSService:
    def __init__(self, communicate_factory: Callable[..., Any] | None = None) -> None:
        self.communicate_factory = communicate_factory or edge_tts.Communicate

    async def synthesize(self, text: str, language: VoiceLanguage) -> bytes:
        """Collect audio chunks into memory without creating temporary files."""
        audio = io.BytesIO()
        try:
            communicator = self.communicate_factory(text=text, voice=VOICES[language])
            async for chunk in communicator.stream():
                if chunk["type"] == "audio":
                    audio.write(chunk["data"])
            if not audio.tell():
                raise TTSGenerationError("Speech synthesis returned no audio")
            return audio.getvalue()
        except TTSGenerationError:
            raise
        except Exception as exc:
            raise TTSGenerationError("Speech synthesis failed") from exc
