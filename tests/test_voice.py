"""Automated tests for FixCare AI Voice Centre (audio utils, edge-tts, Gemini STT, and Hindi voice routing)."""

from __future__ import annotations

import os
from unittest.mock import patch

import pytest

from database import postgres
from database.seed_data import reset_and_seed
from graph.workflow import process_customer_message, start_interactive_call
from voice import (
    compute_audio_hash,
    detect_mime_type,
    detect_speech_language,
    format_for_speech,
    synthesize_speech,
    transcribe_audio,
)


def test_audio_utils_hashing_mime_and_speech_formatting():
    wav_header = b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 64
    mp3_header = b"ID3\x03\x00" + b"\x00" * 64
    assert detect_mime_type(wav_header) == "audio/wav"
    assert detect_mime_type(mp3_header) == "audio/mp3"
    assert compute_audio_hash(wav_header) == compute_audio_hash(wav_header)
    assert compute_audio_hash(wav_header) != compute_audio_hash(mp3_header)

    assert detect_speech_language("नमस्ते राहुल जी") == "hi"
    assert detect_speech_language("Hello Rahul ji, confirmed for 10 AM") == "en"
    assert format_for_speech("**Confirmed** ₹299 for 10:00 AM\nThank you") == "Confirmed 299 rupees for 10 AM. Thank you"


def test_edge_tts_synthesizes_english_and_hindi_audio():
    res_en = synthesize_speech("Hello Rahul ji! Your refrigerator repair is confirmed for tomorrow at 10:00 AM.", preferred_lang="en")
    assert res_en["ok"] is True
    assert res_en["voice"] == "en-IN-NeerjaNeural"
    assert res_en["audio_bytes"] is not None and len(res_en["audio_bytes"]) > 1000

    res_hi = synthesize_speech("नमस्ते राहुल जी, आपका फ्रिज रिपेयर कल 10:00 AM पर कन्फर्म हो गया है।", preferred_lang="hi")
    assert res_hi["ok"] is True
    assert res_hi["voice"] == "hi-IN-SwaraNeural"
    assert res_hi["audio_bytes"] is not None and len(res_hi["audio_bytes"]) > 1000


def test_stt_graceful_fallback_when_unconfigured_and_round_trip():
    with patch.dict(os.environ, {"GOOGLE_API_KEY": ""}, clear=False):
        res_empty = transcribe_audio(b"")
        assert res_empty["ok"] is False

        res_no_key = transcribe_audio(b"RIFF\x24\x00\x00\x00WAVEfmt " + b"\x00" * 128)
        assert res_no_key["ok"] is False
        assert "Text Mode" in (res_no_key["error"] or "")


def test_devanagari_voice_transcript_routes_through_langgraph():
    reset_and_seed()
    state = start_interactive_call("C001")

    t1 = process_customer_message(state, "हाजी कन्फर्म कर दो। फ्रिज अभी भी ठंडा नहीं कर रहा।")
    assert state["intent"] == "confirm"
    assert state["customer_details"]["problem"] == "Not cooling"
    assert state["call_status"] == "awaiting_details"
    assert "landmark" in t1["response"].lower()

    t2 = process_customer_message(state, "Near City Mall")
    assert state["call_status"] == "wrap_up"
    assert state["final_decision"] == "confirmed"

    t3 = process_customer_message(state, "बस इतना ही, धन्यवाद!")
    assert state["call_status"] == "completed"
    visit = postgres.get_customer_visit("C001")
    assert visit is not None and visit["status"] == "confirmed"
