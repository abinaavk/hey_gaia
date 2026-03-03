# ═══════════════════════════════════════════════════════════════
# spotify_auth.py — Per-user Spotify OAuth with token storage
# ═══════════════════════════════════════════════════════════════

import os, json, time, sqlite3, secrets
import requests as _requests
from urllib.parse import urlencode
from dotenv import load_dotenv

load_dotenv()

CLIENT_ID     = os.getenv("SPOTIFY_CLIENT_ID",     "")
CLIENT_SECRET = os.getenv("SPOTIFY_CLIENT_SECRET", "")
REDIRECT_URI  = os.getenv("SPOTIFY_REDIRECT_URI",  "")
DB_PATH       = os.getenv("DB_PATH", "gaia.db")

SCOPE = "user-read-playback-state user-modify-playback-state"
AUTH_URL  = "https://accounts.spotify.com/authorize"
TOKEN_URL = "https://accounts.spotify.com/api/token"
API_BASE  = "https://api.spotify.com/v1"

# ── DB setup ──────────────────────────────────────────────────
def init_spotify_db():
    con = sqlite3.connect(DB_PATH)
    con.execute("""
        CREATE TABLE IF NOT EXISTS spotify_tokens (
            device_id     TEXT PRIMARY KEY,
            access_token  TEXT NOT NULL,
            refresh_token TEXT NOT NULL,
            expires_at    INTEGER NOT NULL
        )
    """)
    # Pending OAuth states: state_key -> device_id
    con.execute("""
        CREATE TABLE IF NOT EXISTS spotify_states (
            state     TEXT PRIMARY KEY,
            device_id TEXT NOT NULL,
            created   INTEGER NOT NULL
        )
    """)
    con.commit()
    con.close()

# ── State management ──────────────────────────────────────────
def create_auth_state(device_id):
    """Generate a random state key and store device_id against it."""
    state = secrets.token_urlsafe(16)
    con   = sqlite3.connect(DB_PATH)
    # Clean up old states first (older than 10 minutes)
    con.execute("DELETE FROM spotify_states WHERE created < ?", (int(time.time()) - 600,))
    con.execute("INSERT OR REPLACE INTO spotify_states VALUES (?,?,?)",
                (state, device_id, int(time.time())))
    con.commit()
    con.close()
    return state

def get_device_from_state(state):
    """Look up device_id from state key and delete it (one-time use)."""
    con = sqlite3.connect(DB_PATH)
    row = con.execute("SELECT device_id FROM spotify_states WHERE state=?", (state,)).fetchone()
    if row:
        con.execute("DELETE FROM spotify_states WHERE state=?", (state,))
        con.commit()
    con.close()
    return row[0] if row else None

# ── Token storage ─────────────────────────────────────────────
def save_token(device_id, token_data):
    expires_at = int(time.time()) + token_data.get('expires_in', 3600)
    con = sqlite3.connect(DB_PATH)
    con.execute("""
        INSERT OR REPLACE INTO spotify_tokens
        (device_id, access_token, refresh_token, expires_at)
        VALUES (?,?,?,?)
    """, (device_id,
          token_data['access_token'],
          token_data.get('refresh_token', ''),
          expires_at))
    con.commit()
    con.close()

def get_token(device_id):
    """Get a valid access token for the device, refreshing if needed."""
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        "SELECT access_token, refresh_token, expires_at FROM spotify_tokens WHERE device_id=?",
        (device_id,)
    ).fetchone()
    con.close()
    if not row:
        return None  # not authorized yet
    access_token, refresh_token, expires_at = row
    # Refresh if expired or expiring in next 60s
    if int(time.time()) >= expires_at - 60:
        new_token = _refresh_token(refresh_token)
        if not new_token:
            return None
        # Preserve refresh_token if new one not provided
        if 'refresh_token' not in new_token:
            new_token['refresh_token'] = refresh_token
        save_token(device_id, new_token)
        return new_token['access_token']
    return access_token

def has_token(device_id):
    con = sqlite3.connect(DB_PATH)
    row = con.execute(
        "SELECT 1 FROM spotify_tokens WHERE device_id=?", (device_id,)
    ).fetchone()
    con.close()
    return bool(row)

def revoke_token(device_id):
    con = sqlite3.connect(DB_PATH)
    con.execute("DELETE FROM spotify_tokens WHERE device_id=?", (device_id,))
    con.commit()
    con.close()

