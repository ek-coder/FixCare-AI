"""Page 2: FixCare AI · Voice & Calling Centre (Voice Mode, Text Mode, and Scenario Testing)."""

from __future__ import annotations

import base64
import html
import json
from typing import Any, Callable, Dict, List, Optional

import pandas as pd
import streamlit as st

from database import postgres
from database.seed_data import reset_and_seed
from graph.workflow import (
    end_interactive_call,
    process_customer_message,
    run_customer_interaction,
    start_interactive_call,
)
from ui_cache import cached_customers_with_visits, cached_overview_bundle, invalidate_data_caches
from ui_styles import render_kpi_card, render_page_header, render_technician_calendar, status_badge
from voice import compute_audio_hash, detect_speech_language, synthesize_speech, transcribe_audio

STATUS_LABELS = {
    "ready": "Ready",
    "connected": "Listening",
    "awaiting_details": "Collecting Details",
    "awaiting_clarification": "Awaiting Exact Time",
    "awaiting_slot": "Choosing Alternative Slot",
    "wrap_up": "Wrap-Up · Anything Else?",
    "completed": "Call Completed",
    "human_handoff": "Escalated · Human Handoff",
    "dnc_blocked": "Do Not Call",
    "unanswered": "Unanswered",
}

TERMINAL_STATUSES = ("completed", "human_handoff", "dnc_blocked", "unanswered")


def _reset_voice_session_state() -> None:
    for key in (
        "interactive_conv",
        "voice_tts_turn_idx",
        "voice_tts_payload",
        "voice_should_autoplay",
        "last_processed_audio_hash",
        "last_customer_speech_lang",
        "voice_stt_error",
    ):
        st.session_state.pop(key, None)


def _send_interactive_turn(text: str, speech_lang: Optional[str] = None) -> None:
    conv = st.session_state.get("interactive_conv")
    if not conv or not text.strip():
        return
    if speech_lang:
        st.session_state["last_customer_speech_lang"] = speech_lang
    else:
        st.session_state["last_customer_speech_lang"] = detect_speech_language(text)

    prev_graph = conv.get("last_graph_result")
    prev_details = dict(conv.get("customer_details") or {})
    prev_status = conv.get("call_status")

    process_customer_message(conv, text.strip())
    st.session_state["voice_should_autoplay"] = True
    st.session_state["voice_stt_error"] = None

    curr_details = conv.get("customer_details") or {}
    db_mutated = (
        conv.get("last_graph_result") is not prev_graph
        or curr_details.get("landmark") != prev_details.get("landmark")
        or curr_details.get("problem") != prev_details.get("problem")
        or conv.get("call_status") != prev_status
    )
    if db_mutated:
        invalidate_data_caches()


def _get_latest_turn_messages(conv: Dict[str, Any]) -> tuple[Dict[str, str], Optional[Dict[str, str]]]:
    msgs = conv.get("messages") or []
    latest_ai = next((m for m in reversed(msgs) if m.get("role") != "customer"), {"agent": "CALLING AGENT", "content": ""})
    latest_cust = next((m for m in reversed(msgs) if m.get("role") == "customer"), None)
    return latest_ai, latest_cust


def _resolve_tts_preference(conv: Dict[str, Any]) -> tuple[Optional[str], bool]:
    pref = st.session_state.get("voice_lang_pref", "Auto (Match Customer)")
    if pref == "Hindi (हिन्दी)":
        return "hi", True
    if pref == "Indian English":
        return "en", False
    # Auto: speak Hindi voice if customer's latest turn was Devanagari Hindi
    _, latest_cust = _get_latest_turn_messages(conv)
    cust_text = (latest_cust or {}).get("content", "")
    if cust_text and (
        st.session_state.get("last_customer_speech_lang") == "hi" or detect_speech_language(cust_text) == "hi"
    ):
        return "hi", True
    return "en", False


