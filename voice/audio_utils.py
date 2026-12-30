"""Audio format detection, hashing, cleanup, and speech normalization utilities."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from typing import Optional


def compute_audio_hash(audio_bytes: bytes) -> str:
    """Return a stable SHA-256 digest to deduplicate Streamlit audio_input reruns."""
    return hashlib.sha256(audio_bytes).hexdigest()


def detect_mime_type(audio_bytes: bytes, filename: Optional[str] = None) -> str:
    """Detect audio MIME type from header magic bytes with filename fallback."""
    if len(audio_bytes) >= 12:
        if audio_bytes[:4] == b"RIFF" and audio_bytes[8:12] == b"WAVE":
            return "audio/wav"
        if audio_bytes[:3] == b"ID3" or audio_bytes[:2] in (b"\xff\xfb", b"\xff\xf3", b"\xff\xf2"):
            return "audio/mp3"
        if audio_bytes[:4] == b"OggS":
            return "audio/ogg"
        if audio_bytes[:4] == b"fLaC":
            return "audio/flac"
        if audio_bytes[:4] == b"\x1a\x45\xdf\xa3":
            return "audio/webm"

    if filename:
        lower = filename.lower()
        if lower.endswith(".mp3"):
            return "audio/mp3"
        if lower.endswith(".ogg"):
            return "audio/ogg"
        if lower.endswith(".webm"):
            return "audio/webm"
        if lower.endswith(".m4a") or lower.endswith(".mp4"):
            return "audio/mp4"
    return "audio/wav"


def prepare_audio_temp_file(audio_bytes: bytes, suffix: str = ".mp3") -> str:
    """Write audio bytes to a named temporary file and return its path."""
    fd, path = tempfile.mkstemp(prefix="fixcare_voice_", suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(audio_bytes)
    except Exception:
        cleanup_temp_audio(path)
        raise
    return path


def cleanup_temp_audio(path: Optional[str]) -> None:
    """Safely remove a temporary audio file if it exists."""
    if not path:
        return
    try:
        if os.path.exists(path):
            os.remove(path)
    except OSError:
        pass


def detect_speech_language(text: str) -> str:
    """Detect 'hi' (Devanagari/Hindi), 'hinglish', or 'en' for neural TTS voice selection."""
    if not text:
        return "en"
    if any("\u0900" <= ch <= "\u097f" for ch in text):
        return "hi"
    lower = text.lower()
    hindi_tokens = ("bahut", "badhiya", "shukriya", "dhanyavaad", "aapka", "shubh", "kripya", "kal", "baje")
    if sum(1 for tok in hindi_tokens if re.search(rf"\b{tok}\b", lower)) >= 2:
        return "hi"
    return "en"


def format_for_speech(text: str) -> str:
    """Normalize display markdown, currency symbols, and punctuation for natural TTS playback."""
    cleaned = text.strip()
    cleaned = cleaned.replace("**", "").replace("`", "")
    cleaned = cleaned.replace("—", ", ").replace("·", ", ")
    cleaned = re.sub(r"₹\s*(\d+)", r"\1 rupees", cleaned)
    cleaned = re.sub(r":00\s*(AM|PM)\b", r" \1", cleaned)
    cleaned = re.sub(r"\s*\n+\s*", ". ", cleaned)
    cleaned = re.sub(r"\s{2,}", " ", cleaned)
    return cleaned.strip()
