#!/usr/bin/env python3
"""Heart-rate page: live pulse waveform, heart rate and labelled recordings.

Reads heart_rate/heart_rate.ino over USB or Wi-Fi (TCP port 8766).
USB is preferred when plugged in; falls back to Wi-Fi automatically.

  .venv/bin/python tools/heart_rate_page.py          # opens http://127.0.0.1:8770

Recordings: recordings/hr_<time>_<label>/samples.csv (+ session.json); gitignored.
"""

import argparse
import csv
import glob
import json
import math
import re
import socket
import statistics
import threading
import time
import webbrowser
from collections import deque
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FS = 50.0  # samples per second from the sensor
FINGER_IR_MIN = 22000  # infrared level with a fingertip on the sensor (low LED current 0x08)
BPM_MIN, BPM_MAX = 40, 210
REFRACTORY_S = 60 / BPM_MAX
ROOT = Path(__file__).resolve().parents[1]
HEART_TCP_PORT = 8766
USB_GLOB = '/dev/cu.usbserial-*'


def _stream_token() -> str:
    """Read STREAM_TOKEN from heart_rate/secrets.h, or fall back to fall_detection/secrets.h."""
    for p in [
        ROOT / 'heart_rate' / 'secrets.h',
        ROOT / 'fall_detection' / 'secrets.h',
    ]:
        if p.exists():
            m = re.search(r'STREAM_TOKEN\s+"([^"]+)"', p.read_text())
            if m:
                return m.group(1)
    return ''


def _find_heart_esp32() -> str | None:
    """Scan local subnet for the heart-rate ESP32 TCP stream."""
    import ipaddress

    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('8.8.8.8', 80))
        local_ip = s.getsockname()[0]
        s.close()
    except Exception:
        return None
    net = ipaddress.IPv4Network(local_ip + '/24', strict=False)
    found = []
    lock = threading.Lock()

    def probe(ip):
        try:
            with socket.create_connection((str(ip), HEART_TCP_PORT), timeout=0.3):
                with lock:
                    found.append(str(ip))
        except Exception:
            pass

    threads = [threading.Thread(target=probe, args=(ip,), daemon=True) for ip in net.hosts()]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=1)
    return found[0] if found else None


def utc_now():
    return datetime.now(UTC).isoformat(timespec='milliseconds')


class Biquad:
    """Second-order Butterworth section (RBJ audio-EQ cookbook), direct form I."""

    def __init__(self, kind, f0, fs):
        w0 = 2 * math.pi * f0 / fs
        cos, alpha = math.cos(w0), math.sin(w0) / (2 * math.sqrt(0.5))
        if kind == 'low':
            b = [(1 - cos) / 2, 1 - cos, (1 - cos) / 2]
        else:
            b = [(1 + cos) / 2, -(1 + cos), (1 + cos) / 2]
        a0 = 1 + alpha
        self.b = [v / a0 for v in b]
        self.a = [-2 * cos / a0, (1 - alpha) / a0]
        self.x = [0.0, 0.0]
        self.y = [0.0, 0.0]

    def __call__(self, x):
        y = (
            self.b[0] * x
            + self.b[1] * self.x[0]
            + self.b[2] * self.x[1]
            - self.a[0] * self.y[0]
            - self.a[1] * self.y[1]
        )
        self.x = [x, self.x[0]]
        self.y = [y, self.y[0]]
        return y


