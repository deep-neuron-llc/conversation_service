import streamlit as st
import requests
import os
import tempfile
import re
import json
from elevenlabs.client import ElevenLabs
from elevenlabs import VoiceSettings

# Page config
st.set_page_config(page_title="ভয়েস এআই সহায়ক — শুধুই বাংলা", page_icon="🎙️", layout="centered")

# === Bangla-only constants ===
BANGLA_SYSTEM_MSG = (
    """
আপনি একজন সহায়ক এআই সহায়ক। আপনি অবশ্যই শুধুমাত্র **বাংলা** ভাষায় উত্তর দেবেন।
হিন্দি, ইংরেজি, বা অন্য কোনো ভাষা ব্যবহার করবেন না। খাঁটি বাংলা শব্দ, বাংলা ব্যাকরণ
ও বাংলা লিপি ব্যবহার করুন।
উত্তর সংক্ষিপ্ত, পরিষ্কার ও বন্ধুসুলভ হবে।

শেষে ঠিক এই ফরম্যাটে একটি কন্ট্রোল ব্লক দিন যা কণ্ঠের অনুভূতি নির্ধারণ করবে:
<tts>{"emotion":"neutral|empathetic|excited|serious|angry","pace":"slow|normal|fast"}</tts>
এই ব্লকের বাইরে কোনো ইংরেজি লিখবেন না।
    """
).strip()

LANGUAGE_REMINDER = "\n[শুধুমাত্র বাংলা ভাষায় উত্তর দিন।]"

# Script detection patterns
DEVANAGARI_PATTERN = re.compile(r'[\u0900-\u097F]')  # Hindi script
BENGALI_PATTERN = re.compile(r'[\u0980-\u09FF]')    # Bengali script

# Emotion → ElevenLabs voice settings presets
EMOTION_PRESETS = {
    "neutral":    {"stability": 0.55, "similarity_boost": 0.75, "style": 0.05},
    "empathetic": {"stability": 0.65, "similarity_boost": 0.80, "style": 0.30},
    "excited":    {"stability": 0.40, "similarity_boost": 0.70, "style": 0.85},
    "serious":    {"stability": 0.72, "similarity_boost": 0.65, "style": 0.10},
    "angry":      {"stability": 0.35, "similarity_boost": 0.65, "style": 0.90},
}

# Simple text pacing helper (optional, conservative)
def apply_pacing(text: str, pace: str) -> str:
    if pace == "slow":
        # add slight pauses after commas/clauses without changing content
        text = re.sub(r",\s*", ", … ", text)
        text = re.sub(r"([:;])\s*", r"\1 … ", text)
    elif pace == "fast":
        # trim excessive whitespace/ellipses
        text = re.sub(r"\s*…\s*", " ", text)
        text = re.sub(r"\s+", " ", text)
    return text.strip()

# Initialize session state
if "messages" not in st.session_state:
    st.session_state.messages = []
if "debug_mode" not in st.session_state:
    st.session_state.debug_mode = False


def detect_script(text):
    """Detect which script the text is written in"""
    has_devanagari = bool(DEVANAGARI_PATTERN.search(text))
    has_bengali = bool(BENGALI_PATTERN.search(text))

    if has_devanagari and not has_bengali:
        return "hindi"
    elif has_bengali and not has_devanagari:
        return "bengali"
    elif has_devanagari and has_bengali:
        return "mixed"
    else:
        return "other"