# ── OAuth URL builder ─────────────────────────────────────────
def get_auth_url(device_id):
    """Build the Spotify authorization URL for this device."""
    state  = create_auth_state(device_id)
    params = {
        'client_id':     CLIENT_ID,
        'response_type': 'code',
        'redirect_uri':  REDIRECT_URI,
        'scope':         SCOPE,
        'state':         state,
        'show_dialog':   'true'   # always show login, allows switching accounts
    }
    return AUTH_URL + '?' + urlencode(params)

# ── Token exchange ────────────────────────────────────────────
def exchange_code(code):
    """Exchange authorization code for access + refresh tokens."""
    r = _requests.post(TOKEN_URL, data={
        'grant_type':   'authorization_code',
        'code':         code,
        'redirect_uri': REDIRECT_URI,
    }, headers=_auth_header(), timeout=10)
    r.raise_for_status()
    return r.json()

def _refresh_token(refresh_token):
    """Refresh an expired access token."""
    try:
        r = _requests.post(TOKEN_URL, data={
            'grant_type':    'refresh_token',
            'refresh_token': refresh_token,
        }, headers=_auth_header(), timeout=10)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"[spotify_auth] Refresh error: {e}")
        return None

def _auth_header():
    import base64
    creds = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
    return {'Authorization': f'Basic {creds}'}

# ── Spotify API calls using stored token ──────────────────────
def sp_get(device_id, endpoint):
    token = get_token(device_id)
    if not token:
        return None
    r = _requests.get(f"{API_BASE}{endpoint}",
                      headers={'Authorization': f'Bearer {token}'}, timeout=10)
    return r.json() if r.ok else None

def sp_put(device_id, endpoint, body=None):
    token = get_token(device_id)
    if not token:
        return False
    r = _requests.put(f"{API_BASE}{endpoint}",
                      json=body,
                      headers={'Authorization': f'Bearer {token}',
                               'Content-Type': 'application/json'}, timeout=10)
    return r.status_code in (200, 204)

def sp_post(device_id, endpoint, body=None):
    token = get_token(device_id)
    if not token:
        return False
    r = _requests.post(f"{API_BASE}{endpoint}",
                       json=body,
                       headers={'Authorization': f'Bearer {token}',
                                'Content-Type': 'application/json'}, timeout=10)
    return r.status_code in (200, 204)

# ── High-level Spotify actions ────────────────────────────────
def play_song(device_id, query):
    """Search for a track and play it on the user's active Spotify device."""
    token = get_token(device_id)
    if not token:
        return 'not_authorized'
    # Search
    r = _requests.get(f"{API_BASE}/search",
                      params={'q': query, 'type': 'track', 'limit': 1},
                      headers={'Authorization': f'Bearer {token}'}, timeout=10)
    if not r.ok:
        return 'error'
    tracks = r.json().get('tracks', {}).get('items', [])
    if not tracks:
        return 'not_found'
    uri = tracks[0]['uri']
    name = tracks[0]['name']
    # Get active device
    dev_r = _requests.get(f"{API_BASE}/me/player/devices",
                          headers={'Authorization': f'Bearer {token}'}, timeout=10)
    devices = dev_r.json().get('devices', []) if dev_r.ok else []
    if not devices:
        return 'no_device'
    did = next((d['id'] for d in devices if d['is_active']), devices[0]['id'])
    # Play
    ok = sp_put(device_id, f"/me/player/play?device_id={did}", {'uris': [uri]})
    print(f"[spotify] Playing '{name}' for {device_id}")
    return 'ok' if ok else 'error'

def toggle_playback(device_id, action='toggle'):
    """Pause or resume playback for a specific user."""
    token = get_token(device_id)
    if not token:
        return 'not_authorized'
    current = sp_get(device_id, '/me/player')
    if not current:
        return 'no_device'
    playing = current.get('is_playing', False)
    if action == 'pause' or (action == 'toggle' and playing):
        ok = sp_put(device_id, '/me/player/pause')
    else:
        ok = sp_put(device_id, '/me/player/play')
    return 'ok' if ok else 'error'

def get_all_tokens():
    """For admin dashboard — list which devices have authorized Spotify."""
    con  = sqlite3.connect(DB_PATH)
    rows = con.execute("SELECT device_id, expires_at FROM spotify_tokens").fetchall()
    con.close()
    now  = int(time.time())
    return [{'device_id': r[0], 'expired': r[1] < now} for r in rows]
