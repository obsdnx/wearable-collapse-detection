#!/usr/bin/env python3
"""Browser page for labelled data collection: type the motion, press Record.

Keeps one connection to the ESP32 (Wi-Fi stream, or USB with --serial) and reconnects automatically,
so a short Wi-Fi drop leaves a gap in the recording instead of ending it.
Recordings use the same folder layout and CSV columns as record_imu.py.
"""

import argparse
import csv
import hmac
import json
import math
import re
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
import alerts  # noqa: E402
from record_imu import FIELDS, EventTracker, Timeline, parse_sample, stream_token, utc_now  # noqa: E402

HOTSPOT_CANDIDATES = [f'172.20.10.{i}' for i in range(2, 15)]
NO_DATA_RECONNECT_S = 5
EXPECTED = ('yes', 'no', 'unsure')
SERIAL_BAUD = 460800
LIVE_SECONDS = 10


def candidate_hosts(local_ip):
    """Every address on the Mac's current /24 network, plus the iPhone hotspot range."""
    hosts = list(HOTSPOT_CANDIDATES)
    if local_ip and not local_ip.startswith('172.20.10.'):
        prefix = local_ip.rsplit('.', 1)[0]
        hosts += [f'{prefix}.{i}' for i in range(1, 255)]
    return [h for h in hosts if h != local_ip]


def find_host(hosts, port):
    """First host accepting the ESP32 stream port, tried in parallel. Connections are
    closed at once: the token is only ever sent to the chosen host, never to the others."""

    def attempt(host):
        try:
            socket.create_connection((host, port), timeout=0.7).close()
            return host
        except OSError:
            return None

    with ThreadPoolExecutor(max_workers=64) as pool:
        return next((h for h in pool.map(attempt, hosts) if h), None)


