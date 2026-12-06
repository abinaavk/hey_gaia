from flask import Flask, request, jsonify, send_file, render_template, session, redirect, url_for
from datetime import datetime
from dotenv import load_dotenv
import os, uuid, queue, threading

load_dotenv()

from services import (
    transcribe_audio, detect_intent, ask_ollama, speak,
    toggle_playback, play_song, set_timer, set_reminder,
    get_weather, log_event, get_logs
)
from spotify_auth import (
    get_auth_url, exchange_code, get_device_from_state,
    save_token, has_token, revoke_token, get_all_tokens, init_spotify_db
)
from auth import (
    init_db, verify_user, create_user, delete_user,
    get_all_users, login_required, admin_required
)

app = Flask(__name__)
app.secret_key = os.environ["SECRET_KEY"]
if not app.secret_key:
    raise RuntimeError("Set a private SECRET_KEY in .env before starting")

init_db()
init_spotify_db()

# ── Conversation sessions ─────────────────────────────────────
sessions = {}

# ── Request queue ─────────────────────────────────────────────
req_queue   = queue.Queue()
queue_stats = {'processed': 0}

def queue_worker():
    while True:
        job = req_queue.get()
        try:
            job['result'] = process_job(job)
        except Exception as e:
            print(f"[queue] Error: {e}")
            job['result'] = {'type': 'error', 'message': 'Processing failed'}
        finally:
            job['result_event'].set()
            req_queue.task_done()
            queue_stats['processed'] += 1

threading.Thread(target=queue_worker, daemon=True).start()

def process_job(job):
    did, fname = job['device_id'], job['fname']
    text = transcribe_audio(fname).strip()
    log_event(did, 'transcribe', {'text': text})
    if not text:
        return {'type': 'tts', 'audio_url': speak("Sorry, could you repeat that?")}
    if did in sessions and sessions[did].get('waiting'):
        orig   = sessions.pop(did).get('question', '')
        answer = ask_ollama(f"{orig}. To clarify: {text}")
        return {'type': 'tts', 'audio_url': speak(answer)}
    intent = detect_intent(text)
    log_event(did, 'intent', intent)
    return route_intent(did, text, intent)

def route_intent(did, text, intent):
    n = intent.get('intent', 'question')

    if n == 'play_song':
        song   = intent.get('song', text)
        # Check auth first
        if not has_token(did):
            auth_url = get_auth_url(did)
            msg = "You need to authorize Spotify first. Please check the dashboard to connect your Spotify account."
            log_event(did, 'spotify_auth_needed', {'url': auth_url})
            return {
                'type':     'tts',
                'audio_url': speak(msg),
                'action':   'spotify_auth',
                'auth_url':  auth_url
            }
        result = play_song(did, song)
        msgs = {
            'ok':             f"Playing {song} on Spotify.",
            'no_device':      "No active Spotify device found. Open Spotify on your phone or PC first.",
            'not_found':      f"Couldn't find {song} on Spotify.",
            'not_authorized': "Please authorize Spotify from the dashboard.",
            'error':          "Something went wrong with Spotify."
        }
        return {'type': 'tts', 'audio_url': speak(msgs.get(result, "Spotify error."))}

    elif n == 'set_timer':
        secs  = int(intent.get('seconds', 60))
        label = intent.get('label', 'timer')
        set_timer(did, secs, label)
        return {'type': 'command', 'command': 'set_timer',
                'data': {'seconds': secs, 'label': label},
                'audio_url': speak(f"Setting a {fmt_dur(secs)} timer.")}

    elif n == 'set_reminder':
        msg   = intent.get('message', 'Your reminder')
        delay = int(intent.get('delay_seconds', 60))
        set_reminder(did, msg, delay)
        return {'type': 'command', 'command': 'set_reminder',
                'data': {'message': msg, 'delay_seconds': delay},
                'audio_url': speak(f"Reminder set: {msg}")}

    elif n == 'weather':
        return {'type': 'tts', 'audio_url': speak(get_weather(intent.get('city', 'Chennai')))}

    elif n == 'smart_home':
        action = intent.get('action', 'toggle')
        device = intent.get('device', 'light')
        return {'type': 'command', 'command': 'smart_home',
                'data': {'action': action, 'device': device},
                'audio_url': speak(f"Turning {action} the {device}.")}

    else:
        answer = ask_ollama(text)
        if any(p in answer.lower() for p in ['could you clarify','do you mean','which one','can you specify']):
            sessions[did] = {'waiting': True, 'question': text, 'timestamp': datetime.now().isoformat()}
        return {'type': 'tts', 'audio_url': speak(answer)}

# ── Auth routes ───────────────────────────────────────────────
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        u = verify_user(request.form['username'], request.form['password'])
        if u:
            session['user'] = u
            return redirect(url_for('dashboard'))
        return render_template('login.html', error="Invalid username or password.")
    return render_template('login.html', error=None)

@app.route('/logout', methods=['POST'])
def logout():
    session.clear()
    return redirect(url_for('login'))

# ── Dashboard ─────────────────────────────────────────────────
@app.route('/')
@login_required
def dashboard():
    u   = session['user']
    did = u.get('device_id', '')
    return render_template('dashboard.html',
        username=u['username'],
        is_admin=(u['role'] == 'admin'),
        device_id=did,
        spotify_connected=has_token(did) if did else False
    )

# ── Spotify OAuth ─────────────────────────────────────────────
@app.route('/spotify/connect')
@login_required
def spotify_connect():
    """Redirect user to Spotify login page."""
    did = session['user'].get('device_id', '')
    if not did:
        return "No device linked to your account.", 400
    return redirect(get_auth_url(did))

