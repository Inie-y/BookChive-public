"""Read-aloud clips made by Gemini for the PC app, kept on disk so a passage is generated once.

Keep the model, voice and limits in step with server/cloudflare/src/tts.js (the phone's site). The key comes from
GEMINI_API_KEY (.env) and goes in a request header, never in a URL or a log line.
"""
from __future__ import annotations

import base64
import hashlib
import io
import wave

from core.gemini_translate import api_key
from core.settings import DATA_DIR

TTS_MODEL = "gemini-3.8-flash-lite-tts"
TTS_VOICE = "Kore"
TTS_MAX_CHARS = 1500
CACHE_DIR = DATA_DIR / "cache" / "tts"
_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


class SpeechError(RuntimeError):
    """A failure to report to the caller; the message never contains the key."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def _wav(pcm: bytes) -> bytes:
    out = io.BytesIO()
    with wave.open(out, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(24000)
        file.writeframes(pcm)
    return out.getvalue()


def speech(text: str) -> bytes:
    """`text` as a WAV file."""
    import requests

    text = text.strip()
    if not text:
        raise SpeechError(400, "no text")
    if len(text) > TTS_MAX_CHARS:
        raise SpeechError(413, "text too long")
    path = CACHE_DIR / (hashlib.sha256(f"{TTS_MODEL}\n{TTS_VOICE}\n{text}".encode()).hexdigest() + ".wav")
    if path.exists():
        return path.read_bytes()
    if not api_key():
        raise SpeechError(503, "GEMINI_API_KEY is missing: add it to .env and restart the server")
    config = {"responseModalities": ["AUDIO"],
              "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": TTS_VOICE}}}}
    try:
        answer = requests.post(_URL.format(model=TTS_MODEL), headers={"x-goog-api-key": api_key()}, timeout=90,
                               json={"contents": [{"parts": [{"text": text}]}], "generationConfig": config})
    except requests.RequestException as exc:
        raise SpeechError(502, f"Gemini network error ({type(exc).__name__})") from exc
    if answer.status_code != 200:
        raise SpeechError(429 if answer.status_code == 429 else 502, f"Gemini answered {answer.status_code}")
    try:
        part = answer.json()["candidates"][0]["content"]["parts"][0]["inlineData"]
        raw = base64.b64decode(part["data"])
    except (KeyError, IndexError, ValueError) as exc:
        raise SpeechError(502, "Gemini sent no audio") from exc
    audio = raw if "wav" in str(part.get("mimeType")) else _wav(raw)
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_bytes(audio)
    temporary.replace(path)
    return audio