class HeartRate:
    """Beat detection on the infrared signal.

    1. Finger check: IR above FINGER_IR_MIN, otherwise everything resets.
    2. Band-pass 0.5-3.5 Hz (30-210 bpm): two 2nd-order high-pass sections remove the DC
       level and breathing drift (0.25 Hz is attenuated about 16x), one 2nd-order low-pass
       removes noise. The signal is inverted because blood absorbs infrared light: each
       heartbeat is a dip in the raw reading.
    3. A beat is a local maximum above 60% of the recent pulse amplitude (envelope halving
       every 2 s), at least REFRACTORY_S and 60% of the current beat interval after the
       previous beat (rejects the filter's small after-bump at slow heart rates).
    4. Heart rate = 60 / mean of the last 8 beat intervals within 20% of their median.
    """

    def __init__(self, fs=FS):
        self.fs = fs
        self.decay = 0.5 ** (1 / (2 * fs))
        self.reset()

    def reset(self):
        self.filters = [
            Biquad('high', 0.5, self.fs),
            Biquad('high', 0.5, self.fs),
            Biquad('low', 3.5, self.fs),
        ]
        self.first = None
        self.prev = [0.0, 0.0]
        self.envelope = 0.0
        self.last_beat = None
        self.intervals = deque(maxlen=8)
        self.n = 0
        self.finger = False

    def update(self, ir):
        """Feed one IR sample; returns the filtered value (for the waveform)."""
        self.finger = ir >= FINGER_IR_MIN
        if not self.finger:
            if self.n:
                self.reset()
            return 0.0
        self.n += 1
        if self.first is None:
            self.first = float(ir)  # start the filters from zero, not a huge step
        x = self.first - ir  # inverted
        for f in self.filters:
            x = f(x)
        if self.n < 2 * self.fs:  # filters settle for 2 s after the finger arrives
            return x
        self.envelope = max(abs(x), self.envelope * self.decay)
        p2, p1 = self.prev
        self.prev = [p1, x]
        t = self.n / self.fs
        if p1 > p2 and p1 >= x and p1 > 0.6 * self.envelope:
            min_gap = (
                max(REFRACTORY_S, 0.6 * statistics.median(self.intervals))
                if self.intervals
                else REFRACTORY_S
            )
            if self.last_beat is None or t - self.last_beat >= min_gap:
                if self.last_beat is not None:
                    gap = t - self.last_beat
                    if gap <= 60 / BPM_MIN:
                        self.intervals.append(gap)
                    elif gap > 3.0:
                        self.intervals.clear()  # lost the pulse: start over
                    # otherwise one beat was missed: skip this interval only
                self.last_beat = t
        return x

    @property
    def bpm(self):
        if not self.finger or len(self.intervals) < 3:
            return None
        # Mean of the intervals near the median: robust to an odd beat, and finer than the
        # 20 ms sample spacing that limits a single interval (3% at 180 bpm).
        m = statistics.median(self.intervals)
        return 60 / statistics.fmean(g for g in self.intervals if abs(g - m) <= 0.2 * m)


