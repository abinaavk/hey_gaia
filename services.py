# ═══════════════════════════════════════════════════════════════
# services.py  —  All Gaia Home services in one module
# ═══════════════════════════════════════════════════════════════

import os, uuid, json, re, threading, time, requests
from datetime import datetime
from collections import deque
from dotenv import load_dotenv
from gtts import gTTS
import spotipy
from spotipy.oauth2 import SpotifyOAuth
from spotify_auth import (play_song as _sp_play, toggle_playback as _sp_toggle, has_token, get_auth_url, init_spotify_db)

load_dotenv()
init_spotify_db()

# ── Config from .env ──────────────────────────────────────────
OLLAMA_URL   = os.getenv("OLLAMA_URL",   "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "llama3.2:1b")

WEATHER_API_KEY = os.getenv("WEATHER_API_KEY", "")

SPOTIFY_CLIENT_ID     = os.getenv("SPOTIFY_CLIENT_ID",     "")
SPOTIFY_CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET", "")
SPOTIFY_REDIRECT_URI  = os.getenv("SPOTIFY_REDIRECT_URI",  "http://localhost:8888/callback")

# ── Event log (in-memory, last 200 events) ────────────────────
_logs = deque(maxlen=200)

def log_event(device_id, event_type, data=None):
    entry = {
        'ts':        datetime.now().isoformat(timespec='seconds'),
        'device_id': device_id,
        'type':      event_type,
        'data':      data or {}
    }
    _logs.appendleft(entry)
    print(f"[log] {entry['ts']} [{device_id}] {event_type}: {data}")

def get_logs(n=50):
    return list(_logs)[:n]


# ══════════════════════════════════════════════════════════════
# WHISPER STT
# ══════════════════════════════════════════════════════════════
import whisper as _whisper

_whisper_model = None

def _get_whisper():
    global _whisper_model
    if _whisper_model is None:
        print("[whisper] Loading base model (~1GB RAM)...")
        _whisper_model = _whisper.load_model("base")
        print("[whisper] Ready.")
    return _whisper_model

def transcribe_audio(path):
    if not os.path.exists(path):
        return ""
    try:
        m      = _get_whisper()
        result = m.transcribe(path, language='en', fp16=False)
        text   = result.get('text', '').strip()
        print(f"[whisper] Transcribed: '{text}'")
        return text
    except Exception as e:
        print(f"[whisper] Error: {e}")
        return ""


# ══════════════════════════════════════════════════════════════
# OLLAMA AI
# ══════════════════════════════════════════════════════════════
def ollama_raw(system, prompt):
    try:
        r = requests.post(OLLAMA_URL, json={
            "model":  OLLAMA_MODEL,
            "system": system,
            "prompt": prompt,
            "stream": False
        }, timeout=30)
        r.raise_for_status()
        return r.json().get('response', '').strip()
    except Exception as e:
        print(f"[ollama] Error: {e}")
        return ""

def ask_ollama(question):
    sys_p = (
        "You are Gaia, a helpful smart home voice assistant. "
        "Answer concisely in 1-3 sentences. "
        "Do not use markdown, bullet points, or special characters. "
        "Speak naturally as if talking out loud."
    )
    ans = ollama_raw(sys_p, question)
    return ans if ans else "I'm sorry, I couldn't process that."


# ══════════════════════════════════════════════════════════════
# INTENT DETECTION
# ══════════════════════════════════════════════════════════════
_INTENT_SYS = """You are an intent classifier for a smart home assistant.
Classify the user command into ONE intent and return ONLY a valid JSON object.

Available intents:
- {"intent":"play_song","song":"<song or artist name>"}
- {"intent":"set_timer","seconds":<int>,"label":"<optional>"}
- {"intent":"set_reminder","message":"<reminder text>","delay_seconds":<int>}
- {"intent":"weather","city":"<city name>"}
- {"intent":"smart_home","action":"on|off|toggle","device":"<device>"}
- {"intent":"question"}

Rules:
- Return ONLY the JSON, no explanation, no markdown.
- Convert durations to seconds (5 minutes = 300, 1 hour = 3600).
- Default city for weather is Chennai.
- If unclear, return {"intent":"question"}.
"""

def detect_intent(text):
    try:
        raw = ollama_raw(_INTENT_SYS, text)
        m   = re.search(r'\{.*\}', raw, re.DOTALL)
        if m:
            return json.loads(m.group())
    except Exception as e:
        print(f"[intent] Error: {e}")
    return {'intent': 'question'}


# ══════════════════════════════════════════════════════════════
# TEXT TO SPEECH (gTTS)
# ══════════════════════════════════════════════════════════════
def speak(text):
    """Generate TTS audio, save to /tmp, return URL path."""
    fid  = uuid.uuid4().hex[:8]
    path = f"/tmp/tts_{fid}.mp3"
    try:
        tts = gTTS(text=text, lang='en', slow=False)
        tts.save(path)
        print(f"[tts] Saved: {path}")
        return f"/audio/{fid}"
    except Exception as e:
        print(f"[tts] Error: {e}")
        return ""


# ══════════════════════════════════════════════════════════════
# SPOTIFY CONTROL
# ══════════════════════════════════════════════════════════════
_sp = None

def _get_spotify():
    global _sp
    if _sp is None:
        if not SPOTIFY_CLIENT_ID or not SPOTIFY_CLIENT_SECRET:
            print("[spotify] Missing credentials in .env")
            return None
        _sp = spotipy.Spotify(auth_manager=SpotifyOAuth(
            client_id=SPOTIFY_CLIENT_ID,
            client_secret=SPOTIFY_CLIENT_SECRET,
            redirect_uri=SPOTIFY_REDIRECT_URI,
            scope="user-read-playback-state user-modify-playback-state"
        ))
    return _sp

def play_song(device_id, query):
    """
    Returns:
      'ok'             — playing successfully
      'not_authorized' — user needs to auth Spotify first
      'no_device'      — no active Spotify device found
      'not_found'      — track not found
      'error'          — API error
    """
    return _sp_play(device_id, query)

def toggle_playback(device_id, action='toggle'):
    return _sp_toggle(device_id, action)

# ══════════════════════════════════════════════════════════════
# SCHEDULER (timers & reminders)
# ══════════════════════════════════════════════════════════════
def set_timer(device_id, seconds, label='timer'):
    """Fire a log event after N seconds (server-side tracking only)."""
    def _fire():
        time.sleep(seconds)
        log_event(device_id, 'timer_done', {'label': label, 'seconds': seconds})
        print(f"[scheduler] Timer done: {label} ({seconds}s)")
    t = threading.Thread(target=_fire, daemon=True)
    t.start()

def set_reminder(device_id, message, delay_seconds):
    def _fire():
        time.sleep(delay_seconds)
        log_event(device_id, 'reminder_done', {'message': message})
        print(f"[scheduler] Reminder: {message}")
    t = threading.Thread(target=_fire, daemon=True)
    t.start()


# ══════════════════════════════════════════════════════════════
# WEATHER
# ══════════════════════════════════════════════════════════════
def get_weather(city='Chennai'):
    if not WEATHER_API_KEY:
        return "Weather API key is not set in .env"

    try:
        url = (
            f"https://api.openweathermap.org/data/2.5/weather"
            f"?q={city}&appid={WEATHER_API_KEY}&units=metric"
        )
        r    = requests.get(url, timeout=5)
        data = r.json()
        desc = data['weather'][0]['description']
        temp = data['main']['temp']
        feel = data['main']['feels_like']
        return (
            f"In {city}, it is currently {desc} with a temperature of "
            f"{temp:.0f} degrees Celsius, feeling like {feel:.0f} degrees."
        )
    except Exception as e:
        print(f"[weather] Error: {e}")
        return f"Sorry, I couldn't get the weather for {city} right now."