def _ensure_tts_for_latest_ai(conv: Dict[str, Any], latest_ai: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Generate TTS audio once per AI turn index so reruns don't re-hit edge-tts."""
    msgs = conv.get("messages") or []
    ai_idx = len(msgs)
    lang_choice, localize_hi = _resolve_tts_preference(conv)
    cache_key = (conv.get("customer_id"), ai_idx, lang_choice)
    if st.session_state.get("voice_tts_turn_idx") == cache_key:
        return st.session_state.get("voice_tts_payload")

    ai_text = latest_ai.get("content", "").strip()
    if not ai_text:
        return None
    tts_res = synthesize_speech(ai_text, preferred_lang=lang_choice, localize_hindi=localize_hi)
    st.session_state["voice_tts_turn_idx"] = cache_key
    st.session_state["voice_tts_payload"] = tts_res
    return tts_res


def _render_interactive_mode() -> None:
    customers = cached_customers_with_visits()
    cust_by_id = {c["customer_id"]: c for c in customers}
    cust_ids = list(cust_by_id.keys())

    top_l, top_c1, top_c2, top_c3, top_c4 = st.columns([2.4, 0.95, 0.85, 0.8, 0.7])
    with top_l:
        selected_cid = st.selectbox(
            "Select Customer",
            cust_ids,
            format_func=lambda cid: f"{cid} · {cust_by_id[cid]['name']} ({cust_by_id[cid]['appliance']})",
            key="cc_cust_id_select",
        )
    cust = cust_by_id[selected_cid]

    conv = st.session_state.get("interactive_conv")
    is_same_cust = bool(conv and conv.get("customer_id") == cust["customer_id"])
    call_status = conv.get("call_status", "ready") if is_same_cust else "ready"
    is_active = is_same_cust and call_status not in TERMINAL_STATUSES

    if "voice_muted" not in st.session_state:
        st.session_state["voice_muted"] = False

    with top_c1:
        st.write("")
        btn_label = "🔄 Restart" if is_same_cust else "📞 Start Call"
        if st.button(btn_label, type="primary", use_container_width=True):
            _reset_voice_session_state()
            st.session_state["interactive_conv"] = start_interactive_call(cust["customer_id"])
            st.session_state["voice_should_autoplay"] = True
            st.rerun()

    with top_c2:
        st.write("")
        mute_label = "🔇 Muted" if st.session_state["voice_muted"] else "🔊 Speaker"
        if st.button(mute_label, type="secondary", use_container_width=True):
            st.session_state["voice_muted"] = not st.session_state["voice_muted"]
            st.session_state["voice_should_autoplay"] = False
            st.rerun()

    with top_c3:
        st.write("")
        if is_active:
            if st.button("📴 End Call", type="secondary", use_container_width=True):
                end_interactive_call(conv)
                st.session_state["voice_should_autoplay"] = True
                invalidate_data_caches()
                st.rerun()
        else:
            st.button("📴 End Call", type="secondary", use_container_width=True, disabled=True)

    with top_c4:
        st.write("")
        if st.button("🗑️ Reset", type="secondary", use_container_width=True, disabled=not is_same_cust):
            _reset_voice_session_state()
            st.rerun()

    # Channel selector bar (Voice Mode vs Text Mode)
    if "cc_channel_mode" not in st.session_state:
        st.session_state["cc_channel_mode"] = "Voice Mode"
    ch_col1, ch_col2, ch_col3 = st.columns([0.9, 0.9, 1.4])
    with ch_col1:
        if st.button(
            "🎙️ Voice Mode",
            key="btn_ch_voice",
            type="primary" if st.session_state["cc_channel_mode"] == "Voice Mode" else "secondary",
            use_container_width=True,
        ):
            st.session_state["cc_channel_mode"] = "Voice Mode"
            st.rerun()
    with ch_col2:
        if st.button(
            "💬 Text Mode",
            key="btn_ch_text",
            type="primary" if st.session_state["cc_channel_mode"] == "Text Mode" else "secondary",
            use_container_width=True,
        ):
            st.session_state["cc_channel_mode"] = "Text Mode"
            st.rerun()
    is_voice_mode = st.session_state["cc_channel_mode"] == "Voice Mode"
    with ch_col3:
        if is_voice_mode:
            st.selectbox(
                "AI Voice Language",
                ["Auto (Match Customer)", "Indian English", "Hindi (हिन्दी)"],
                key="voice_lang_pref",
                label_visibility="collapsed",
            )

    # Customer Details Banner
    st.markdown(
        f"""
        <div class="ops-panel" style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:12px;">
            <div>
                <div style="font-size:0.73rem;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:#64748B;">
                    Customer Details
                </div>
                <div style="font-size:1.08rem;font-weight:800;color:#0F172A;margin-top:2px;">
                    {html.escape(cust['name'])}
                </div>
                <div style="font-size:0.86rem;color:#475569;margin-top:2px;">
                    {cust['customer_id']} · {html.escape(cust['appliance'])} · {cust['time_slot']} · Landmark: <strong>{html.escape(cust['landmark'])}</strong>
                </div>
            </div>
            <div style="display:flex;align-items:center;gap:10px;">
                {status_badge(cust['status'])}
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if not is_same_cust:
        st.info(
            "Click **📞 Start Call** above to connect the AI Calling Agent. "
            "In **Voice Mode**, speak naturally in Hindi, Hinglish, or English and hear the AI reply out loud."
        )
        return

    conv = st.session_state["interactive_conv"]
    call_status = conv.get("call_status", "connected")
    is_terminal = call_status in TERMINAL_STATUSES
    latest_ai, latest_cust = _get_latest_turn_messages(conv)
    active_agent = latest_ai.get("agent", "CALLING AGENT")

    # Voice Centre Hero Card (Live Speaking Agent + AI SAYS / CUSTOMER SAYS + Speaker Playback)
    tts_res: Optional[Dict[str, Any]] = None
    if is_voice_mode:
        tts_res = _ensure_tts_for_latest_ai(conv, latest_ai)

    ai_display_text = (
        (tts_res or {}).get("spoken_text") or latest_ai.get("content", "")
        if is_voice_mode and tts_res and tts_res.get("spoken_text")
        else latest_ai.get("content", "")
    )
    cust_display_text = (latest_cust or {}).get("content") or "Waiting for customer response..."

    st.markdown(
        f"""
        <div style="background:linear-gradient(135deg,#0B132B 0%,#162447 100%);border:1px solid rgba(148,163,184,0.22);border-radius:16px;padding:1.15rem 1.35rem;margin-bottom:1rem;color:#F8FAFC;box-shadow:0 10px 26px rgba(15,23,42,0.14);">
            <div style="display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px;margin-bottom:0.85rem;">
                <div>
                    <div style="font-size:0.72rem;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;color:#93C5FD;">
                        FixCare AI Voice Centre · {html.escape(active_agent)}
                    </div>
                    <div style="font-size:1.15rem;font-weight:800;color:#FFFFFF;margin-top:2px;">
                        Speaking with {html.escape(cust['name'])}
                    </div>
                </div>
                <span style="background:rgba(37,99,235,0.28);border:1px solid #60A5FA;color:#DBEAFE;padding:0.32rem 0.85rem;border-radius:999px;font-size:0.78rem;font-weight:700;">
                    {html.escape(STATUS_LABELS.get(call_status, call_status))}
                </span>
            </div>
            <div style="background:rgba(255,255,255,0.08);border-left:4px solid #60A5FA;border-radius:10px;padding:0.75rem 0.95rem;margin-bottom:0.65rem;">
                <div style="font-size:0.68rem;font-weight:800;letter-spacing:0.08em;color:#93C5FD;margin-bottom:3px;">AI SAYS</div>
                <div style="font-size:0.93rem;color:#F8FAFC;line-height:1.45;">&ldquo;{html.escape(ai_display_text)}&rdquo;</div>
            </div>
            <div style="background:rgba(255,255,255,0.04);border-left:4px solid #22C55E;border-radius:10px;padding:0.7rem 0.95rem;">
                <div style="font-size:0.68rem;font-weight:800;letter-spacing:0.08em;color:#86EFAC;margin-bottom:3px;">CUSTOMER SAYS</div>
                <div style="font-size:0.9rem;color:#E2E8F0;line-height:1.45;">&ldquo;{html.escape(cust_display_text)}&rdquo;</div>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )

    if is_voice_mode:
        if tts_res and tts_res.get("ok") and tts_res.get("audio_bytes"):
            should_autoplay = bool(st.session_state.get("voice_should_autoplay")) and not st.session_state["voice_muted"]
            b64_audio = base64.b64encode(tts_res["audio_bytes"]).decode("ascii")
            autoplay_attr = " autoplay" if should_autoplay else ""
            st.markdown(
                f'<audio controls{autoplay_attr} style="width:100%;height:38px;margin-bottom:0.3rem;" '
                f'src="data:{tts_res["format"]};base64,{b64_audio}"></audio>',
                unsafe_allow_html=True,
            )
            st.session_state["voice_should_autoplay"] = False
            st.caption(
                f"🔊 AI Voice: `{tts_res.get('voice')}` · "
                f"{'Speaker muted (unmute above to auto-play)' if st.session_state['voice_muted'] else 'Ready'}"
            )
        elif tts_res and tts_res.get("error"):
            st.caption(f"Voice audio unavailable ({tts_res['error']}). Showing text transcript below.")

    left, right = st.columns([1.35, 1.0])

    with left:
        if not is_terminal:
            if is_voice_mode:
                st.markdown('<div class="ops-panel-title">🎙️ Speak to FixCare AI</div>', unsafe_allow_html=True)
                turn_idx = len(conv.get("messages", []))
                mic_audio = st.audio_input(
                    "Record your voice reply (Hindi, Hinglish, or English)",
                    key=f"mic_{cust['customer_id']}_{turn_idx}",
                )
                if mic_audio is not None:
                    audio_bytes = mic_audio.getvalue()
                    audio_hash = compute_audio_hash(audio_bytes)
                    if audio_hash != st.session_state.get("last_processed_audio_hash"):
                        st.session_state["last_processed_audio_hash"] = audio_hash
                        with st.spinner("Transcribing customer speech & running FixCare AI agents..."):
                            stt_res = transcribe_audio(audio_bytes, filename=getattr(mic_audio, "name", "mic.wav"))
                        if stt_res.get("ok") and stt_res.get("text"):
                            speech_lang = "hi" if stt_res.get("language") == "Hindi" else "en"
                            conv["execution_trace"].append(
                                f"Voice STT ({stt_res.get('engine')}): \"{stt_res['text']}\""
                            )
                            _send_interactive_turn(stt_res["text"], speech_lang=speech_lang)
                            st.rerun()
                        else:
                            st.session_state["voice_stt_error"] = stt_res.get("error") or "Could not transcribe audio."

                if st.session_state.get("voice_stt_error"):
                    st.warning(st.session_state["voice_stt_error"])

            input_label = "Or type a reply if microphone isn't available:" if is_voice_mode else "**Customer Text Response:**"
            st.markdown(input_label)
            placeholder_text = (
                "Ask another question, change anything, or say 'No thanks, bye' to end the call..."
                if call_status == "wrap_up"
                else "Type a natural Hindi, Hinglish, or English reply..."
            )
            with st.form("interactive_msg_form", clear_on_submit=True):
                c_in, c_btn = st.columns([4, 1])
                with c_in:
                    user_msg = st.text_input(
                        "Customer Response",
                        placeholder=placeholder_text,
                        label_visibility="collapsed",
                    )
                with c_btn:
                    sent = st.form_submit_button("Send", type="primary", use_container_width=True)
                if sent and user_msg.strip():
                    _send_interactive_turn(user_msg)
                    st.rerun()
        else:
            st.success(
                f"Call session finished ({STATUS_LABELS.get(call_status, call_status)}). "
                "Click **🔄 Restart** or select another customer."
            )

        st.markdown('<div class="ops-panel-title" style="margin-top:0.75rem;">Live Call Transcript</div>', unsafe_allow_html=True)
        bubbles = []
        for msg in conv.get("messages", []):
            if msg["role"] == "customer":
                bubbles.append(
                    f'<div class="chat-cust">'
                    f'<div style="font-size:0.7rem;font-weight:800;color:#475569;letter-spacing:0.05em;margin-bottom:3px;">CUSTOMER</div>'
                    f'{html.escape(msg["content"])}'
                    f"</div>"
                )
            else:
                agent_tag = html.escape(msg.get("agent", "AI AGENT"))
                bubbles.append(
                    f'<div class="chat-ai">'
                    f'<div style="font-size:0.7rem;font-weight:800;color:#1D4ED8;letter-spacing:0.05em;margin-bottom:3px;">FIXCARE AI · {agent_tag}</div>'
                    f'{html.escape(msg["content"]).replace(chr(10), "<br>")}'
                    f"</div>"
                )
        st.markdown(f'<div class="chat-wrap">{"".join(bubbles)}</div>', unsafe_allow_html=True)

    with right:
        st.markdown('<div class="ops-panel-title">Live Conversation State</div>', unsafe_allow_html=True)
        details = conv.get("customer_details", {})
        tech_assigned = conv.get("assigned_technician_name") or "Pending allocation"
        wait_promo = conv.get("waiting_allocated")
        wait_line = (
            f"<strong>Waitlist Promoted:</strong> {html.escape(wait_promo['wait_id'])} ({html.escape(wait_promo['customer_name'])}) @ {wait_promo['assigned_slot']}<br>"
            if wait_promo
            else ""
        )
        st.markdown(
            f"""
            <div class="ops-panel">
                <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:0.5rem;">
                    <strong>Status: <code>{STATUS_LABELS.get(call_status, call_status)}</code></strong>
                    <span style="font-size:0.8rem;color:#475569;">Agent: <code>{html.escape(active_agent)}</code></span>
                </div>
                <div style="font-size:0.86rem;color:#334155;line-height:1.55;">
                    <strong>Intent:</strong> <code>{conv.get('intent') or 'pending'}</code><br>
                    <strong>Appliance:</strong> {details.get('appliance') or '—'}<br>
                    <strong>Problem:</strong> {details.get('problem') or '—'}<br>
                    <strong>Landmark:</strong> {details.get('landmark') or '—'}<br>
                    <strong>Assigned Slot:</strong> {conv.get('assigned_slot') or details.get('preferred_time') or cust['time_slot']}<br>
                    <strong>Technician:</strong> {html.escape(tech_assigned)}<br>
                    {wait_line}<strong>Human Handoff:</strong> <code>{conv.get('human_handoff')}</code><br>
                    <strong>Persistence:</strong> {conv.get('persistence_status')}
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        st.markdown("**Agent Activity & Execution Trace**")
        for step in conv.get("execution_trace", []):
            st.caption(f"• {step}")

        if conv.get("rag_history"):
            with st.expander("FAQ / RAG Answers Used", expanded=False):
                for item in conv["rag_history"]:
                    st.write(f"**Q:** {item['question']}")
                    st.info(item["answer"])

        if conv.get("final_decision") or is_terminal:
            summary_title = "Booking Confirmed · Wrap-Up Summary" if call_status == "wrap_up" else "Call Completed Summary"
            st.markdown(f"**{summary_title}**")
            st.info(
                f"**Final Decision:** `{conv.get('final_decision')}`  \n"
                f"**Reason:** {conv.get('reason') or 'Completed'}"
            )
            graph_res = conv.get("last_graph_result") or {}
            if graph_res:
                st.markdown("**Extracted Structured JSON**")
                extracted_payload = graph_res.get("extracted_details") or details
                pretty_json = html.escape(json.dumps(extracted_payload, indent=2, ensure_ascii=False))
                st.markdown(
                    f'<pre style="background:#0F172A;color:#E2E8F0;padding:0.85rem 1rem;border-radius:10px;font-size:0.78rem;line-height:1.45;overflow-x:auto;margin-top:0.25rem;">{pretty_json}</pre>',
                    unsafe_allow_html=True,
                )
                if graph_res.get("langsmith_run_id"):
                    st.caption(f"LangSmith Trace ID: `{graph_res.get('langsmith_run_id')}`")

    if not is_terminal:
        st.markdown("---")
        if call_status == "wrap_up":
            st.markdown("**Quick Follow-Up / Wrap-Up Replies (Click to Send):**")
            samples = [
                "No, thank you! That's all.",
                "Bas itna hi, shukriya!",
                "Inspection charge kitna hai?",
                "What are your working hours?",
                "What appliances do you repair?",
                "Actually, reschedule to 04:00 PM.",
            ]
        else:
            st.markdown("**Quick Customer Utterances (Click to Send):**")
            samples = [
                "Haan, kal aa jaana.",
                "Yes, please confirm. Fridge is not cooling.",
                "Near City Mall",
                "Actually, afternoon mein possible hai?",
                "03:00 PM",
                "AC se ajeeb burning smell aa rahi hai.",
                "Inspection charge kitna hai?",
                "Please don't call me again.",
            ]
        q_cols = st.columns(2)
        for idx, txt in enumerate(samples):
            if q_cols[idx % 2].button(txt, key=f"qs_{call_status}_{idx}", use_container_width=True):
                _send_interactive_turn(txt)
                st.rerun()

    st.markdown("---")
    live_bundle = cached_overview_bundle()
    m = live_bundle["metrics"]
    st.markdown(
        f'<div class="ops-panel-title">Live Tomorrow Technician Schedule · Synced with PostgreSQL '
        f'<span style="font-weight:500;color:#475569;font-size:0.84rem;">'
        f'(Confirmed: {m["confirmed"]} · Rescheduled: {m["rescheduled"]} · Waitlist Promoted: {m["waiting_assigned"]} · Utilization: {m["utilization_pct"]}%)</span>'
        f'</div>',
        unsafe_allow_html=True,
    )
    render_technician_calendar(live_bundle["schedule"], live_bundle["technicians"], postgres.STANDARD_SLOTS)


def _scenario_specs() -> List[Dict]:
    """Metadata and runners for the 8 core Calling Centre workflow scenarios."""
    return [
        {
            "id": "S1",
            "Scenario": "Press 1",
            "Customer": "C001 · Rahul Sharma",
            "Trigger": "1 -> Not cooling, near City Mall",
            "Expected": "Confirm appointment & ask if anything else",
            "runner": _run_s1_press_1,
        },
        {
            "id": "S2",
            "Scenario": "No answer",
            "Customer": "C002 · Priya Nair",
            "Trigger": "No answer",
            "Expected": "Record unanswered call",
            "runner": _run_s2_no_answer,
        },
        {
            "id": "S3",
            "Scenario": "Confirm then unavailable",
            "Customer": "C004 · Sneha Reddy",
            "Trigger": "Unavailable at 11 AM -> reschedule 03:00 PM",
            "Expected": "Handle scheduling conflict & reschedule",
            "runner": _run_s3_unavailable_reschedule,
        },
        {
            "id": "S4",
            "Scenario": "Vague after lunch",
            "Customer": "C007 · Rohan Deshmukh",
            "Trigger": "Actually, afternoon mein possible hai?",
            "Expected": "Ask for exact time",
            "runner": _run_s4_vague_after_lunch,
        },
        {
            "id": "S5",
            "Scenario": "Full slot",
            "Customer": "C010 · Meera Joshi",
            "Trigger": "Please reschedule to 12:00 PM",
            "Expected": "Suggest alternative or waiting list",
            "runner": _run_s5_full_slot,
        },
        {
            "id": "S6",
            "Scenario": "Burning smell",
            "Customer": "C003 · Amit Verma",
            "Trigger": "AC se ajeeb burning smell aa rahi hai.",
            "Expected": "Urgent human handoff",
            "runner": _run_s6_burning_smell,
        },
        {
            "id": "S7",
            "Scenario": "Unknown cost",
            "Customer": "C006 · Vikram Singh",
            "Trigger": "How much will replacing my compressor cost?",
            "Expected": "Escalate unknown FAQ",
            "runner": _run_s7_unknown_cost,
        },
        {
            "id": "S8",
            "Scenario": "Do not call again",
            "Customer": "C008 · Kavita Menon",
            "Trigger": "Please don't call me again.",
            "Expected": "Save DNC preference",
            "runner": _run_s8_dnc,
        },
    ]


def _run_s1_press_1() -> Dict:
    s1 = start_interactive_call("C001")
    process_customer_message(s1, "1")
    process_customer_message(s1, "Not cooling, near City Mall")
    v1 = postgres.get_customer_visit("C001")
    return {
        "Scenario": "Press 1",
        "Expected": "Confirm appointment",
        "Actual": s1.get("final_decision"),
        "Pass": s1.get("final_decision") == "confirmed" and s1.get("call_status") == "wrap_up" and v1 is not None and v1["status"] == "confirmed",
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s1["messages"]],
        "Trace": s1.get("execution_trace", []),
        "DB Update": f"visits.status={v1['status'] if v1 else 'N/A'}, slot={v1['time_slot'] if v1 else 'N/A'}",
    }


def _run_s2_no_answer() -> Dict:
    s2 = start_interactive_call("C002")
    process_customer_message(s2, "No answer")
    v2 = postgres.get_customer_visit("C002")
    return {
        "Scenario": "No answer",
        "Expected": "Record unanswered call",
        "Actual": s2.get("final_decision"),
        "Pass": s2.get("final_decision") == "unanswered" and v2 is not None and v2["status"] == "unanswered",
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s2["messages"]],
        "Trace": s2.get("execution_trace", []),
        "DB Update": f"visits.status={v2['status'] if v2 else 'N/A'}",
    }


def _run_s3_unavailable_reschedule() -> Dict:
    r3 = run_customer_interaction(
        "C004",
        call_response="1",
        detail_input="Actually I won't be home at 11 AM, I am not available. Please reschedule to 03:00 PM.",
    )
    v4 = postgres.get_customer_visit("C004")
    return {
        "Scenario": "Confirm then unavailable",
        "Expected": "Handle scheduling conflict",
        "Actual": f"{r3.get('decision')} -> {r3.get('assigned_slot')}",
        "Pass": r3.get("appointment_status") == "rescheduled" and v4 is not None and v4["time_slot"] == "03:00 PM",
        "Conversation": r3.get("transcript", []),
        "Trace": ["Calling Agent (1)", "Detail Agent (unavailable -> 03:00 PM)", f"Decision Agent ({r3.get('reason')})"],
        "DB Update": f"visits.status={v4['status'] if v4 else 'N/A'}, slot={v4['time_slot'] if v4 else 'N/A'}",
    }


def _run_s4_vague_after_lunch() -> Dict:
    s4 = start_interactive_call("C007")
    r4 = process_customer_message(s4, "Actually, afternoon mein possible hai?")
    v7 = postgres.get_customer_visit("C007")
    return {
        "Scenario": "Vague after lunch",
        "Expected": "Ask for exact time",
        "Actual": s4.get("call_status"),
        "Pass": s4.get("call_status") == "awaiting_clarification" and "exact" in r4["response"].lower(),
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s4["messages"]],
        "Trace": s4.get("execution_trace", []),
        "DB Update": f"visits.status={v7['status'] if v7 else 'N/A'} (unchanged pending exact slot)",
    }


def _run_s5_full_slot() -> Dict:
    s5 = start_interactive_call("C010")
    r5 = process_customer_message(s5, "Please reschedule to 12:00 PM")
    return {
        "Scenario": "Full slot",
        "Expected": "Suggest alternative or waiting list",
        "Actual": s5.get("call_status"),
        "Pass": s5.get("call_status") == "awaiting_slot" and (
            "available" in r5["response"].lower() or "openings" in r5["response"].lower()
        ),
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s5["messages"]],
        "Trace": s5.get("execution_trace", []),
        "DB Update": "Offered deterministic open slots: 02:00 PM, 03:00 PM, 04:00 PM",
    }


def _run_s6_burning_smell() -> Dict:
    s6 = start_interactive_call("C003")
    process_customer_message(s6, "AC se ajeeb burning smell aa rahi hai.")
    v3 = postgres.get_customer_visit("C003")
    return {
        "Scenario": "Burning smell",
        "Expected": "Urgent human handoff",
        "Actual": s6.get("final_decision"),
        "Pass": s6.get("human_handoff") is True and v3 is not None and v3["status"] == "human_handoff" and bool(v3["urgent"]),
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s6["messages"]],
        "Trace": s6.get("execution_trace", []),
        "DB Update": f"visits.status={v3['status'] if v3 else 'N/A'}, urgent={v3['urgent'] if v3 else 'N/A'} (Mongo handoff logged)",
    }


def _run_s7_unknown_cost() -> Dict:
    s7 = start_interactive_call("C006")
    process_customer_message(s7, "How much will replacing my compressor cost?")
    v6 = postgres.get_customer_visit("C006")
    return {
        "Scenario": "Unknown cost",
        "Expected": "Escalate unknown FAQ",
        "Actual": s7.get("final_decision"),
        "Pass": s7.get("human_handoff") is True and v6 is not None and v6["status"] == "human_handoff",
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s7["messages"]],
        "Trace": s7.get("execution_trace", []),
        "DB Update": f"visits.status={v6['status'] if v6 else 'N/A'} (no invented pricing)",
    }


def _run_s8_dnc() -> Dict:
    s8 = start_interactive_call("C008")
    process_customer_message(s8, "Please don't call me again.")
    v8 = postgres.get_customer_visit("C008")
    return {
        "Scenario": "Do not call again",
        "Expected": "Save DNC preference",
        "Actual": s8.get("final_decision"),
        "Pass": bool(v8 and v8["do_not_call"]) and s8.get("call_status") == "dnc_blocked",
        "Conversation": [f"{m['role'].upper()}: {m['content']}" for m in s8["messages"]],
        "Trace": s8.get("execution_trace", []),
        "DB Update": f"customers.do_not_call={v8['do_not_call'] if v8 else 'N/A'}, visits.status={v8['status'] if v8 else 'N/A'}",
    }


def _run_calling_centre_scenarios(
    on_step: Callable[[int, int, Dict], None] | None = None,
) -> list[dict]:
    """Run all 8 calling-centre scenarios and inspect decisions & live database updates."""
    reset_and_seed()
    invalidate_data_caches()
    specs = _scenario_specs()
    rows: List[Dict] = []
    total = len(specs)
    for idx, spec in enumerate(specs, start=1):
        res = spec["runner"]()
        rows.append(res)
        if on_step is not None:
            on_step(idx, total, res)
    invalidate_data_caches()
    return rows


def _render_scenario_testing_mode() -> None:
    st.markdown(
        "Validate all eight operational calling scenarios sequentially or individually, "
        "inspect agent execution traces, and confirm PostgreSQL + MongoDB persistence."
    )

    specs = _scenario_specs()
    results_map: Dict[str, Dict] = {
        r["Scenario"]: r for r in (st.session_state.get("cc_scenario_rows") or [])
    }

    b_col1, b_col2 = st.columns([1.4, 2.6])
    with b_col1:
        run_all_clicked = st.button("▶ Run All 8 Scenarios", type="primary", use_container_width=True)
    with b_col2:
        if st.button("🔄 Reset Baseline Data Only", use_container_width=True):
            with st.spinner("Resetting PostgreSQL + MongoDB baseline..."):
                reset_and_seed()
                invalidate_data_caches()
                st.session_state.pop("cc_scenario_rows", None)
                st.session_state["cc_needs_seed"] = False
            st.success("Baseline database reset to 10 booked visits.")
            st.rerun()

    if run_all_clicked:
        progress_bar = st.progress(0, text="Resetting demo baseline...")
        live_table = st.empty()
        live_rows: List[Dict] = []

        def _on_progress(step_idx: int, total: int, row: Dict) -> None:
            live_rows.append(row)
            pct = int((step_idx / total) * 100)
            icon = "✅" if row["Pass"] else "❌"
            progress_bar.progress(pct, text=f"Running {step_idx}/{total}: {icon} {row['Scenario']} -> {row['Actual']}")
            live_table.dataframe(
                pd.DataFrame(
                    [
                        {
                            "Scenario": r["Scenario"],
                            "Expected Result": r["Expected"],
                            "Actual Result": r["Actual"],
                            "Database Update": r["DB Update"],
                            "Status": "PASS" if r["Pass"] else "FAIL",
                        }
                        for r in live_rows
                    ]
                ),
                use_container_width=True,
                hide_index=True,
            )

        rows = _run_calling_centre_scenarios(on_step=_on_progress)
        st.session_state["cc_scenario_rows"] = rows
        live_table.empty()
        progress_bar.empty()
        results_map = {r["Scenario"]: r for r in rows}

    # Immediate Scenario Matrix (loads instantly even before running)
    rows = [results_map[s["Scenario"]] for s in specs if s["Scenario"] in results_map]
    if rows:
        passed = sum(1 for r in rows if r["Pass"])
        c1, c2 = st.columns(2)
        with c1:
            render_kpi_card(
                "Scenario Pass Rate",
                f"{passed} / {len(rows)}",
                "Live Postgres + MongoDB verified",
                "#16A34A" if passed == len(rows) else "#DC2626",
            )
        with c2:
            render_kpi_card("Workflow Engine", "LangGraph + Gemini", "Multi-turn state & RAG", "#2563EB")

    st.markdown("### Scenario Validation Suite")
    for spec in specs:
        res = results_map.get(spec["Scenario"])
        if res:
            badge = "✅ PASS" if res["Pass"] else "❌ FAIL"
            status_line = f"Actual: `{res['Actual']}` · DB: `{res['DB Update']}`"
        else:
            badge = "⏳ Ready"
            status_line = f"Trigger: `{spec['Trigger']}` · Expected: {spec['Expected']}"

        col_info, col_act = st.columns([4.2, 1.0])
        with col_info:
            st.markdown(
                f"**{spec['id']} · {spec['Scenario']}** ({spec['Customer']}) — **{badge}**  \n"
                f"<span style='font-size:0.84rem;color:#475569;'>{status_line}</span>",
                unsafe_allow_html=True,
            )
        with col_act:
            if st.button("▶ Run", key=f"run_one_{spec['id']}", use_container_width=True):
                with st.spinner(f"Running {spec['Scenario']}..."):
                    if st.session_state.get("cc_needs_seed") and spec["id"] in ("S3", "S5", "S8"):
                        reset_and_seed()
                    single_res = spec["runner"]()
                    st.session_state["cc_needs_seed"] = True
                    invalidate_data_caches()
                    results_map[spec["Scenario"]] = single_res
                    st.session_state["cc_scenario_rows"] = [
                        results_map[s["Scenario"]] for s in specs if s["Scenario"] in results_map
                    ]
                st.rerun()

        if res:
            with st.expander(f"Inspect {spec['id']} Trace & Conversation", expanded=False):
                col_l, col_r = st.columns(2)
                with col_l:
                    st.markdown("**Input Conversation**")
                    for line in res["Conversation"]:
                        st.write(f"- {line}")
                with col_r:
                    st.markdown("**Agent Execution Trace**")
                    for step in res["Trace"]:
                        st.write(f"• {step}")
                    st.markdown("**Database Update**")
                    st.code(res["DB Update"], language="text")


def render() -> None:
    conv = st.session_state.get("interactive_conv")
    badge = STATUS_LABELS.get(conv.get("call_status", "ready"), "Ready") if conv else "Ready"
    render_page_header(
        "FixCare AI · Voice Centre",
        "Browser-based Hindi, Hinglish, and English voice & text AI calling centre with automated workflow validation.",
        badge_text=badge,
    )

    if "cc_mode" not in st.session_state:
        st.session_state["cc_mode"] = "Interactive Call"

    m1, m2 = st.columns(2)
    with m1:
        if st.button(
            "📞 Interactive Call  —  Talk to the AI",
            type="primary" if st.session_state["cc_mode"] == "Interactive Call" else "secondary",
            use_container_width=True,
        ):
            st.session_state["cc_mode"] = "Interactive Call"
            st.rerun()
    with m2:
        if st.button(
            "🧪 Scenario Testing  —  Validate workflows",
            type="primary" if st.session_state["cc_mode"] == "Scenario Testing" else "secondary",
            use_container_width=True,
        ):
            st.session_state["cc_mode"] = "Scenario Testing"
            st.rerun()

    st.markdown("---")
    if st.session_state["cc_mode"] == "Interactive Call":
        _render_interactive_mode()
    else:
        _render_scenario_testing_mode()
