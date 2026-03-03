import network
import urequests
import utime
import machine
import ustruct
import neopixel
from machine import Pin, TouchPad, I2S

# ── Config ────────────────────────────────────────────────────
WIFI_SSID    = "YOUR_WIFI_SSID"
WIFI_PASS    = "YOUR_WIFI_PASSWORD"
SERVER_URL   = "http://YOUR_SERVER_IP:5000"
DEVICE_ID    = "gaia-esp32-01"

# ── Pins ──────────────────────────────────────────────────────
LED_PIN      = 48      # WS2812B data pin
TOUCH_PIN    = 4       # TTP223 touch sensor
I2S_SCK      = 14      # INMP441 SCK
I2S_WS       = 15      # INMP441 WS
I2S_SD_IN    = 32      # INMP441 SD (mic input)
I2S_SD_OUT   = 25      # MAX98357A SD (speaker output)
I2S_WS_OUT   = 26      # MAX98357A WS
I2S_SCK_OUT  = 27      # MAX98357A SCK

# ── Audio config ──────────────────────────────────────────────
SAMPLE_RATE  = 16000
RECORD_SECS  = 5
NUM_SAMPLES  = SAMPLE_RATE * RECORD_SECS
WAKE_WORD    = "hey gaia"
AMPLITUDE_THRESHOLD = 1500   # tune based on your environment

# ── LED setup ─────────────────────────────────────────────────
np = neopixel.NeoPixel(Pin(LED_PIN), 1)

def led(r, g, b):
    np[0] = (r, g, b)
    np.write()

def led_idle():    led(0, 0, 30)      # dim blue
def led_wake():    led(30, 30, 0)     # yellow
def led_process(): led(20, 0, 30)     # purple
def led_ok():      led(0, 30, 0)      # green
def led_error():   led(30, 0, 0)      # red
def led_off():     led(0, 0, 0)

# ── WiFi ──────────────────────────────────────────────────────
def wifi_connect():
    w = network.WLAN(network.STA_IF)
    w.active(True)
    if not w.isconnected():
        print("Connecting to WiFi...")
        w.connect(WIFI_SSID, WIFI_PASS)
        t = 0
        while not w.isconnected():
            utime.sleep(0.5)
            t += 1
            if t > 30:
                led_error()
                print("WiFi failed!")
                return False
    print("WiFi connected:", w.ifconfig()[0])
    return True

# ── I2S Mic setup ─────────────────────────────────────────────
def mic_init():
    return I2S(
        0,
        sck=Pin(I2S_SCK),
        ws=Pin(I2S_WS),
        sd=Pin(I2S_SD_IN),
        mode=I2S.RX,
        bits=16,
        format=I2S.MONO,
        rate=SAMPLE_RATE,
        ibuf=4096
    )

# ── I2S Speaker setup ─────────────────────────────────────────
def spk_init():
    return I2S(
        1,
        sck=Pin(I2S_SCK_OUT),
        ws=Pin(I2S_WS_OUT),
        sd=Pin(I2S_SD_OUT),
        mode=I2S.TX,
        bits=16,
        format=I2S.MONO,
        rate=22050,
        ibuf=4096
    )

# ── Record audio to bytes ─────────────────────────────────────
def record_audio(mic, seconds=RECORD_SECS):
    print("Recording...")
    num = SAMPLE_RATE * seconds
    buf = bytearray(num * 2)   # 16-bit = 2 bytes per sample
    mic.readinto(buf)
    return buf

# ── Check amplitude (wake detection) ─────────────────────────
def check_amplitude(mic):
    buf = bytearray(512)
    mic.readinto(buf)
    mx = 0
    for i in range(0, len(buf), 2):
        s = ustruct.unpack_from('<h', buf, i)[0]
        if abs(s) > mx:
            mx = abs(s)
    return mx

# ── Build WAV header + data ───────────────────────────────────
def make_wav(pcm_data, rate=SAMPLE_RATE, bits=16, ch=1):
    dl = len(pcm_data)
    hdr = ustruct.pack(
        '<4sI4s4sIHHIIHH4sI',
        b'RIFF', dl + 36, b'WAVE',
        b'fmt ', 16, 1, ch,
        rate, rate * ch * bits // 8,
        ch * bits // 8, bits,
        b'data', dl
    )
    return hdr + pcm_data