@app.route('/callback')
def spotify_callback():
    """Spotify redirects here after user authorizes."""
    code  = request.args.get('code')
    state = request.args.get('state')
    error = request.args.get('error')

    if error:
        return render_template('spotify_result.html',
                               success=False, message=f"Authorization denied: {error}")
    if not code or not state:
        return render_template('spotify_result.html',
                               success=False, message="Invalid callback parameters.")

    did = get_device_from_state(state)
    if not did:
        return render_template('spotify_result.html',
                               success=False, message="Session expired. Please try again.")

    try:
        token_data = exchange_code(code)
        save_token(did, token_data)
        log_event(did, 'spotify_authorized', {})
        return render_template('spotify_result.html',
                               success=True, message="Spotify connected! You can close this tab.")
    except Exception as e:
        print(f"[callback] Token exchange error: {e}")
        return render_template('spotify_result.html',
                               success=False, message="Failed to get token. Please try again.")

@app.route('/spotify/disconnect', methods=['POST'])
@login_required
def spotify_disconnect():
    did = session['user'].get('device_id', '')
    if did:
        revoke_token(did)
        log_event(did, 'spotify_disconnected', {})
    return redirect(url_for('dashboard'))

# ── ESP32 endpoints ───────────────────────────────────────────
@app.route('/wake_check', methods=['POST'])
def wake_check():
    did = request.headers.get('X-Device-Id', 'unknown')
    tmp = f"/tmp/wake_{did}.wav"
    with open(tmp, 'wb') as f:
        f.write(request.data)
    text = transcribe_audio(tmp).lower().strip()
    wake = 'hey gaia' in text
    log_event(did, 'wake_check', {'text': text, 'wake': wake})
    return jsonify({'wake': wake, 'text': text})

@app.route('/transcribe', methods=['POST'])
def transcribe():
    did   = request.form.get('device_id', 'unknown')
    audio = request.files.get('audio')
    if not audio:
        return jsonify({'type': 'error', 'message': 'No audio received'})
    fname = f"/tmp/cmd_{did}_{uuid.uuid4().hex[:6]}.wav"
    audio.save(fname)
    job = {
        'job_id': uuid.uuid4().hex[:8], 'device_id': did,
        'fname': fname, 'result_event': threading.Event(), 'result': None
    }
    log_event(did, 'queued', {'position': req_queue.qsize() + 1})
    req_queue.put(job)
    if not job['result_event'].wait(timeout=60):
        log_event(did, 'timeout', {})
        return jsonify({'type': 'error', 'message': 'Request timed out'})
    return jsonify(job['result'])

@app.route('/spotify/toggle', methods=['POST'])
def spotify_toggle():
    data   = request.json or {}
    did    = data.get('device_id', 'unknown')
    action = data.get('action', 'toggle')
    result = toggle_playback(did, action)
    log_event(did, 'spotify_toggle', {'action': action, 'result': result})
    return jsonify({'ok': result == 'ok', 'result': result})

@app.route('/audio/<fname>')
def serve_audio(fname):
    p = f"/tmp/tts_{fname}.mp3"
    return send_file(p, mimetype='audio/mpeg') if os.path.exists(p) else ('not found', 404)

# ── Dashboard API ─────────────────────────────────────────────
@app.route('/api/logs')
@login_required
def api_logs():
    u    = session['user']
    logs = get_logs(100)
    if u['role'] != 'admin':
        logs = [l for l in logs if l['device_id'] == u.get('device_id')]
    return jsonify(logs[:50])

@app.route('/api/sessions')
@login_required
def api_sessions():
    u   = session['user']
    did = u.get('device_id', '')
    return jsonify(sessions if u['role'] == 'admin' else {k: v for k, v in sessions.items() if k == did})

@app.route('/api/queue')
@login_required
def api_queue():
    return jsonify({'queued': req_queue.qsize(), 'processed': queue_stats['processed']})

@app.route('/api/users')
@admin_required
def api_users():
    users  = get_all_users()
    tokens = {t['device_id']: t for t in get_all_tokens()}
    for u in users:
        t = tokens.get(u['device_id'], {})
        u['spotify_connected'] = bool(t)
        u['spotify_expired']   = t.get('expired', False)
    return jsonify(users)

@app.route('/api/users', methods=['POST'])
@admin_required
def api_create_user():
    d  = request.json or {}
    ok = create_user(d.get('username',''), d.get('password',''),
                     d.get('role','user'), d.get('device_id') or None)
    return jsonify({'ok': ok, 'error': None if ok else 'Username or device_id already exists.'})

@app.route('/api/users/<username>', methods=['DELETE'])
@admin_required
def api_delete_user(username):
    if username == 'admin':
        return jsonify({'ok': False, 'error': 'Cannot delete admin.'})
    delete_user(username)
    return jsonify({'ok': True})

@app.route('/api/spotify/auth_url')
@login_required
def api_spotify_auth_url():
    """Returns the Spotify auth URL for the logged-in user's device."""
    did = session['user'].get('device_id', '')
    if not did:
        return jsonify({'error': 'No device linked'}), 400
    return jsonify({'url': get_auth_url(did)})

def fmt_dur(s):
    if s >= 3600: return f"{s//3600} hour"
    if s >= 60:   return f"{s//60} minute"
    return f"{s} second"

if __name__ == '__main__':
    try:
        from waitress import serve
        print("Gaia Home running on http://0.0.0.0:5101")
        serve(app, host='0.0.0.0', port=5101, threads=4)
    except ImportError:
        app.run(host='0.0.0.0', port=5101, debug=False, threaded=True)
