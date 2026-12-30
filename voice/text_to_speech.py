"""Neural Text-to-Speech synthesis using edge-tts for Indian English and Hindi voices."""

from __future__ import annotations

import asyncio
import functools
import os
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Optional

from voice.audio_utils import detect_speech_language, format_for_speech

VOICE_EN_IN = "en-IN-NeerjaNeural"
VOICE_HI_IN = "hi-IN-SwaraNeural"

_TTS_CACHE: Dict[tuple[str, str], bytes] = {}
_MAX_CACHE_ITEMS = 64


@functools.lru_cache(maxsize=64)
def translate_to_hindi_speech(text: str) -> str:
    """Convert AI response text into warm conversational Hindi for Hindi voice playback."""
    if not text or detect_speech_language(text) == "hi":
        return text
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    if not api_key or os.getenv("DISABLE_GEMINI_NLU", "").lower() == "true":
        return text
    model_name = os.getenv("GEMINI_MODEL", "gemini-3.1-flash-lite").strip() or "gemini-3.1-flash-lite"
    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=15000))
        prompt = (
            "Translate this FixCare customer service agent reply into warm, polite, natural conversational Hindi "
            "(Devanagari script). Keep customer names, time slots (like 10:00 AM), and rupee prices exact. "
            "Return ONLY the translated Hindi sentence(s).\n\n"
            f"{text}"
        )
        candidates = []
        for c in ("gemini-3.5-flash-lite", model_name, "gemini-3.1-flash-lite"):
            if c and c not in candidates and c not in ("gemini-2.0-flash", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-1.5-flash"):
                candidates.append(c)
        for candidate in candidates:
            try:
                res = client.models.generate_content(model=candidate, contents=prompt)
                out = (getattr(res, "text", None) or "").strip()
                if out:
                    return out
            except Exception:
                continue
    except Exception:
        pass
    return text


async def _edge_tts_bytes(speech_text: str, voice: str, rate: str = "+4%") -> bytes:
    import edge_tts

    communicate = edge_tts.Communicate(text=speech_text, voice=voice, rate=rate)
    chunks = []
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio":
            chunks.append(chunk["data"])
    return b"".join(chunks)


def _run_coro_sync(coro) -> bytes:
    try:
        asyncio.get_running_loop()
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result(timeout=20)
    except RuntimeError:
        return asyncio.run(coro)


def pick_voice(text: str, preferred_lang: Optional[str] = None) -> str:
    """Select natural Indian neural voice matching Hindi or Indian English/Hinglish."""
    if preferred_lang == "hi":
        return VOICE_HI_IN
    if preferred_lang == "en":
        return VOICE_EN_IN
    return VOICE_HI_IN if detect_speech_language(text) == "hi" else VOICE_EN_IN


def synthesize_speech(
    text: str,
    preferred_lang: Optional[str] = None,
    rate: str = "+4%",
    localize_hindi: bool = False,
) -> Dict[str, Any]:
    """Convert AI response text into MP3 bytes using edge-tts neural voices."""
    spoken_source = translate_to_hindi_speech(text) if (localize_hindi or preferred_lang == "hi") else text
    speech_text = format_for_speech(spoken_source)
    if not speech_text:
        return {"ok": False, "audio_bytes": None, "format": "audio/mp3", "voice": None, "spoken_text": "", "error": "Empty text"}

    voice = pick_voice(spoken_source, preferred_lang=preferred_lang)
    cache_key = (speech_text, voice)
    if cache_key in _TTS_CACHE:
        return {
            "ok": True,
            "audio_bytes": _TTS_CACHE[cache_key],
            "format": "audio/mp3",
            "voice": voice,
            "spoken_text": spoken_source,
            "error": None,
        }

    try:
        audio_bytes = _run_coro_sync(_edge_tts_bytes(speech_text, voice=voice, rate=rate))
        if not audio_bytes:
            return {
                "ok": False,
                "audio_bytes": None,
                "format": "audio/mp3",
                "voice": voice,
                "spoken_text": spoken_source,
                "error": "No audio returned by TTS service",
            }
        if len(_TTS_CACHE) >= _MAX_CACHE_ITEMS:
            _TTS_CACHE.clear()
        _TTS_CACHE[cache_key] = audio_bytes
        return {
            "ok": True,
            "audio_bytes": audio_bytes,
            "format": "audio/mp3",
            "voice": voice,
            "spoken_text": spoken_source,
            "error": None,
        }
    except Exception as exc:
        return {
            "ok": False,
            "audio_bytes": None,
            "format": "audio/mp3",
            "voice": voice,
            "spoken_text": spoken_source,
            "error": str(exc),
        }