# ── Send audio to Flask /transcribe ──────────────────────────
def send_audio(wav_bytes):
    url  = SERVER_URL + "/transcribe"
    boundary = b'----GaiaBoundary'
    body = (
        b'--' + boundary + b'\r\n'
        b'Content-Disposition: form-data; name="device_id"\r\n\r\n' +
        DEVICE_ID.encode() +
        b'\r\n--' + boundary + b'\r\n'
        b'Content-Disposition: form-data; name="audio"; filename="audio.wav"\r\n'
        b'Content-Type: audio/wav\r\n\r\n' +
        wav_bytes +
        b'\r\n--' + boundary + b'--\r\n'
    )
    hdrs = {
        'Content-Type': 'multipart/form-data; boundary=----GaiaBoundary',
        'Content-Length': str(len(body))
    }
    try:
        r = urequests.post(url, data=body, headers=hdrs, timeout=30)
        resp = r.json()
        r.close()
        return resp
    except Exception as e:
        print("Send error:", e)
        return None

# ── Play MP3 reply from server ────────────────────────────────
def play_reply(spk, url):
    try:
        r = urequests.get(url, timeout=15)
        data = r.content
        r.close()
        # stream raw PCM to speaker in chunks
        chunk = 1024
        for i in range(0, len(data), chunk):
            spk.write(data[i:i+chunk])
    except Exception as e:
        print("Play error:", e)

# ── Handle server response ────────────────────────────────────
def handle_response(resp, spk):
    if not resp:
        led_error()
        utime.sleep(1)
        return

    t = resp.get('type', '')
    print("Response type:", t)

    if t == 'tts':
        # server replies with audio URL
        led_ok()
        play_reply(spk, SERVER_URL + resp.get('audio_url', ''))

    elif t == 'command':
        # command for ESP32 to execute locally
        cmd = resp.get('command', '')
        data = resp.get('data', {})
        print("Command:", cmd, data)
        led_ok()
        handle_esp_command(cmd, data)

    elif t == 'error':
        print("Server error:", resp.get('message'))
        led_error()

    utime.sleep(0.5)
    led_idle()

# ── Handle commands meant for ESP32 ──────────────────────────
def handle_esp_command(cmd, data):
    if cmd == 'set_timer':
        secs = int(data.get('seconds', 60))
        print("Timer set for", secs, "seconds")
        # simple blocking timer with LED countdown
        for i in range(secs, 0, -1):
            if i % 10 == 0:
                print("Timer:", i, "s left")
            utime.sleep(1)
        led_ok()
        print("TIMER DONE!")
        # TODO: play alert sound

    elif cmd == 'set_reminder':
        msg = data.get('message', 'Reminder!')
        delay = int(data.get('delay_seconds', 60))
        print("Reminder in", delay, "s:", msg)
        utime.sleep(delay)
        print("REMINDER:", msg)
        led_ok()

# ── Touch sensor for Spotify pause/resume ─────────────────────
last_touch  = 0
touch_state = False   # False=playing, True=paused

def check_touch():
    global last_touch, touch_state
    t = Pin(TOUCH_PIN, Pin.IN)
    now = utime.ticks_ms()
    if t.value() == 1 and utime.ticks_diff(now, last_touch) > 500:
        last_touch = now
        touch_state = not touch_state
        action = 'pause' if touch_state else 'resume'
        print("Touch:", action)
        try:
            urequests.post(
                SERVER_URL + "/spotify/toggle",
                json={'device_id': DEVICE_ID, 'action': action},
                timeout=5
            ).close()
        except:
            pass
        led(30, 15, 0) if touch_state else led_idle()

# ── Main loop ─────────────────────────────────────────────────
def main():
    led_error()
    if not wifi_connect():
        return

    mic = mic_init()
    spk = spk_init()
    led_idle()
    print("Gaia ready — listening for wake word...")

    while True:
        check_touch()

        amp = check_amplitude(mic)
        if amp < AMPLITUDE_THRESHOLD:
            utime.sleep_ms(100)
            continue

        # Sound detected — do a quick pre-record to check wake word
        print("Sound detected (amp=%d), recording for wake check..." % amp)
        led_wake()

        raw = record_audio(mic, seconds=2)
        wav = make_wav(raw, rate=SAMPLE_RATE)

        # Send short clip to /wake_check endpoint
        try:
            r = urequests.post(
                SERVER_URL + "/wake_check",
                data=wav,
                headers={
                    'Content-Type': 'audio/wav',
                    'X-Device-Id': DEVICE_ID
                },
                timeout=10
            )
            wake_resp = r.json()
            r.close()
        except Exception as e:
            print("Wake check error:", e)
            led_idle()
            continue

        if not wake_resp.get('wake', False):
            print("Not a wake word, ignoring")
            led_idle()
            continue

        # Wake word confirmed!
        print("WAKE WORD DETECTED! Recording command...")
        led_wake()
        utime.sleep_ms(200)

        # Record the actual command
        led_process()
        raw_cmd = record_audio(mic, seconds=RECORD_SECS)
        wav_cmd = make_wav(raw_cmd, rate=SAMPLE_RATE)

        print("Sending command to server...")
        resp = send_audio(wav_cmd)
        handle_response(resp, spk)

main()
