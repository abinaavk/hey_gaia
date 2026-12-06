# Hey Gaia

ESP32 voice assistant with a Flask backend, local Ollama, speech transcription, text-to-speech, weather and Spotify controls.

**Tech stack:** Python, Flask, Waitress, SQLite, MicroPython/ESP32, Whisper, Ollama, gTTS and Spotify OAuth.

## Run the backend

Use a Python virtual environment. The speech stack needs FFmpeg and PyTorch; see the installation comments in `requirements.txt` for the CPU package option.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Fill SECRET_KEY and ADMIN_PASSWORD with new, private values before starting.
python app.py
```

The implementation listens on port **5101** (the old startup message says 5000). Connect the ESP32's `SERVER_URL` to that backend. Start Ollama separately with the model named in `.env`; the default example is `llama3.2:1b`. gTTS, weather and Spotify need network access. Configure Spotify credentials and callback URL for your own app.

## ESP32

The MicroPython client is `esp32/main.py`. Set Wi-Fi, `SERVER_URL`, device ID and pins locally before flashing. Do not commit real Wi-Fi credentials. TODO: confirm the tested board, MicroPython version, audio hardware wiring and installation steps on physical hardware.

## Status

TODO: Owner to confirm active / finished / archived. The repository contains backend and firmware implementations; hardware operation has not been verified in this cleanup.

## Credential rotation

The previous tracked `.env` exposed a session key, administrator password, weather API key and Spotify client secret. Rotate them, invalidate affected sessions/grants and keep the replacement `.env` outside Git. Existing database accounts need their passwords changed too: changing the bootstrap setting does not rotate an account already in SQLite. The PR removes the file from tracking; older Git history still contains it.

## Reuse

TODO: Confirm reuse intent and choose a project license.
