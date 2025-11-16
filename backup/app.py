# app.py
import streamlit as st
import assemblyai as aai
import requests
import os
import tempfile
from elevenlabs.client import ElevenLabs
from elevenlabs import VoiceSettings

# Page config
st.set_page_config(page_title="Voice AI Assistant", page_icon="🎙️", layout="centered")

# Initialize session state
if 'messages' not in st.session_state:
    st.session_state.messages = []

# Sidebar for API keys (with environment variable fallbacks)
with st.sidebar:
    st.header("⚙️ Configuration")
    
    assemblyai_key = st.text_input(
        "AssemblyAI API Key", 
        value=os.getenv("ASSEMBLYAI_KEY", ""),
        type="password", 
        key="assemblyai"
    )
    
    st.subheader("LLM API (IONOS)")
    llm_url = st.text_input(
        "LLM API URL", 
        value=os.getenv("LLM_URL", "https://openai.inference.de-txl.ionos.com/v1/chat/completions"),
        key="llm_url"
    )
    llm_bearer = st.text_input(
        "Bearer Token", 
        value=os.getenv("LLM_BEARER", ""),
        type="password", 
        key="llm_bearer"
    )
    
    model_name = st.text_input(
        "Model Name",
        value=os.getenv("LLM_MODEL", "openai/meta-llama/Meta-Llama-3.1-8B-Instruct"),
        key="model_name"
    )
    
    # Debug info (shows if token is set without revealing it)
    if llm_bearer:
        st.success(f"✓ Bearer token set ({len(llm_bearer)} characters)")
    else:
        st.warning("⚠️ Bearer token is empty!")
    
    elevenlabs_key = st.text_input(
        "ElevenLabs API Key", 
        value=os.getenv("ELEVENLABS_KEY", ""),
        type="password", 
        key="elevenlabs"
    )
    voice_id = st.text_input(
        "Voice ID", 
        value=os.getenv("ELEVENLABS_VOICE_ID", "gg"),
        key="voice"
    )
    
    st.divider()
    if st.button("Clear Conversation"):
        st.session_state.messages = []
        st.rerun()

# Main app
st.title("🎙️ Voice AI Assistant")
st.caption("Speak to your AI assistant using AssemblyAI, IONOS LLM, and ElevenLabs")

# Display chat messages
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.write(msg["content"])
        if msg["role"] == "assistant" and "audio" in msg:
            st.audio(msg["audio"], format="audio/mp3")

# Audio recorder
audio_file = st.audio_input("Record your message")