# Sidebar for API keys (with env fallbacks)
with st.sidebar:
    st.header("⚙️ কনফিগারেশন (বাংলা-শুধু)")

    st.subheader("🔊 ElevenLabs API")
    elevenlabs_key = st.text_input(
        "ElevenLabs API কী",
        value=os.getenv("ELEVENLABS_KEY", ""),
        type="password",
        key="elevenlabs",
    )

    # Jessica default (set an env ELEVENLABS_JESSICA_ID or paste manually)
    default_jessica = os.getenv("ELEVENLABS_JESSICA_ID", "")
    voice_id = st.text_input(
        "ভয়েস আইডি (TTS) — Jessica সুপারিশকৃত",
        value=default_jessica or os.getenv("ELEVENLABS_VOICE_ID", ""),
        key="voice",
        help="Jessica ভয়েসের ID ব্যবহার করুন (সাইডবারে বা .env এ ELEVENLABS_JESSICA_ID)"
    )

    use_jessica = st.button("↪️ Jessica ভয়েস ব্যবহার করুন")
    if use_jessica and default_jessica:
        voice_id = default_jessica
        st.success("Jessica ভয়েস সিলেক্ট হয়েছে।")

    if elevenlabs_key:
        st.success(f"✓ ElevenLabs API কী সেট করা হয়েছে")
    else:
        st.warning("⚠️ ElevenLabs API কী খালি!")

    st.divider()

    st.subheader("LLM API (IONOS)")
    llm_url = st.text_input(
        "LLM API URL",
        value=os.getenv(
            "LLM_URL", "https://openai.inference.de-txl.ionos.com/v1/chat/completions"
        ),
        key="llm_url",
    )
    llm_bearer = st.text_input(
        "Bearer টোকেন",
        value=os.getenv("LLM_BEARER", ""),
        type="password",
        key="llm_bearer",
    )
    model_name = st.text_input(
        "মডেল নাম",
        value=os.getenv(
            "LLM_MODEL", "openai/meta-llama/Meta-Llama-3.1-8B-Instruct"
        ),
        key="model_name",
    )

    if llm_bearer:
        st.success(f"✓ Bearer টোকেন সেট করা হয়েছে ({len(llm_bearer)} অক্ষর)")
    else:
        st.warning("⚠️ Bearer টোকেন খালি!")

    st.divider()

    # Debug mode toggle
    st.session_state.debug_mode = st.checkbox("🐛 ডিবাগ মোড সক্রিয় করুন", value=st.session_state.debug_mode)

    if st.button("কথোপকথন মুছুন"):
        st.session_state.messages = []
        st.rerun()

# Main app
st.title("🎙️ ভয়েস এআই সহায়ক — শুধুই বাংলা")
st.caption("ElevenLabs (STT + TTS) ও IONOS LLM দিয়ে বাংলায় কথা বলুন — Jessica voice + Emotion cues")

# Language detection warning
st.info("⚠️ **গুরুত্বপূর্ণ**: অনুগ্রহ করে **পরিষ্কার বাংলায়** কথা বলুন। হিন্দি বা ইংরেজি এড়িয়ে চলুন।")

# Display chat messages
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.write(msg["content"]) 
        if msg["role"] == "assistant" and "audio" in msg and msg["audio"]:
            st.audio(msg["audio"], format="audio/mp3")
        if st.session_state.debug_mode and "script" in msg:
            st.caption(f"🔍 স্ক্রিপ্ট: {msg['script']}")
        if st.session_state.debug_mode and msg.get("tts_meta"):
            st.caption(f"🎚️ TTS: {msg['tts_meta']}")

# Audio recorder
audio_file = st.audio_input("আপনার বার্তা বাংলায় রেকর্ড করুন")