class Station:
    def __init__(self, port, out_dir, wifi_only=False):
        self.port = port
        self.wifi_only = wifi_only
        self.out_dir = out_dir
        self.lock = threading.Lock()
        self.hr = HeartRate()
        self.wave = deque(maxlen=int(8 * FS))
        self.messages = deque(maxlen=8)
        self.connected = False
        self.ir = self.red = None
        self.resets = 0
        self.last_sample_at = 0.0
        self.session = None

    # ---- recording ----
    def start(self, label, notes):
        label = label.strip()
        if not label:
            return 'Type what you are doing first (e.g. resting, after stairs).'
        with self.lock:
            if self.session:
                return 'Already recording. Press Stop first.'
            stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')
            folder = self.out_dir / f'hr_{stamp}_{re.sub(r"[^a-zA-Z0-9_-]+", "_", label)[:40]}'
            folder.mkdir(parents=True)
            f = (folder / 'samples.csv').open('x', newline='')
            w = csv.writer(f)
            w.writerow(['host_time_utc', 't_ms', 'red', 'ir', 'finger', 'bpm'])
            self.session = {
                'folder': folder,
                'file': f,
                'writer': w,
                'rows': 0,
                'bpms': [],
                'started': time.monotonic(),
                'resets_at_start': self.resets,
                'meta': {
                    'label': label,
                    'notes': notes.strip(),
                    'started_utc': utc_now(),
                    'port': self.port,
                    'sample_rate_hz': FS,
                },
            }
        return None

    def stop(self):
        with self.lock:
            s = self.session
            if not s:
                return 'Not recording.'
            self.session = None
            s['file'].close()
            b = s['bpms']
            s['meta'].update(
                ended_utc=utc_now(),
                samples=s['rows'],
                elapsed_s=round(time.monotonic() - s['started'], 1),
                sensor_resets=self.resets - s['resets_at_start'],
                median_bpm=round(statistics.median(b), 1) if b else None,
            )
            (s['folder'] / 'session.json').write_text(json.dumps(s['meta'], indent=2) + '\n')
        return None

    # ---- stream ----
    def handle_line(self, line):
        line = line.strip()
        if not line or line.startswith('t_ms'):
            return
        with self.lock:
            if line.startswith('#'):
                text = line.lstrip('# ')
                self.messages.append(text)
                if text.startswith('Sensor reset itself'):
                    self.resets += 1
                    self.hr.reset()
                return
            try:
                t_ms, red, ir = (int(v) for v in line.split(','))
            except ValueError:
                return
            self.red, self.ir = red, ir
            self.last_sample_at = time.time()
            self.wave.append(self.hr.update(ir))
            bpm = self.hr.bpm
            s = self.session
            if s:
                s['writer'].writerow(
                    [utc_now(), t_ms, red, ir, int(self.hr.finger), f'{bpm:.1f}' if bpm else '']
                )
                s['rows'] += 1
                if bpm and s['rows'] % int(FS) == 0:
                    s['bpms'].append(bpm)

    def reader(self):
        self._wifi_host = None
        while True:
            port = (
                None
                if self.wifi_only
                else (self.port or next(iter(sorted(glob.glob(USB_GLOB))), None))
            )
            import os

            if port and os.path.exists(port):
                self._reader_usb(port)
            else:
                self._reader_wifi()

    def _reader_usb(self, port: str):
        import serial

        try:
            with serial.Serial(port, 115200, timeout=1) as ser:
                with self.lock:
                    self.connected = True
                    self.messages.append(f'Connected to {port}')
                buf = b''
                while True:
                    buf += ser.read(4096)
                    *lines, buf = buf.split(b'\n')
                    for raw in lines:
                        self.handle_line(raw.decode(errors='replace'))
        except (OSError, ValueError) as exc:
            with self.lock:
                self.connected = False
                self.messages.append(f'USB disconnected ({exc.__class__.__name__}); retrying')
            time.sleep(1)

    def _reader_wifi(self):
        host = self._wifi_host
        if not host:
            with self.lock:
                self.messages.append('No USB port found; scanning for ESP32 on Wi-Fi…')
            host = _find_heart_esp32()
            if not host:
                with self.lock:
                    self.connected = False
                    self.messages.append('ESP32 not found on Wi-Fi; retrying in 5 s')
                time.sleep(5)
                return
        token = _stream_token()
        sock = None
        try:
            sock = socket.create_connection((host, HEART_TCP_PORT), timeout=5)
            time.sleep(0.1)
            if token:
                sock.sendall(token.encode() + b'\n')
            sock.settimeout(1)
            self._wifi_host = host
            with self.lock:
                self.connected = True
                self.messages.append(f'Connected via Wi-Fi ({host}:{HEART_TCP_PORT})')
            buf = b''
            while True:
                if not self.wifi_only and glob.glob(USB_GLOB):  # USB plugged in — switch back
                    break
                try:
                    chunk = sock.recv(4096)
                except TimeoutError:
                    continue
                if not chunk:
                    raise OSError('ESP32 closed the stream')
                buf += chunk
                *lines, buf = buf.split(b'\n')
                for raw in lines:
                    self.handle_line(raw.decode(errors='replace'))
        except Exception as exc:
            self._wifi_host = None
            with self.lock:
                self.connected = False
                self.messages.append(f'Wi-Fi disconnected ({exc.__class__.__name__}); retrying')
            time.sleep(1)
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

    def status(self):
        with self.lock:
            s = self.session
            fresh = time.time() - self.last_sample_at < 2
            bpm = self.hr.bpm
            return {
                'connected': self.connected,
                'streaming': fresh,
                'finger': self.hr.finger and fresh,
                'bpm': round(bpm) if bpm and fresh else None,
                'ir': self.ir,
                'resets': self.resets,
                'messages': list(self.messages),
                'wave': [round(v, 1) for v in list(self.wave)[::2]],
                'recording': {
                    'label': s['meta']['label'],
                    'rows': s['rows'],
                    'elapsed': round(time.monotonic() - s['started']),
                }
                if s
                else None,
                'history': self.history(),
            }

    def history(self, limit=10):
        items = []
        for p in sorted(self.out_dir.glob('hr_*/session.json'), reverse=True)[:limit]:
            try:
                m = json.loads(p.read_text())
            except (OSError, ValueError):
                continue
            items.append(
                {
                    k: m.get(k)
                    for k in ('started_utc', 'label', 'elapsed_s', 'median_bpm', 'sensor_resets')
                }
            )
        return items


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>Heart rate</title>
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
body{font-family:-apple-system,system-ui,sans-serif;margin:0;background:#f4f5f7;color:#1d2433}
main{max-width:820px;margin:0 auto;padding:18px}
.card{background:#fff;border-radius:12px;padding:16px;margin-bottom:14px;box-shadow:0 1px 3px #0001}
.row{display:flex;gap:14px;align-items:center;flex-wrap:wrap}
#bpm{font-size:64px;font-weight:700;min-width:170px}
#bpm small{font-size:20px;font-weight:400;color:#667}
.pill{padding:6px 12px;border-radius:99px;font-weight:600}
.ok{background:#dff3e4;color:#17663a}.warn{background:#fff1d6;color:#8a5a00}.bad{background:#fde2e1;color:#a11b16}
canvas{width:100%;height:160px;background:#fbfbfd;border-radius:8px}
input{font-size:16px;padding:8px;border:1px solid #ccd;border-radius:8px}
button{font-size:16px;padding:9px 18px;border:0;border-radius:8px;background:#1f4e79;color:#fff;cursor:pointer}
button.stop{background:#a11b16}
pre{white-space:pre-wrap;font-size:13px;margin:0;color:#445}
table{width:100%;border-collapse:collapse;font-size:14px}td,th{text-align:left;padding:4px 6px;border-bottom:1px solid #eee}
.help{color:#556;font-size:14px}
</style></head><body><main>
<h2>Heart rate (MAX30102 on ESP32)</h2>
<div class="card row">
  <div id="bpm">--<small> bpm</small></div>
  <div><div id="conn" class="pill warn">Starting...</div><p id="hint" class="help"></p></div>
</div>
<div class="card"><canvas id="wave" width="780" height="160"></canvas>
<p class="help">Pulse waveform (filtered infrared, last 8 s). Each peak is one heartbeat.</p></div>
<div class="card">
  <div class="row"><input id="label" placeholder="What are you doing? e.g. resting seated" size="34">
  <input id="notes" placeholder="Notes (optional)" size="22">
  <button id="go">Start recording</button></div>
  <p id="rec" class="help">Rest a fingertip lightly on the sensor and keep still. Pressing hard stops the pulse.</p>
</div>
<div class="card"><b>Device messages</b><pre id="msgs"></pre></div>
<div class="card"><b>Recent recordings</b><table id="hist"></table></div>
</main><script>
const $ = id => document.getElementById(id);
let recording = false;
async function post(path, body) {
  const r = await fetch(path, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
  const j = await r.json(); if (j.error) alert(j.error);
}
$('go').onclick = () => recording ? post('/stop') : post('/start', {label: $('label').value, notes: $('notes').value});
function draw(w) {
  const c = $('wave'), g = c.getContext('2d');
  g.clearRect(0, 0, c.width, c.height);
  if (!w.length) return;
  const m = Math.max(...w.map(Math.abs)) || 1;
  g.strokeStyle = '#c0392b'; g.lineWidth = 2; g.beginPath();
  w.forEach((v, i) => { const x = i / (w.length - 1) * c.width, y = c.height / 2 - v / m * c.height * 0.42;
    i ? g.lineTo(x, y) : g.moveTo(x, y); });
  g.stroke();
}
function set(el, cls, text) { el.className = 'pill ' + cls; el.textContent = text; }
async function tick() {
  try {
    const s = await (await fetch('/status')).json();
    $('bpm').innerHTML = (s.bpm ?? '--') + '<small> bpm</small>';
    if (!s.connected) { set($('conn'), 'bad', 'ESP32 not connected'); $('hint').textContent = 'Plug the ESP32 into USB.'; }
    else if (!s.streaming) { set($('conn'), 'bad', 'No data from sensor');
      $('hint').textContent = s.resets ? `The sensor keeps resetting itself (${s.resets} times): power problem. Check the VIN and GND solder joints.` : 'Waiting for the sensor; see device messages.'; }
    else if (!s.finger) { set($('conn'), 'warn', 'No finger'); $('hint').textContent = 'Rest a fingertip lightly on the sensor.'; }
    else if (s.bpm == null) { set($('conn'), 'warn', 'Finding pulse...'); $('hint').textContent = 'Keep still for a few seconds.'; }
    else { set($('conn'), 'ok', 'Pulse found'); $('hint').textContent = ''; }
    draw(s.wave);
    $('msgs').textContent = s.messages.slice(-5).join('\n');
    recording = !!s.recording;
    $('go').textContent = recording ? 'Stop recording' : 'Start recording';
    $('go').className = recording ? 'stop' : '';
    if (s.recording) $('rec').textContent = `Recording "${s.recording.label}": ${s.recording.elapsed} s, ${s.recording.rows} samples`;
    $('hist').innerHTML = '<tr><th>Started (UTC)</th><th>Label</th><th>Length</th><th>Median bpm</th><th>Sensor resets</th></tr>' +
      s.history.map(h => `<tr><td>${(h.started_utc || '').slice(0, 19).replace('T', ' ')}</td><td>${h.label}</td>` +
        `<td>${h.elapsed_s ?? ''} s</td><td>${h.median_bpm ?? '-'}</td><td>${h.sensor_resets ?? 0}</td></tr>`).join('');
  } catch (e) { set($('conn'), 'bad', 'Page server stopped'); }
}
setInterval(tick, 250); tick();
</script></body></html>"""


def make_handler(station):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'hr'
        sys_version = ''

        def send(self, code, body, ctype='application/json'):
            data = body.encode() if isinstance(body, str) else body
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header(
                'Content-Security-Policy',
                "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'",
            )
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == '/':
                self.send(200, PAGE, 'text/html; charset=utf-8')
            elif self.path == '/status':
                self.send(200, json.dumps(station.status()))
            else:
                self.send(404, json.dumps({'error': 'not found'}))

        def do_POST(self):
            # Same-origin only: a page on another site cannot start or stop recordings.
            if self.headers.get('Content-Type') != 'application/json':
                return self.send(415, json.dumps({'error': 'JSON only'}))
            length = min(int(self.headers.get('Content-Length') or 0), 4096)
            try:
                body = json.loads(self.rfile.read(length) or b'{}')
            except ValueError:
                return self.send(400, json.dumps({'error': 'bad JSON'}))
            if self.path == '/start':
                err = station.start(str(body.get('label', '')), str(body.get('notes', '')))
            elif self.path == '/stop':
                err = station.stop()
            else:
                return self.send(404, json.dumps({'error': 'not found'}))
            self.send(200, json.dumps({'error': err}))

        def log_message(self, *args):
            pass

    return Handler


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument('--port', help='serial port (forces USB mode)')
    p.add_argument(
        '--usb',
        action='store_true',
        help='use USB instead of Wi-Fi (use when fall sensor is NOT on USB)',
    )
    p.add_argument(
        '--wifi-only', action='store_true', help=argparse.SUPPRESS
    )  # kept for back-compat
    p.add_argument('--http-port', type=int, default=8770)
    p.add_argument('--out', type=Path, default=ROOT / 'recordings')
    p.add_argument('--no-browser', action='store_true')
    args = p.parse_args()
    wifi_only = (
        not args.usb and not args.port
    )  # default: Wi-Fi (avoids USB conflict with fall sensor)
    station = Station(args.port, args.out, wifi_only=wifi_only)
    threading.Thread(target=station.reader, daemon=True).start()
    server = ThreadingHTTPServer(('127.0.0.1', args.http_port), make_handler(station))
    url = f'http://127.0.0.1:{args.http_port}'
    print(f'Heart-rate page: {url} (this computer only). Ctrl+C to stop.', flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        station.stop()


if __name__ == '__main__':
    main()