class MacAi:
    """Runs the firmware's AI (tools/ai_replay.cpp + fall_detection/ai_detector.h) on the
    live stream, so AI verdicts are shown even if the device's message is lost."""

    def __init__(self, on_result):
        root = Path(__file__).resolve().parents[1]
        self.binary = Path(tempfile.gettempdir()) / 'collect_ai_replay'
        subprocess.run(
            [
                'c++',
                '-std=c++17',
                '-O2',
                '-I',
                str(root / 'fall_detection'),
                str(root / 'tools/ai_replay.cpp'),
                '-o',
                str(self.binary),
            ],
            check=True,
        )
        self.on_result = on_result
        self.proc = None

    def feed(self, row):
        if self.proc is None or self.proc.poll() is not None:
            self.proc = subprocess.Popen(
                [self.binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, bufsize=1
            )
            threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
        self.proc.stdin.write(
            ' '.join(row[k] for k in ('t_ms', 'ax', 'ay', 'az', 'gx', 'gy', 'gz')) + '\n'
        )

    def reset(self):  # new connection: start a fresh detector (no bridging across gaps)
        if self.proc is not None:
            self.proc.stdin.close()
            self.proc = None

    def _read(self, proc):
        for line in proc.stdout:
            p = line.split()
            f = [float(x) for x in p[2:]]
            self.on_result(p[1] == '1', f[0], f[9], f[8])


class TcpLink:
    def __init__(self, sock, token=''):
        self.sock = sock
        if token:
            sock.sendall(token.encode() + b'\n')  # firmware drops clients without it

    def read(self):
        try:
            chunk = self.sock.recv(4096)
        except TimeoutError:
            return None
        if chunk == b'':
            raise OSError('ESP32 closed the stream')
        return chunk

    def close(self):
        self.sock.close()


class SerialLink:
    def __init__(self, port):
        import serial  # only needed for USB mode

        self.port = serial.Serial(baudrate=SERIAL_BAUD, timeout=0.5, exclusive=True)
        self.port.dtr = False  # opening must not reset the ESP32
        self.port.rts = False
        self.port.port = port
        self.port.open()

    def read(self):
        return self.port.read(4096) or None

    def close(self):
        self.port.close()


class Collector:
    """Owns the ESP32 connection and the (at most one) active recording."""

    def __init__(self, host, tcp_port, output_dir, local_ip=None, serial_port=None, token=''):
        self.host = host  # None = search the Mac's network (and hotspot range)
        self.searched = False
        self.serial_port = serial_port  # USB instead of Wi-Fi
        self.token = token
        self.tcp_port = tcp_port
        self.output_dir = Path(output_dir)
        self.local_ip = local_ip
        self.lock = threading.Lock()
        self.running = True
        self.connected_host = None
        self.message = 'Searching for ESP32...'
        self.latest = None
        self.session = None
        self.recent = deque(maxlen=LIVE_SECONDS * 105)  # (t_ms, accel_g, gyro_dps)
        self.messages = deque(maxlen=8)
        self.detections = deque(maxlen=10)  # (unix time, source, text) for the live view
        self.last_event_id = None
        self.mac_ai = None
        self.alerts = alerts.AlertManager({})  # replaced in main() with the Telegram config

    # ---- recording control (called from HTTP threads) ----
    def start(self, label, notes='', expected='unsure', duration=0):
        label = label.strip()
        if not label:
            return 'Type the motion first.'
        if expected not in EXPECTED:
            return 'Choose whether this is a fall.'
        if not math.isfinite(duration) or duration < 0:
            return 'Duration must be 0 or more seconds.'
        with self.lock:
            if self.session:
                return 'Already recording. Press Stop first.'
            safe = re.sub(r'[^a-zA-Z0-9_-]+', '_', label)[:60] or 'unlabelled'
            stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%S_%fZ')
            folder = self.output_dir / f'{stamp}_{safe}'
            folder.mkdir(parents=True, exist_ok=False)
            csv_file = (folder / 'samples.csv').open('x', newline='')
            writer = csv.DictWriter(
                csv_file,
                fieldnames=['host_time_utc', 'segment', 'gap_ms', 'activity_label', *FIELDS],
            )
            writer.writeheader()
            config = Path(__file__).resolve().parents[1] / 'fall_detection/config.h'
            self.session = {
                'folder': folder,
                'csv': csv_file,
                'writer': writer,
                'log': (folder / 'serial.log').open('xb'),
                'timeline': Timeline(),
                'events': EventTracker(),
                'started': time.monotonic(),
                'duration': duration,
                'rows': 0,
                'falls': 0,
                'prior': 0,
                'rejected': 0,
                'gaps': 0,
                'reconnects': 0,
                'last_device_ms': None,
                'meta': {
                    'started_utc': utc_now(),
                    'port': self.serial_port
                    or f'tcp://{self.connected_host or self.host}:{self.tcp_port}',
                    'transport': 'serial' if self.serial_port else 'tcp',
                    'baud': SERIAL_BAUD if self.serial_port else None,
                    'label': label,
                    'notes': notes.strip(),
                    'expected_fall': expected,
                    'requested_duration_s': duration,
                    'label_meaning': 'User-supplied activity label, not a detector prediction',
                    'local_config_snapshot': config.read_text() if config.exists() else None,
                    'markers': [],
                },
            }
            print(f'Recording "{label}" to {folder}', flush=True)
        return None

    def stop(self, reason='stopped by user'):
        with self.lock:
            return self._finish(reason)

    def mark(self, note=''):
        with self.lock:
            s = self.session
            if not s:
                return 'Not recording.'
            s['meta']['markers'].append(
                {
                    'host_time_utc': utc_now(),
                    'elapsed_s': round(time.monotonic() - s['started'], 3),
                    'device_t_ms': s['last_device_ms'],
                    'note': note.strip() or 'mark',
                }
            )
        return None

    def _finish(self, reason):
        s = self.session
        if not s:
            return 'Not recording.'
        self.session = None
        s['csv'].close()
        s['log'].close()
        meta = s['meta']
        meta.update(
            ended_utc=utc_now(),
            samples=s['rows'],
            fall_events=s['falls'],
            prior_fall_events=s['prior'],
            skipped_lines=s['rejected'],
            gaps_over_100ms=s['gaps'],
            reconnects=s['reconnects'],
            raw_counts_received=s['rows'] > 0,
            elapsed_s=round(time.monotonic() - s['started'], 3),
            stop_reason=reason,
        )
        (s['folder'] / 'session.json').write_text(json.dumps(meta, indent=2) + '\n')
        print(f'Saved {s["rows"]} samples, {s["falls"]} detected falls ({reason})', flush=True)
        return None

    # ---- stream handling (reader thread) ----
    def handle_bytes(self, chunk):
        with self.lock:
            if self.session:
                self.session['log'].write(chunk)

    def handle_line(self, line):
        line = line.strip()
        if not line or line.startswith('t_ms,'):
            return
        with self.lock:
            if line.startswith('#'):
                self.message = line.lstrip('# ')
                self.messages.append(line.lstrip('# '))

                return
            s = self.session
            try:
                row = parse_sample(line)
            except ValueError:
                if s:
                    s['rejected'] += 1
                return
            self.latest = row
            self.recent.append((int(row['t_ms']), float(row['accel_g']), float(row['gyro_dps'])))
            # The fall counter is in every row, so a lost fall=1 row cannot hide an event.
            event_id = int(row.get('event_id') or 0)
            if self.last_event_id is not None and event_id > self.last_event_id:
                self.detections.append((time.time(), 'Rules', 'FALL (impact, then still for 2 s)'))
                self.alerts.trigger('rules')
            self.last_event_id = event_id
            if self.mac_ai:
                self.mac_ai.feed(row)
            if not s:
                return
            segment, gap = s['timeline'].update(int(row['t_ms']))
            s['gaps'] += int(gap != '' and gap > 100)
            s['writer'].writerow(
                dict(
                    host_time_utc=utc_now(),
                    segment=segment,
                    gap_ms=gap,
                    activity_label=s['meta']['label'],
                    **row,
                )
            )
            s['rows'] += 1
            s['last_device_ms'] = int(row['t_ms'])
            new, prior = s['events'].observe(row, segment)
            s['falls'] += new
            s['prior'] += prior
            if new:
                s['csv'].flush()
            if s['duration'] and time.monotonic() - s['started'] >= s['duration']:
                self._finish('duration reached')

    def ai_result(self, fall, peak_g, tilt, still):
        with self.lock:
            self.detections.append(
                (
                    time.time(),
                    'AI',
                    f'{"FALL" if fall else "not a fall"} '
                    f'({peak_g:.1f} g, tilt change {tilt:.0f} deg, still {still * 100:.0f}%)',
                )
            )
        if fall:
            self.alerts.trigger('AI')

    def connection_lost(self):
        with self.lock:
            self.connected_host = None
            self.last_event_id = None
            if self.mac_ai:
                self.mac_ai.reset()
            if self.session:
                self.session['reconnects'] += 1

    def status(self):
        with self.lock:
            s = self.session
            rec = None
            if s:
                rec = {k: s[k] for k in ('rows', 'falls', 'gaps', 'reconnects')}
                rec.update(
                    label=s['meta']['label'],
                    elapsed=round(time.monotonic() - s['started'], 1),
                    duration=s['duration'],
                    markers=len(s['meta']['markers']),
                )
            latest = self.latest
            return {
                'connected': self.connected_host is not None,
                'host': self.connected_host,
                'message': self.message,
                'state': latest['state'] if latest else None,
                'accel_g': float(latest['accel_g']) if latest else None,
                'gyro_dps': float(latest['gyro_dps']) if latest else None,
                'recording': rec,
                'live': [list(p) for p in list(self.recent)[::3]],
                'messages': list(self.messages),
                'alert': self.alerts.status(),
                'detections': [
                    {'age': round(time.time() - t, 1), 'source': src, 'text': txt}
                    for t, src, txt in self.detections
                ],
                'history': self.history(),
            }

    def history(self, limit=15):
        items = []
        for path in sorted(self.output_dir.glob('*/session.json'), reverse=True)[:limit]:
            try:
                m = json.loads(path.read_text())
            except (OSError, ValueError):
                continue
            items.append(
                {
                    k: m.get(k)
                    for k in (
                        'started_utc',
                        'label',
                        'expected_fall',
                        'fall_events',
                        'samples',
                        'elapsed_s',
                        'gaps_over_100ms',
                        'reconnects',
                        'stop_reason',
                    )
                }
            )
            items[-1]['markers'] = len(m.get('markers', []))
        return items

    def _connect(self):
        if self.serial_port:
            try:
                return SerialLink(self.serial_port), f'USB {self.serial_port}'
            except Exception as exc:  # busy port, unplugged board, missing pyserial
                with self.lock:
                    self.message = (
                        f'Cannot open {self.serial_port}: {exc}. Close Arduino '
                        'Serial Monitor and check the USB cable.'
                    )
                return None, None
        host = self.host or find_host(candidate_hosts(self.local_ip), self.tcp_port)
        if host:
            try:
                sock = socket.create_connection((host, self.tcp_port), timeout=2)
            except OSError:
                return None, None
            sock.settimeout(0.5)
            if not self.host:
                self.searched = True
                self.host = host  # remember it; fall back to searching if it disappears
            return TcpLink(sock, self.token), host  # sends the token immediately
        if self.host and self.searched:
            self.host = None
        return None, None

    def run(self):
        while self.running:
            link, host = self._connect()
            if not link:
                if not self.serial_port:
                    with self.lock:
                        self.message = (
                            'ESP32 not found. Check its power and that the Mac '
                            'and ESP32 are on the same Wi-Fi network.'
                        )
                time.sleep(2)
                continue
            with self.lock:
                self.connected_host = host
                self.message = f'Connected to ESP32 at {host}'
            print(f'Connected to ESP32 at {host}', flush=True)
            buffer = b''
            last_valid = time.monotonic()
            try:
                while self.running:
                    chunk = link.read()
                    if chunk:
                        self.handle_bytes(chunk)
                        buffer += chunk
                        while b'\n' in buffer:
                            raw, buffer = buffer.split(b'\n', 1)
                            text = raw.decode('utf-8', errors='replace')
                            if text.strip():
                                last_valid = time.monotonic()  # data or status lines
                            self.handle_line(text)
                        if len(buffer) > 65536:
                            buffer = b''
                    if time.monotonic() - last_valid > NO_DATA_RECONNECT_S:
                        raise OSError(f'no data for {NO_DATA_RECONNECT_S} s')
                    self._check_duration()
            except Exception as exc:  # socket/serial errors, unplugged USB
                print(f'Connection lost ({exc}); reconnecting...', flush=True)
                with self.lock:
                    self.message = f'Connection lost ({exc}). Reconnecting...'
            finally:
                link.close()
            self.connection_lost()
            time.sleep(0.5)

    def _check_duration(self):
        with self.lock:
            s = self.session
            if s and s['duration'] and time.monotonic() - s['started'] >= s['duration']:
                self._finish('duration reached')


PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fall data collection</title>
<style>
 body{font:17px -apple-system,system-ui,sans-serif;max-width:640px;margin:0 auto;padding:16px;background:#111;color:#eee}
 h1{font-size:22px;margin:0 0 12px}
 label{display:block;margin:12px 0 4px;font-weight:600}
 input,textarea,select{width:100%;box-sizing:border-box;font:inherit;padding:10px;border-radius:8px;border:1px solid #555;background:#222;color:#eee}
 .row{display:flex;gap:8px;margin-top:16px}
 button{flex:1;font:inherit;font-weight:700;padding:18px;border:0;border-radius:10px;cursor:pointer}
 #rec{background:#d33;color:#fff} #stop{background:#555;color:#fff} #mark{background:#36c;color:#fff}
 button:disabled{opacity:.35;cursor:default}
 .card{background:#1c1c1c;border-radius:10px;padding:12px;margin-top:16px}
 .ok{color:#5d5} .bad{color:#f77} .muted{color:#999;font-size:14px}
 #banner{font-size:20px;font-weight:700}
 table{width:100%;border-collapse:collapse;font-size:14px} td,th{text-align:left;padding:4px;border-bottom:1px solid #333}
 canvas{width:100%;margin-top:8px;background:#161616;border-radius:6px}
 #msgs{margin-top:6px;font-family:ui-monospace,monospace;font-size:12px;white-space:pre-wrap}
 #ask{position:fixed;inset:0;background:rgba(150,0,0,.94);z-index:10;display:flex;align-items:center;justify-content:center}
 #ask[hidden]{display:none} .ask-box{max-width:560px;padding:24px;text-align:center}
 .ask-title{font-size:48px;font-weight:900;color:#fff} .ask-left{font-size:26px;color:#fff;margin:10px 0}
 .big-ok{background:#2e7d32;color:#fff;font-size:24px} .big-help{background:#111;color:#fff;font-size:24px}
 button.small{flex:none;padding:8px 12px;font-size:14px;background:#333;color:#eee}
 #alert{font-size:26px;font-weight:800;padding:14px;border-radius:10px;text-align:center}
 #alert.quiet{background:#1f2a1f;color:#7fd07f} #alert.fall{background:#c62828;color:#fff} #alert.watch{background:#5a4a10;color:#ffd666}
 .chips button{flex:none;padding:8px 10px;font-size:14px;font-weight:500;background:#333;color:#eee;margin:4px 4px 0 0}
</style></head><body>
<h1>Fall data collection</h1>
<div id="ask" hidden><div class="ask-box"><div class="ask-title">ARE YOU OK?</div>
<div id="ask-left" class="ask-left"></div>
<div class="row"><button id="ok-btn" class="big-ok">✅ I'm OK</button><button id="help-btn" class="big-help">🆘 I need help</button></div>
<div class="muted" id="ask-note">If nobody answers, your loved ones are messaged.</div></div></div>
<div class="card"><div id="alert" class="quiet">No fall detected</div><div id="dets" class="muted"></div>
<div class="row"><button id="test-btn" class="small">🔔 Test alarm</button></div>
<div id="alog" class="muted"></div></div>
<div class="card"><div id="conn">Connecting...</div><div id="live" class="muted"></div>
<canvas id="chart" height="140" aria-label="Live acceleration, last 10 seconds"></canvas>
<div class="muted">Blue: total acceleration (g), last 10 s. Dashed: 0.5 g free-fall and 2.5 g impact limits.</div>
<div id="msgs" class="muted"></div></div>

<label for="label">1. What motion are you doing?</label>
<input id="label" placeholder="e.g. fall_forward onto mattress" autocomplete="off">
<div class="chips" id="chips"></div>

<label for="expected">2. Is this a fall?</label>
<select id="expected"><option value="no">No - normal movement</option><option value="yes">Yes - a fall</option><option value="unsure" selected>Not sure / mixed</option></select>

<label for="notes">3. Notes (optional)</label>
<textarea id="notes" rows="2" placeholder="e.g. board on left wrist, fell onto bed"></textarea>

<label for="duration">4. Stop automatically after (seconds, 0 = only when I press Stop)</label>
<input id="duration" type="number" min="0" value="0">

<div class="row"><button id="rec">● Record</button><button id="stop" disabled>■ Stop</button></div>
<div class="row"><button id="mark" disabled>⚑ Mark moment (e.g. "fell now")</button></div>

<p class="muted">Falls: after landing, <b>stay completely still for 10 seconds</b> and let it stop by itself.</p>
<div class="card"><div id="banner">Not recording</div><div id="recinfo" class="muted"></div><div id="err" class="bad"></div></div>

<div class="card"><b>Recent recordings</b><table id="hist"></table></div>

<script>
const CHIPS = ['walking','sit_down_hard','lie_down','device_drop','fall_forward','fall_backward','fall_side','slow_collapse'];
const FALLS = ['fall_forward','fall_backward','fall_side','slow_collapse'];
const $ = id => document.getElementById(id);
for (const c of CHIPS) {
  const b = document.createElement('button'); b.textContent = c;
  b.onclick = () => {
    $('label').value = c;
    $('expected').value = FALLS.includes(c) ? 'yes' : 'no';
    $('duration').value = FALLS.includes(c) ? 20 : 15;  // falls: time to lie still afterwards
  };
  $('chips').appendChild(b);
}
async function call(path, body) {
  const r = await fetch(path, {method: body ? 'POST' : 'GET', credentials: 'same-origin',
    headers: {'Content-Type': 'application/json'}, body: body ? JSON.stringify(body) : undefined});
  return r.json();
}
async function act(path, body) {
  const r = await call(path, body); $('err').textContent = r.error || ''; refresh();
}
$('rec').onclick = () => act('/start', {label: $('label').value, notes: $('notes').value,
  expected: $('expected').value, duration: Number($('duration').value || 0)});
$('stop').onclick = () => act('/stop', {});
$('mark').onclick = () => act('/mark', {note: 'mark'});
$('ok-btn').onclick = () => act('/ok', {});
$('help-btn').onclick = () => act('/help', {});
$('test-btn').onclick = () => act('/test-alarm', {});
let audio = null;
function beep() {
  try {
    audio = audio || new AudioContext();
    const o = audio.createOscillator(), g = audio.createGain();
    o.type = 'square'; o.frequency.value = 880; g.gain.value = 0.2;
    o.connect(g); g.connect(audio.destination); o.start(); o.stop(audio.currentTime + 0.35);
  } catch (e) {}
}
function drawChart(points) {
  const c = $('chart'), dpr = devicePixelRatio || 1, W = c.clientWidth, H = 140;
  c.width = W * dpr; c.height = H * dpr;
  const g = c.getContext('2d'); g.scale(dpr, dpr); g.clearRect(0, 0, W, H);
  const YMAX = 4, y = v => H - Math.min(v, YMAX) / YMAX * H;
  g.setLineDash([4, 4]); g.strokeStyle = '#777'; g.lineWidth = 1;
  for (const v of [0.5, 2.5]) { g.beginPath(); g.moveTo(0, y(v)); g.lineTo(W, y(v)); g.stroke(); }
  g.setLineDash([]); g.fillStyle = '#999'; g.font = '11px sans-serif';
  g.fillText('0.5 g', 4, y(0.5) - 3); g.fillText('2.5 g', 4, y(2.5) - 3); g.fillText('4 g', 4, 11);
  if (points.length < 2) { g.fillText('No live data yet', W / 2 - 40, H / 2); return; }
  const t1 = points[points.length - 1][0], t0 = t1 - 10000, x = t => (t - t0) / 10000 * W;
  g.strokeStyle = '#3987e5'; g.lineWidth = 2; g.beginPath();
  points.forEach(([t, a], i) => i ? g.lineTo(x(t), y(a)) : g.moveTo(x(t), y(a))); g.stroke();
}
const esc = s => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
async function refresh() {
  let s; try { s = await call('/status'); } catch { $('conn').innerHTML = '<span class="bad">Collector not running</span>'; return; }
  $('conn').innerHTML = s.connected ? `<span class="ok">● ESP32 connected</span> <span class="muted">${esc(s.host)}</span>`
                                    : `<span class="bad">● ESP32 not connected</span><div class="muted">${esc(s.message)}</div>`;
  drawChart(s.live || []);
  const al2 = s.alert || {};
  $('ask').hidden = al2.state !== 'checking';
  if (al2.state === 'checking') {
    $('ask-left').textContent = `Answer within ${al2.seconds_left} s`;
    $('ask-note').textContent = al2.telegram ? 'A Telegram message was sent. If nobody answers, your loved ones are messaged.'
                                             : 'Telegram is not set up: only this page and the Mac alarm are active.';
    beep();
  }
  $('alog').innerHTML = (al2.log || []).map(l => `${esc(l.age)} s ago · ${esc(l.text)}`).join('<br>') +
    (al2.telegram ? '' : '<br>Telegram alerts: not set up (run tools/alerts.py setup)');
  const dets = s.detections || [], recent = dets.filter(d => d.age < 30);
  const fell = recent.some(d => d.text.startsWith('FALL'));
  const al = $('alert');
  if (fell) { al.className = 'fall'; al.textContent = '⚠ FALL DETECTED (' + recent.filter(d => d.text.startsWith('FALL')).map(d => d.source).join(' + ') + ')'; }
  else if (s.state && s.state !== 'NORMAL' && s.state !== 'COOLDOWN') { al.className = 'watch'; al.textContent = 'Checking: ' + s.state; }
  else { al.className = 'quiet'; al.textContent = s.state === 'COOLDOWN' ? 'Cooldown after a fall (30 s)' : 'No fall detected'; }
  $('dets').innerHTML = dets.slice().reverse().map(d => `${esc(Math.round(d.age))} s ago · <b>${esc(d.source)}</b>: ${esc(d.text)}`).join('<br>') || 'Detections will appear here.';
  $('msgs').textContent = (s.messages || []).slice(-4).join('\\n');
  $('live').textContent = s.state ? `Detector: ${s.state} | ${s.accel_g.toFixed(2)} g | ${s.gyro_dps.toFixed(0)} deg/s` : '';
  const r = s.recording;
  $('rec').disabled = !!r; $('stop').disabled = !r; $('mark').disabled = !r;
  if (r) {
    const left = r.duration ? ` / ${r.duration}s` : '';
    $('banner').innerHTML = `<span class="bad">● RECORDING</span> ${esc(r.label)} - ${r.elapsed.toFixed(0)}s${left}`;
    $('recinfo').textContent = `${r.rows} samples | ${r.falls} falls detected | ${r.markers} marks | ${r.gaps} gaps | ${r.reconnects} reconnects`;
  } else { $('banner').textContent = 'Not recording'; $('recinfo').textContent = ''; }
  $('hist').innerHTML = '<tr><th>Motion</th><th>Fall?</th><th>Detected</th><th>Secs</th><th>Gaps</th></tr>' +
    s.history.map(h => `<tr><td>${esc(h.label)}</td><td>${esc(h.expected_fall ?? '-')}</td><td>${esc(h.fall_events)}</td>` +
      `<td>${esc(Math.round(h.elapsed_s || 0))}</td><td>${esc(h.gaps_over_100ms)}</td></tr>`).join('');
}
refresh(); setInterval(refresh, 500);
</script></body></html>"""


SECURITY_HEADERS = {
    'Content-Security-Policy': "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "connect-src 'self'; img-src 'self' data:; base-uri 'none'; "
    "form-action 'none'; frame-ancestors 'none'",
    'X-Frame-Options': 'DENY',
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'no-referrer',
    'Cache-Control': 'no-store',
}


def make_handler(collector, key):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'collector'  # do not advertise the Python version
        sys_version = ''

        def log_message(self, *args):
            pass

        def _query_key(self):
            return parse_qs(urlparse(self.path).query).get('k', [''])[0]

        def _authorised(self):
            cookie = SimpleCookie(self.headers.get('Cookie', ''))
            given = cookie['k'].value if 'k' in cookie else self._query_key()
            return hmac.compare_digest(given.encode(), key.encode())

        def _send(self, code, body, kind='application/json', extra=()):
            data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header('Content-Type', kind)
            self.send_header('Content-Length', str(len(data)))
            for name, value in [*SECURITY_HEADERS.items(), *extra]:
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if not self._authorised():
                return self._send(403, 'Open the full link printed in the terminal.', 'text/plain')
            path = urlparse(self.path).path
            if self._query_key():
                # Move the key from the address bar (history, screenshots) into a cookie.
                return self._send(
                    303,
                    '',
                    'text/plain',
                    [
                        ('Location', path),
                        ('Set-Cookie', f'k={key}; HttpOnly; SameSite=Strict; Path=/'),
                    ],
                )
            if path == '/':
                return self._send(200, PAGE, 'text/html; charset=utf-8')
            if path == '/status':
                return self._send(200, collector.status())
            self._send(404, {'error': 'not found'})

        def do_POST(self):
            if not self._authorised():
                return self._send(403, {'error': 'wrong key'})
            try:
                length = min(int(self.headers.get('Content-Length', 0)), 10000)
                body = json.loads(self.rfile.read(length) or b'{}')
            except ValueError:
                return self._send(400, {'error': 'bad request'})
            path = urlparse(self.path).path
            try:
                if path == '/start':
                    error = collector.start(
                        str(body.get('label', '')),
                        str(body.get('notes', '')),
                        str(body.get('expected', 'unsure')),
                        float(body.get('duration') or 0),
                    )
                elif path == '/stop':
                    error = collector.stop()
                elif path == '/mark':
                    error = collector.mark(str(body.get('note', '')))
                elif path == '/ok':
                    collector.alerts.respond('ok', 'page')
                    error = None
                elif path == '/help':
                    collector.alerts.respond('help', 'page')
                    error = None
                elif path == '/test-alarm':
                    error = (
                        None
                        if collector.alerts.trigger('test button')
                        else 'A check is already running or just ended.'
                    )
                else:
                    return self._send(404, {'error': 'not found'})
            except (TypeError, ValueError, OSError) as exc:
                error = str(exc)
            self._send(200, {'error': error})

    return Handler


def alarm_loop(manager):
    """Escalate on timeout and sound the Mac's alarm while waiting for an answer."""
    sound = Path('/System/Library/Sounds/Sosumi.aiff')
    while True:
        manager.tick()
        if manager.status()['state'] == 'checking' and sound.exists():
            subprocess.run(['afplay', '-v', '2', str(sound)], check=False)
        else:
            time.sleep(0.5)


def current_ip():
    """The Mac's address on the current network."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('172.20.10.1', 9))
            return s.getsockname()[0]
    except OSError:
        return None


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--host', help="ESP32 IP; default searches the Mac's current network")
    parser.add_argument(
        '--serial',
        metavar='PORT',
        help='read over USB instead of Wi-Fi, e.g. /dev/cu.usbserial-110',
    )
    parser.add_argument('--tcp-port', type=int, default=8765)
    parser.add_argument(
        '--token',
        default=None,
        help='stream token; default: STREAM_TOKEN in fall_detection/secrets.h',
    )
    parser.add_argument('--web-port', type=int, default=8000)
    parser.add_argument('--output-dir', type=Path, default=Path('recordings'))
    parser.add_argument(
        '--phone', action='store_true', help='also allow a phone on the same Wi-Fi to open the page'
    )
    parser.add_argument('--no-browser', action='store_true')
    parser.add_argument('--key', help='reuse a link code instead of generating a new one')
    args = parser.parse_args()

    mac_ip = current_ip()
    collector = Collector(
        args.host,
        args.tcp_port,
        args.output_dir,
        local_ip=mac_ip,
        serial_port=args.serial,
        token=stream_token() if args.token is None else args.token,
    )
    try:
        collector.mac_ai = MacAi(collector.ai_result)
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f'AI on the Mac disabled (cannot build tools/ai_replay.cpp: {exc})')
    config = alerts.load_config()
    sender = alerts.Telegram(config['telegram_token']) if config.get('telegram_token') else None
    collector.alerts = alerts.AlertManager(config, sender)
    if sender:
        stop = threading.Event()
        threading.Thread(
            target=sender.poll, args=(collector.alerts.on_telegram, stop), daemon=True
        ).start()
    print(
        'Telegram alerts:',
        'on'
        if collector.alerts.telegram_ready
        else 'off (run tools/alerts.py setup); the page and Mac alarm still work',
    )
    threading.Thread(target=alarm_loop, args=(collector.alerts,), daemon=True).start()
    threading.Thread(target=collector.run, daemon=True).start()

    key = args.key or secrets.token_urlsafe(12)  # stops other devices on the network using the page
    bind = '0.0.0.0' if args.phone else '127.0.0.1'
    server = ThreadingHTTPServer((bind, args.web_port), make_handler(collector, key))
    local_url = f'http://127.0.0.1:{args.web_port}/?k={key}'
    print(f'\nOpen on this Mac:   {local_url}')
    if args.phone and mac_ip:
        print(f'Open on a phone:    http://{mac_ip}:{args.web_port}/?k={key}')
    print('Ctrl+C here stops the collector (an active recording is saved).\n', flush=True)
    if not args.no_browser:
        webbrowser.open(local_url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        collector.running = False
        collector.stop('collector closed')
        server.server_close()


if __name__ == '__main__':
    sys.exit(main())
