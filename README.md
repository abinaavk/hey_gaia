# GAIA HOME
### Self-hosted voice assistant with ESP32 nodes and local LLM

![Version](https://img.shields.io/badge/version-1.0.0-22d3a0?style=flat-square)
![Platform](https://img.shields.io/badge/platform-Raspberry%20Pi%205-22d3a0?style=flat-square)
![License](https://img.shields.io/badge/license-MIT-22d3a0?style=flat-square)
![Python](https://img.shields.io/badge/python-3.11-22d3a0?style=flat-square)

> A fully self-hosted smart home voice assistant. ESP32-C3 nodes wake on "Hey Gaia", stream audio to a Raspberry Pi 5 server running Whisper STT + Ollama LLM, and play back responses via gTTS. No cloud. No subscriptions. No data leaving your network.

---

## Table of Contents

- [Overview](#overview)
- [Architecture](#architecture)
- [Hardware](#hardware)
- [Software Stack](#software-stack)
- [Project Structure](#project-structure)
- [Installation](#installation)
- [Configuration](#configuration)
- [Usage](#usage)
- [API Reference](#api-reference)
- [ESP32 Firmware](#esp32-firmware)
- [Spotify Integration](#spotify-integration)
- [Admin Dashboard](#admin-dashboard)
- [Deployment](#deployment)
- [Bill of Materials](#bill-of-materials)
- [Roadmap](#roadmap)
- [License](#license)

---

## Overview

Gaia Home is a multi-room voice assistant built entirely on open-source software and commodity hardware. The system consists of:

- **ESP32-C3 nodes** placed around the house — each with a microphone, speaker, and LED ring
- **Raspberry Pi 5 server** running the full AI stack locally
- **Flask web interface** accessible at `heygaia.gaiasentinel.online` via Cloudflare Tunnel

All speech processing, intent recognition, and response generation happens on-device. No audio is sent to external servers.

---

## Architecture

```
┌─────────────────────────────────────────────────────────┐
│                    ESP32-C3 NODE                         │
│                                                          │
│  INMP441 Mic ──► Wake Word Detection                     │
│                        │                                 │
│                        ▼                                 │
│               Record Audio (WAV)                         │
│                        │                                 │
│                        ▼                                 │
│            POST /transcribe (WiFi)                       │
└────────────────────────┬────────────────────────────────┘
                         │
                         ▼ HTTP
┌─────────────────────────────────────────────────────────┐
│                RASPBERRY PI 5 SERVER                     │
│                                                          │
│   Flask (Waitress)                                       │
│        │                                                 │
│        ├──► Whisper STT ──► transcribed text             │
│        │                         │                       │
│        │                         ▼                       │
│        │                   Ollama LLM                    │
│        │                  (llama3.2)                     │
│        │                         │                       │
│        │                         ▼                       │
│        ├──► gTTS ──► MP3 response file                   │
│        │                         │                       │
│        └──► return audio_url ◄───┘                       │
│                                                          │
│   SQLite DB   Spotify OAuth   Cloudflare Tunnel          │
└─────────────────────────────────────────────────────────┘
                         │
                         ▼
              heygaia.gaiasentinel.online
```

### Request Flow

1. ESP32 node detects wake word "Hey Gaia"
2. Records audio until silence detected
3. POSTs WAV file to `/transcribe` with `device_id`
4. Server runs Whisper on audio → plain text
5. Text routed to Ollama (llama3.2) for response
6. Response converted to MP3 via gTTS
7. Server returns `{ "audio_url": "/audio/<id>", "type": "tts" }`
8. ESP32 fetches and plays the MP3

---

## Hardware

### ESP32-C3 Node (per unit)

| Component | Model | Purpose |
|---|---|---|
| Microcontroller | ESP32-C3 SuperMini | Main controller, WiFi |
| Microphone | INMP441 | I2S digital audio input |
| Amplifier | MAX98357A | I2S audio output |
| Speaker | 3W 4Ω 40mm | Response playback |
| LED Ring | WS2812B (12px) | Visual status indicator |
| Battery | 18650 Li-ion | Portable power |
| Charger | TP4056 | Battery charging circuit |
| Boost converter | MT3608 | Step up to 5V |
| Enclosure | Custom PLA (3D printed) | Housing |

### LED States

| State | Color | Pattern |
|---|---|---|
| Idle | White | Slow breathing |
| Listening | Cyan | Solid |
| Processing | Amber | Chase animation |
| Speaking | Green | Pulse |
| Error | Red | Fast flash |
| No WiFi | Yellow | Slow blink |

### Server

| Component | Model |
|---|---|
| SBC | Raspberry Pi 5 8GB |
| Storage | 64GB MicroSD (Class 10) |
| Network | Ethernet (wired) |
| OS | Raspberry Pi OS Lite 64-bit |

---

## Software Stack

| Layer | Technology |
|---|---|
| Web framework | Flask 3.x + Waitress |
| Speech-to-text | OpenAI Whisper (base model) |
| LLM | Ollama + llama3.2 |
| Text-to-speech | gTTS |
| Database | SQLite |
| Auth | SHA-256 hashed passwords |
| Spotify | Spotipy (OAuth 2.0) |
| Tunnel | Cloudflare Tunnel (free tier) |
| ESP32 firmware | MicroPython |
| Process manager | systemd |

---

## Project Structure

```
heygaia/
├── app.py                  # Flask app factory, route registration
├── services.py             # Whisper, Ollama, gTTS logic
├── auth.py                 # Login, logout, session management
├── spotify.py              # Spotify OAuth + playback control
├── admin.py                # User management, logs, queue API
├── models.py               # SQLite helpers
├── requirements.txt        # Python dependencies
├── .env                    # Environment variables (not in repo)
├── .env.example            # Template for .env
│
├── templates/
│   ├── login.html          # Auth page
│   ├── dashboard.html      # Main admin dashboard
│   └── spotify_result.html # OAuth callback result
│
├── static/
│   └── favicon.ico
│
├── firmware/
│   ├── main.py             # ESP32 MicroPython entry point
│   ├── wifi.py             # WiFi connection handler
│   ├── audio.py            # I2S mic recording + playback
│   ├── leds.py             # WS2812B state animations
│   └── config.py           # Server URL, device ID, credentials
│
└── logs/
    └── gaia.log
```

---

## Installation

### Prerequisites

```bash
# System dependencies
sudo apt update
sudo apt install ffmpeg python3-dev build-essential git -y

# Ollama
curl -fsSL https://ollama.ai/install.sh | sh
ollama pull llama3.2
```

### Server Setup

```bash
# Clone repository
git clone https://github.com/Abinaavk/hey_gaia.git
cd hey_gaia

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install PyTorch (CPU only — required before Whisper)
pip install torch --index-url https://download.pytorch.org/whl/cpu

# Install Whisper
pip install openai-whisper

# Install remaining dependencies
pip install -r requirements.txt

# Configure environment
cp .env.example .env
nano .env
```

### Install Order (critical)

> PyTorch must be installed before openai-whisper. Installing in wrong order causes import errors.

```
1. torch (CPU build)
2. openai-whisper
3. everything else via requirements.txt
```

---

## Configuration

Copy `.env.example` to `.env` and fill in:

```env
# Server
SECRET_KEY=your_secret_key_here
DB_PATH=/absolute/path/to/gaia.db
PORT=5101

# Ollama
OLLAMA_URL=http://localhost:11434
OLLAMA_MODEL=llama3.2

# Spotify (optional)
SPOTIFY_CLIENT_ID=your_client_id
SPOTIFY_CLIENT_SECRET=your_client_secret
SPOTIFY_REDIRECT_URI=https://heygaia.gaiasentinel.online/callback
```

> **Important:** `DB_PATH` must be an absolute path. Relative paths will resolve incorrectly when run as a systemd service.

### Initialize Database

```bash
python3 -c "from models import init_db; init_db()"
```

This creates the `users`, `spotify_tokens`, `spotify_states`, and `sessions` tables.

### Default Admin Credentials

```
username: admin
password: admin
```

**Change this immediately after first login.**

---

## Usage

### Start Server (development)

```bash
source venv/bin/activate
python3 app.py
```

### Start Server (production)

```bash
sudo systemctl start heygaia
sudo systemctl status heygaia
```

### Test Audio Pipeline

```bash
# Generate test audio
python3 -c "from gtts import gTTS; t = gTTS('hey gaia turn on the lights'); t.save('test.mp3')"
ffmpeg -i test.mp3 test.wav

# Test transcription endpoint
curl -X POST http://localhost:5101/transcribe \
  -F "audio=@test.wav" \
  -F "device_id=test-device-01"

# Expected response
# {"audio_url": "/audio/eda922f8", "type": "tts"}
```

---

## API Reference

### Authentication

| Method | Route | Description |
|---|---|---|
| GET | `/login` | Login page |
| POST | `/login` | Authenticate user |
| GET | `/logout` | End session |

### Core

| Method | Route | Description |
|---|---|---|
| GET | `/` | Dashboard (auth required) |
| POST | `/transcribe` | Submit audio, returns audio_url |
| GET | `/audio/<fname>` | Serve TTS audio file |
| GET | `/wake_check` | Heartbeat for ESP32 nodes |

### Admin API

| Method | Route | Description |
|---|---|---|
| GET | `/api/logs` | Server logs (last 100 lines) |
| GET | `/api/sessions` | Active device sessions |
| GET | `/api/queue` | Current request queue |
| GET | `/api/users` | List all users |
| POST | `/api/users` | Create user |
| DELETE | `/api/users/<username>` | Delete user |

### Spotify

| Method | Route | Description |
|---|---|---|
| GET | `/spotify/connect` | Begin OAuth flow |
| GET | `/callback` | OAuth callback |
| POST | `/spotify/disconnect` | Revoke tokens |
| POST | `/spotify/toggle` | Play/pause toggle |
| GET | `/api/spotify/auth_url` | Get auth URL for user |

### Transcribe Request

```
POST /transcribe
Content-Type: multipart/form-data

Fields:
  audio     — WAV file (16kHz, mono recommended)
  device_id — unique string identifying the ESP32 node

Response:
  { "audio_url": "/audio/<id>", "type": "tts" }
  or
  { "audio_url": "/audio/<id>", "type": "spotify", "action": "play" }
```

---

## ESP32 Firmware

Flash MicroPython to the ESP32-C3, then upload the `firmware/` directory.

### Configure Node

Edit `firmware/config.py`:

```python
WIFI_SSID     = "your_network"
WIFI_PASSWORD = "your_password"
SERVER_URL    = "http://192.168.1.x:5101"
DEVICE_ID     = "node-living-room"
WAKE_WORD     = "hey gaia"
```

### Flash via mpremote

```bash
pip install mpremote
mpremote connect /dev/ttyUSB0 fs cp firmware/main.py :main.py
mpremote connect /dev/ttyUSB0 fs cp firmware/config.py :config.py
mpremote connect /dev/ttyUSB0 fs cp firmware/audio.py :audio.py
mpremote connect /dev/ttyUSB0 fs cp firmware/leds.py :leds.py
mpremote connect /dev/ttyUSB0 reset
```

### I2S Pinout (ESP32-C3 SuperMini)

| Signal | GPIO | Component |
|---|---|---|
| I2S_SCK (mic) | GPIO4 | INMP441 SCK |
| I2S_WS (mic) | GPIO5 | INMP441 WS |
| I2S_SD (mic) | GPIO6 | INMP441 SD |
| I2S_BCLK (amp) | GPIO7 | MAX98357A BCLK |
| I2S_LRC (amp) | GPIO8 | MAX98357A LRC |
| I2S_DIN (amp) | GPIO9 | MAX98357A DIN |
| LED Data | GPIO10 | WS2812B DIN |

---

## Spotify Integration

Each user authenticates Spotify independently via OAuth 2.0.

### Setup

1. Create app at [developer.spotify.com](https://developer.spotify.com)
2. Add redirect URI: `https://heygaia.gaiasentinel.online/callback`
3. Copy Client ID and Secret to `.env`

### Voice Commands

| Command | Action |
|---|---|
| "Hey Gaia, play music" | Resume playback |
| "Hey Gaia, pause" | Pause playback |
| "Hey Gaia, next song" | Skip track |
| "Hey Gaia, play [artist/song]" | Search and play |

### Per-user Tokens

Spotify tokens are stored per user in SQLite. Each user must authenticate once via `/spotify/connect`. Tokens are refreshed automatically.

---

## Admin Dashboard

Access at `https://heygaia.gaiasentinel.online` (or `http://localhost:5101`).

### Features

- Live server stats (uptime, active nodes, queue depth)
- Request log viewer
- Active session monitor
- User management (create / delete accounts)
- Per-user Spotify connection status
- Auto-refresh every 4 seconds

---

## Deployment

### systemd Service

`/etc/systemd/system/heygaia.service`:

```ini
[Unit]
Description=Gaia Home Voice Assistant
After=network.target ollama.service

[Service]
Type=simple
User=pi
WorkingDirectory=/opt/heygaia
ExecStart=/opt/heygaia/venv/bin/python app.py
Restart=always
RestartSec=3
StartLimitBurst=0
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable heygaia
sudo systemctl start heygaia
```

### Cloudflare Tunnel

```bash
# Install cloudflared
wget https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64.deb
sudo dpkg -i cloudflared-linux-arm64.deb

# Authenticate and create tunnel
cloudflared tunnel login
cloudflared tunnel create heygaia
cloudflared tunnel route dns heygaia heygaia.gaiasentinel.online

# Run as service
sudo cloudflared service install
sudo systemctl enable cloudflared
sudo systemctl start cloudflared
```

### Known Limitations

- gTTS requires internet access for TTS generation. Offline alternative: [Piper TTS](https://github.com/rhasspy/piper)
- Whisper `tiny` model recommended on Pi 3B/4B for speed. `base` model works well on Pi 5.
- Ollama with llama3.2 takes ~3-5 seconds to respond on Pi 5 8GB.
- Wake word detection is software-based on ESP32 — accuracy depends on ambient noise.

---

## Bill of Materials

### Hardware (per node + server)

| Component | Qty | Unit Cost (USD) | Total | Distributor |
|---|---|---|---|---|
| ESP32-C3 SuperMini | 1 | $7.49 | $7.49 | Amazon |
| INMP441 microphone | 1 | $3.69 | $3.69 | Amazon |
| MAX98357A amplifier | 1 | $4.34 | $4.34 | Amazon |
| Small speaker 3W | 2 | $2.06 | $4.12 | Amazon |
| WS2812B LED strip | 1 | $2.71 | $2.71 | Amazon |
| 18650 Li-ion battery | 1 | $4.81 | $4.81 | Amazon |
| TP4056 charger | 2 | $1.31 | $2.62 | Amazon |
| MT3608 boost converter | 1 | $2.28 | $2.28 | Amazon |
| Enclosure/case | 1 | $5.00 | $5.00 | Local Vendor |
| Misc (wires, resistors) | 1 | $10.88 | $10.88 | Mercy Electronics |
| Raspberry Pi 5 8GB | 1 | $146.83 | $146.83 | Robu |
| 64GB MicroSD | 1 | $10.88 | $10.88 | Amazon |
| Cat6 Ethernet cable | 1 | $2.16 | $2.16 | Amazon |
| **TOTAL** | | | **$196.93** | |

### Software

All software components are free and open source.

| Component | License |
|---|---|
| Flask | BSD |
| Whisper | MIT |
| Ollama | MIT |
| gTTS | MIT |
| MicroPython | MIT |
| Cloudflare Tunnel | Free tier |

---

## Roadmap

- [ ] ESP32-C3 firmware (hardware phase)
- [ ] Offline TTS with Piper
- [ ] Wake word engine on ESP32 (Microphone array)
- [ ] Multi-room audio sync
- [ ] Home automation relay control (lights, fans)
- [ ] Mobile app for remote access
- [ ] Change password page in dashboard
- [ ] OTA firmware updates for ESP32 nodes

---

## License

MIT License — see [LICENSE](LICENSE) for details.

---

*Built by Abinaav K · Chennai, India · 2026*  
*GitHub: [github.com/Abinaavk/hey_gaia](https://github.com/Abinaavk/hey_gaia)*