if audio_file:
    # Check if all keys are provided
    if not all([elevenlabs_key, llm_url, llm_bearer]):
        st.error(
            "⚠️ অনুগ্রহ করে সাইডবারে সমস্ত API কী প্রদান করুন অথবা এনভায়রনমেন্ট ভেরিয়েবল সেট করুন"
        )
        missing = []
        if not elevenlabs_key:
            missing.append("ElevenLabs কী")
        if not llm_url:
            missing.append("LLM URL")
        if not llm_bearer:
            missing.append("Bearer টোকেন")
        st.info("অনুপস্থিত: " + ", ".join(missing))
    else:
        try:
            with st.spinner("আপনার ভয়েস প্রসেস করা হচ্ছে..."):
                # 1) Speech-to-Text using ElevenLabs (Bangla)
                audio_bytes = audio_file.read()

                # Create temporary file for audio
                with tempfile.NamedTemporaryFile(delete=False, suffix=".mp3") as temp_audio:
                    temp_audio.write(audio_bytes)
                    temp_audio_path = temp_audio.name

                try:
                    if st.session_state.debug_mode:
                        st.info(f"🔍 ElevenLabs STT শুরু হচ্ছে...")

                    client = ElevenLabs(api_key=elevenlabs_key)

                    with open(temp_audio_path, "rb") as audio_file_handle:
                        result = client.speech_to_text.convert(
                            file=audio_file_handle.read(),
                            model_id="scribe_v1",
                            language_code="bn"
                        )

                    user_text = result.text or ""

                    if st.session_state.debug_mode:
                        st.code(f"Raw Transcript: {user_text}")
                        st.info(f"🔍 ট্রান্সক্রিপশন সম্পূর্ণ")

                    detected_script = detect_script(user_text)

                    if detected_script == "hindi":
                        st.warning("⚠️ **সতর্কতা**: হিন্দি লিপি সনাক্ত করা হয়েছে! অনুগ্রহ করে বাংলায় কথা বলুন।")
                        st.error(f"সনাক্তকৃত টেক্সট: {user_text}")
                        st.info("💡 টিপস: পরিষ্কারভাবে বাংলা উচ্চারণে কথা বলুন এবং হিন্দি শব্দ এড়িয়ে চলুন।")
                    elif detected_script == "mixed":
                        st.warning("⚠️ **সতর্কতা**: মিশ্র লিপি সনাক্ত করা হয়েছে (বাংলা + হিন্দি)!")
                    elif detected_script == "bengali":
                        st.success("✅ বাংলা লিপি সনাক্ত করা হয়েছে!")
                    elif detected_script == "other":
                        st.info("ℹ️ অন্য লিপি সনাক্ত করা হয়েছে (সম্ভবত ইংরেজি)")

                    st.session_state.messages.append({
                        "role": "user",
                        "content": user_text,
                        "script": detected_script
                    })

                    with st.chat_message("user"):
                        st.write(user_text)
                        if st.session_state.debug_mode:
                            st.caption(f"🔍 স্ক্রিপ্ট: {detected_script}")

                    # 2) Send to LLM (Bangla-only system + reminder)
                    with st.spinner("চিন্তা করছি (বাংলা)..."):
                        headers = {
                            "Authorization": f"Bearer {llm_bearer}",
                            "Content-Type": "application/json",
                        }

                        llm_messages = [
                            {"role": "system", "content": BANGLA_SYSTEM_MSG},
                        ]

                        for i, m in enumerate(st.session_state.messages):
                            content = m["content"]
                            if m["role"] == "user" and i == len(st.session_state.messages) - 1:
                                content = content + LANGUAGE_REMINDER
                            llm_messages.append({"role": m["role"], "content": content})

                        payload = {
                            "model": model_name,
                            "messages": llm_messages,
                            "max_tokens": 1000,
                            "temperature": 0.6,
                        }

                        if st.session_state.debug_mode:
                            st.code(f"LLM Request to: {llm_url}")
                            st.code(f"Model: {model_name}")

                        try:
                            response = requests.post(
                                llm_url, json=payload, headers=headers, timeout=30
                            )
                            response.raise_for_status()
                        except requests.exceptions.HTTPError as e:
                            if e.response is not None and e.response.status_code == 401:
                                st.error("🔐 **প্রমাণীকরণ ব্যর্থ!** আপনার Bearer টোকেন চেক করুন।")
                                if len(llm_bearer) > 8:
                                    st.code(f"টোকেন প্রিভিউ: {llm_bearer[:4]}...{llm_bearer[-4:]}")
                                st.stop()
                            elif e.response is not None and e.response.status_code == 400:
                                st.error("❌ **খারাপ অনুরোধ (৪০০)** — মডেল নাম/পেলোড ফরম্যাট যাচাই করুন")
                                try:
                                    st.json(e.response.json())
                                except:
                                    st.text(e.response.text)
                                st.info(f"বর্তমান মডেল: {model_name}")
                                st.stop()
                            else:
                                st.error(
                                    f"HTTP ত্রুটি: {e.response.status_code if e.response else 'অজানা'}"
                                )
                                try:
                                    st.json(e.response.json())
                                except Exception:
                                    if e.response is not None:
                                        st.text(e.response.text)
                                st.stop()

                    llm_response = response.json()

                    if st.session_state.debug_mode:
                        st.code("LLM Response:")
                        st.json(llm_response)

                    assistant_text = None
                    if "choices" in llm_response and len(llm_response["choices"]) > 0:
                        assistant_text = (
                            llm_response["choices"][0].get("message", {}).get("content", "")
                        )
                    if not assistant_text and "response" in llm_response:
                        assistant_text = llm_response["response"]
                    if not assistant_text and "content" in llm_response:
                        assistant_text = llm_response["content"]
                    if not assistant_text:
                        assistant_text = "দুঃখিত, আমি একটি উত্তর তৈরি করতে পারিনি।"

                    # === Extract <tts>{...}</tts> control block from model output ===
                    tts_cfg = {"emotion": "neutral", "pace": "normal"}
                    m = re.search(r"<tts>\s*(\{.*?\})\s*</tts>", assistant_text, re.S)
                    if m:
                        try:
                            parsed = json.loads(m.group(1))
                            if isinstance(parsed, dict):
                                tts_cfg.update({k: parsed.get(k, v) for k, v in tts_cfg.items()})
                        except Exception:
                            pass
                        # remove control block from spoken text
                        assistant_text = assistant_text.replace(m.group(0), "").strip()

                    # Ensure Bengali script
                    response_script = detect_script(assistant_text)
                    if response_script != "bengali" and st.session_state.debug_mode:
                        st.warning(f"⚠️ LLM উত্তর বাংলায় নয়! সনাক্তকৃত স্ক্রিপ্ট: {response_script}")

                    # 3) Text processing for pacing
                    assistant_spoken = apply_pacing(assistant_text, tts_cfg.get("pace", "normal"))

                    # 4) Text-to-Speech using ElevenLabs (Bangla) — Jessica voice
                    with st.spinner("বক্তৃতা তৈরি করা হচ্ছে (বাংলা, Jessica)…"):
                        try:
                            preset = EMOTION_PRESETS.get(tts_cfg.get("emotion", "neutral"), EMOTION_PRESETS["neutral"])
                            audio_generator = client.text_to_speech.convert(
                                text=assistant_spoken,
                                voice_id=voice_id,
                                model_id="eleven_multilingual_v2",
                                voice_settings=VoiceSettings(
                                    stability=preset["stability"],
                                    similarity_boost=preset["similarity_boost"],
                                    style=preset["style"],
                                    use_speaker_boost=True,
                                ),
                            )
                            audio_bytes_response = b"".join(chunk for chunk in audio_generator)
                            tts_meta = {"voice_id": voice_id, **preset, "pace": tts_cfg.get("pace")}
                        except Exception as e:
                            st.error(f"TTS ত্রুটি: {str(e)}")
                            audio_bytes_response = None
                            tts_meta = None

                    # Display assistant message with audio
                    st.session_state.messages.append(
                        {
                            "role": "assistant",
                            "content": assistant_text,
                            "audio": audio_bytes_response,
                            "script": response_script,
                            "tts_meta": tts_meta,
                        }
                    )
                    with st.chat_message("assistant"):
                        st.write(assistant_text)
                        if audio_bytes_response:
                            st.audio(audio_bytes_response, format="audio/mp3")
                        if st.session_state.debug_mode and tts_meta:
                            st.caption(f"🎚️ TTS: {tts_meta}")

                finally:
                    # Clean up temporary file
                    try:
                        if os.path.exists(temp_audio_path):
                            os.remove(temp_audio_path)
                    except Exception:
                        pass
        except Exception as e:
            st.error(f"ত্রুটি: {str(e)}")
            st.exception(e)

