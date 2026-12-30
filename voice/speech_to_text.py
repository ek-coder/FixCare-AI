"""Speech-to-Text transcription supporting Hindi, Hinglish, and English via Gemini multimodal audio (with SpeechRecognition/Whisper fallback)."""

from __future__ import annotations

import io
import os
from typing import Any, Dict, Optional

from voice.audio_utils import cleanup_temp_audio, detect_mime_type, detect_speech_language, prepare_audio_temp_file

_GENAI_CLIENT_CACHE: Dict[str, Any] = {}
_LAST_WORKING_STT_MODEL: Optional[str] = None


def _get_genai_client(api_key: str):
    if api_key not in _GENAI_CLIENT_CACHE:
        from google import genai
        from google.genai import types

        _GENAI_CLIENT_CACHE[api_key] = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(timeout=15000),
        )
    return _GENAI_CLIENT_CACHE[api_key]


def _transcribe_with_gemini(audio_bytes: bytes, mime_type: str) -> Dict[str, Any]:
    global _LAST_WORKING_STT_MODEL
    api_key = os.getenv("GOOGLE_API_KEY", "").strip()
    primary_model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip() or "gemini-3.5-flash-lite"
    if primary_model in ("gemini-2.0-flash", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-1.5-flash"):
        primary_model = "gemini-3.5-flash-lite"
    if not api_key:
        return {"ok": False, "text": "", "language": "English", "engine": "none", "error": "GOOGLE_API_KEY not configured"}

    candidate_models = []
    # Put gemini-3.5-flash-lite first (fastest ~0.9s multimodal audio STT), then 3.1-flash-lite / 3.8-flash
    for m in (_LAST_WORKING_STT_MODEL, "gemini-3.5-flash-lite", primary_model, "gemini-3.1-flash-lite", "gemini-3.8-flash"):
        if m and m not in candidate_models:
            candidate_models.append(m)

    from google.genai import types

    client = _get_genai_client(api_key)
    prompt = (
        "Transcribe this customer phone call audio verbatim in Hindi, Hinglish, or English. "
        "Preserve numbers, digits (1, 2, 3, 7), appliance names, landmarks, and time slots accurately. "
        "Return ONLY the spoken transcript text with no labels, quotes, or commentary."
    )
    last_err = ""
    for model_name in candidate_models:
        try:
            response = client.models.generate_content(
                model=model_name,
                contents=[
                    types.Part.from_bytes(data=audio_bytes, mime_type=mime_type),
                    prompt,
                ],
                config=types.GenerateContentConfig(temperature=0),
            )
            transcript_text = (getattr(response, "text", None) or "").strip().strip('"').strip("'")
            if not transcript_text:
                return {
                    "ok": False,
                    "text": "",
                    "language": "English",
                    "engine": f"{model_name}-stt",
                    "error": "Could not hear clear speech in the recording. Please try speaking again or use Text Mode.",
                }
            _LAST_WORKING_STT_MODEL = model_name
            lang_code = detect_speech_language(transcript_text)
            lang_label = "Hindi" if lang_code == "hi" else "English"
            return {
                "ok": True,
                "text": transcript_text,
                "language": lang_label,
                "engine": f"{model_name}-stt",
                "error": None,
            }
        except Exception as exc:
            last_err = str(exc)
            lower_err = last_err.lower()
            if any(k in lower_err for k in ("503", "504", "unavailable", "deadline", "timeout", "429", "resource_exhausted", "404", "not found", "400", "invalid_argument")):
                continue
            break

    return {
        "ok": False,
        "text": "",
        "language": "English",
        "engine": f"{primary_model}-stt",
        "error": last_err or "Speech transcription failed",
    }


def _transcribe_with_speech_recognition(audio_bytes: bytes, mime_type: str) -> Optional[Dict[str, Any]]:
    if mime_type != "audio/wav":
        return None
    try:
        import speech_recognition as sr  # type: ignore

        recognizer = sr.Recognizer()
        with sr.AudioFile(io.BytesIO(audio_bytes)) as source:
            audio_data = recognizer.record(source)
        text = recognizer.recognize_google(audio_data, language="en-IN").strip()
        if text:
            return {
                "ok": True,
                "text": text,
                "language": "Hindi" if detect_speech_language(text) == "hi" else "English",
                "engine": "google-web-speech",
                "error": None,
            }
    except Exception:
        pass
    return None


def _transcribe_with_whisper(audio_bytes: bytes, mime_type: str) -> Optional[Dict[str, Any]]:
    suffix = ".mp3" if "mp3" in mime_type else ".wav"
    temp_path = None
    try:
        import whisper  # type: ignore

        temp_path = prepare_audio_temp_file(audio_bytes, suffix=suffix)
        model = whisper.load_model("base")
        res = model.transcribe(temp_path)
        text = (res.get("text") or "").strip()
        if text:
            return {
                "ok": True,
                "text": text,
                "language": "Hindi" if detect_speech_language(text) == "hi" else "English",
                "engine": "whisper-local",
                "error": None,
            }
    except Exception:
        pass
    finally:
        cleanup_temp_audio(temp_path)
    return None


def transcribe_audio(audio_bytes: bytes, filename: Optional[str] = None) -> Dict[str, Any]:
    """Transcribe browser-captured customer speech using Gemini multimodal audio, or SpeechRecognition/Whisper fallback."""
    if not audio_bytes or len(audio_bytes) < 64:
        return {
            "ok": False,
            "text": "",
            "language": "English",
            "engine": "none",
            "error": "Recording is empty or too short.",
        }

    mime_type = detect_mime_type(audio_bytes, filename=filename)
    if os.getenv("GOOGLE_API_KEY", "").strip() and os.getenv("DISABLE_GEMINI_NLU", "").lower() != "true":
        gem_res = _transcribe_with_gemini(audio_bytes, mime_type=mime_type)
        if gem_res["ok"]:
            return gem_res
        sr_res = _transcribe_with_speech_recognition(audio_bytes, mime_type=mime_type)
        if sr_res and sr_res["ok"]:
            return sr_res
        whisper_res = _transcribe_with_whisper(audio_bytes, mime_type=mime_type)
        if whisper_res and whisper_res["ok"]:
            return whisper_res
        return gem_res

    sr_res = _transcribe_with_speech_recognition(audio_bytes, mime_type=mime_type)
    if sr_res and sr_res["ok"]:
        return sr_res

    whisper_res = _transcribe_with_whisper(audio_bytes, mime_type=mime_type)
    if whisper_res and whisper_res["ok"]:
        return whisper_res

    return {
        "ok": False,
        "text": "",
        "language": "English",
        "engine": "unavailable",
        "error": "Voice transcription requires GOOGLE_API_KEY or SpeechRecognition/Whisper. Text Mode continues to work.",
    }