if audio_file:
    # Check if all keys are provided
    if not all([assemblyai_key, llm_url, llm_bearer, elevenlabs_key]):
        st.error("⚠️ Please provide all API keys in the sidebar or set environment variables")
        missing = []
        if not assemblyai_key:
            missing.append("AssemblyAI Key")
        if not llm_url:
            missing.append("LLM URL")
        if not llm_bearer:
            missing.append("Bearer Token")
        if not elevenlabs_key:
            missing.append("ElevenLabs Key")
        st.info("Missing: " + ", ".join(missing))
    else:
        try:
            with st.spinner("Processing your voice..."):
                # 1. Speech-to-Text with AssemblyAI
                aai.settings.api_key = assemblyai_key
                
                # Save audio to temporary file
                audio_bytes = audio_file.read()
                
                # Create a temporary file
                with tempfile.NamedTemporaryFile(delete=False, suffix='.mp3') as temp_audio:
                    temp_audio.write(audio_bytes)
                    temp_audio_path = temp_audio.name
                
                try:
                    # Transcribe using file path
                    transcriber = aai.Transcriber()
                    transcript = transcriber.transcribe(temp_audio_path)
                    
                    if transcript.status == aai.TranscriptStatus.error:
                        st.error(f"Transcription error: {transcript.error}")
                    else:
                        user_text = transcript.text
                        
                        # Display user message
                        st.session_state.messages.append({"role": "user", "content": user_text})
                        with st.chat_message("user"):
                            st.write(user_text)
                        
                        # 2. Send to LLM API
                        with st.spinner("Thinking..."):
                            headers = {
                                "Authorization": f"Bearer {llm_bearer}",
                                "Content-Type": "application/json"
                            }
                            
                            # Prepare messages for LLM - include system message
                            llm_messages = [
                                {"role": "system", "content": "You are a helpful AI assistant. Provide clear, concise, and friendly responses."}
                            ]
                            
                            # Add conversation history
                            for m in st.session_state.messages:
                                llm_messages.append({"role": m["role"], "content": m["content"]})
                            
                            # Construct proper payload
                            payload = {
                                "model": model_name,
                                "messages": llm_messages,
                                "max_tokens": 1000,
                                "temperature": 0.7
                            }
                            
                            try:
                                response = requests.post(llm_url, json=payload, headers=headers, timeout=30)
                                response.raise_for_status()
                            except requests.exceptions.HTTPError as e:
                                if e.response.status_code == 401:
                                    st.error("🔐 **Authentication Failed!**")
                                    st.error("Your Bearer token is invalid or expired.")
                                    st.info("Please check:\n"
                                           "1. Token is copied correctly (no extra spaces)\n"
                                           "2. Token hasn't expired\n"
                                           "3. Token has proper permissions for the API")
                                    if len(llm_bearer) > 8:
                                        st.code(f"Token preview: {llm_bearer[:4]}...{llm_bearer[-4:]}")
                                    raise
                                elif e.response.status_code == 400:
                                    st.error("❌ **Bad Request (400)**")
                                    st.error("The API rejected the request. This usually means:")
                                    st.info("1. Model name is incorrect\n"
                                           "2. Message format is wrong\n"
                                           "3. Missing required fields")
                                    try:
                                        error_detail = e.response.json()
                                        st.json(error_detail)
                                    except:
                                        st.text(e.response.text)
                                    st.info(f"Current model: {model_name}")
                                    raise
                                else:
                                    st.error(f"HTTP Error {e.response.status_code}")
                                    try:
                                        st.json(e.response.json())
                                    except:
                                        st.text(e.response.text)
                                    raise
                            
                            # Extract assistant response
                            llm_response = response.json()
                            
                            # Debug: Show API response structure
                            # st.json(llm_response)  # Uncomment to debug
                            
                            # Try multiple possible response formats
                            assistant_text = None
                            
                            # OpenAI-style format
                            if "choices" in llm_response and len(llm_response["choices"]) > 0:
                                assistant_text = llm_response["choices"][0].get("message", {}).get("content", "")
                            
                            # Alternative format
                            if not assistant_text and "response" in llm_response:
                                assistant_text = llm_response["response"]
                            
                            # Another alternative
                            if not assistant_text and "content" in llm_response:
                                assistant_text = llm_response["content"]
                            
                            if not assistant_text:
                                st.error("⚠️ Couldn't extract response from API")
                                st.json(llm_response)
                                assistant_text = "Sorry, I couldn't generate a response."
                        
                        # 3. Text-to-Speech with ElevenLabs
                        with st.spinner("Generating speech..."):
                            client = ElevenLabs(api_key=elevenlabs_key)
                            
                            audio_generator = client.text_to_speech.convert(
                                text=assistant_text,
                                voice_id=voice_id,
                                model_id="eleven_multilingual_v2",
                                voice_settings=VoiceSettings(
                                    stability=0.5,
                                    similarity_boost=0.75,
                                    style=0.0,
                                    use_speaker_boost=True
                                )
                            )
                            
                            # Collect audio bytes from generator
                            audio_bytes_response = b"".join(chunk for chunk in audio_generator)
                        
                        # Display assistant message with audio
                        st.session_state.messages.append({
                            "role": "assistant",
                            "content": assistant_text,
                            "audio": audio_bytes_response
                        })
                        
                        with st.chat_message("assistant"):
                            st.write(assistant_text)
                            st.audio(audio_bytes_response, format="audio/mp3")
                
                finally:
                    # Clean up temporary file
                    if os.path.exists(temp_audio_path):
                        os.remove(temp_audio_path)
                    
        except Exception as e:
            st.error(f"Error: {str(e)}")
            st.exception(e)

# Instructions
with st.expander("ℹ️ How to use"):
    st.markdown("""
    1. **Add your API keys** in the sidebar or set environment variables
    
    2. **Click the microphone icon** to record your voice
    
    3. **Wait for the AI** to:
       - Transcribe your speech
       - Generate a response
       - Convert it back to speech
    
    4. **Listen to the response** and continue the conversation!
    
    **Environment Variables (Optional):**
    - `ASSEMBLYAI_KEY`
    - `LLM_URL` (default: https://openai.inference.de-txl.ionos.com/v1/chat/completions)
    - `LLM_MODEL` (default: openai/meta-llama/Meta-Llama-3.1-8B-Instruct)
    - `LLM_BEARER`
    - `ELEVENLABS_KEY`
    - `ELEVENLABS_VOICE_ID`
    
    **Troubleshooting:**
    - **401 Error**: Check your Bearer token
    - **400 Error**: Verify model name and payload format
    - **Transcription issues**: Check audio quality and AssemblyAI key
    """)