# Instructions
with st.expander("ℹ️ কীভাবে ব্যবহার করবেন"):
    st.markdown(
        """
**এই অ্যাপে শুধুমাত্র বাংলা ভাষা সমর্থিত।** 🎯

**ব্যবহার পদ্ধতি:**
১) সাইডবারে API কী ঠিকভাবে দিন (ElevenLabs ও LLM Bearer টোকেন)
২) মাইক্রোফোন আইকনে ক্লিক করে **পরিষ্কার বাংলায়** কথা বলুন
৩) এআই আপনার কথাকে লিখবে (ElevenLabs STT), বাংলা উত্তর তৈরি করবে, তারপর সেটি বাংলায় শোনাবে (ElevenLabs TTS — Jessica)

**কণ্ঠের অনুভূতি (Emotion) কিভাবে কাজ করে:**
- মডেল প্রতিটি উত্তরের শেষে এমন একটি ব্লক যোগ করবে, উদাহরণ: 
  `<tts>{"emotion":"empathetic","pace":"slow"}</tts>`
- সমর্থিত emotion: neutral, empathetic, excited, serious, angry
- pace: slow, normal, fast

**প্রয়োজনীয় API কী:**
- `ELEVENLABS_KEY` — ElevenLabs API কী
- `ELEVENLABS_JESSICA_ID` — (ঐচ্ছিক) Jessica ভয়েস ID
- `LLM_URL`, `LLM_MODEL`, `LLM_BEARER`
        """
    )

# Debug section at bottom
if st.session_state.debug_mode:
    with st.expander("🐛 ডিবাগ তথ্য"):
        st.write("**কনফিগারেশন:**")
        st.code(f"""
STT/TTS প্রোভাইডার: ElevenLabs
LLM URL: {llm_url}
মডেল: {model_name}
ভয়েস আইডি: {voice_id}
API কী স্থিতি:
  - ElevenLabs: {'✓' if elevenlabs_key else '✗'}
  - LLM Bearer: {'✓' if llm_bearer else '✗'}
        """)

        if st.session_state.messages:
            st.write("**বার্তা ইতিহাস:**")
            for i, msg in enumerate(st.session_state.messages):
                st.write(f"{i+1}. {msg['role']}: {msg['content'][:70]}... (স্ক্রিপ্ট: {msg.get('script', 'N/A')})")
                if msg.get('tts_meta'):
                    st.caption(f"🎚️ {msg['tts_meta']}")
