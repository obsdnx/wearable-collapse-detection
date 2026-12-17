#!/usr/bin/env python3
"""Local bridge for the Lovable dashboard (tools/debug_bridge.py).

Aggregates data from the heart-rate and fall-detection nodes and serves the
JSON API that the React frontend polls:

  GET  /api/status                   → BridgeStatus JSON (polled every 500 ms)
  GET  /api/recordings?sensor=heart  → list of past recordings
  GET  /api/recordings?sensor=fall   → list of past recordings
  POST /api/heart/start              → start a heart recording
  POST /api/heart/stop               → stop a heart recording
  POST /api/fall/start               → start a fall recording
  POST /api/fall/stop                → stop a fall recording
  POST /api/fall/mark                → mark a moment
  POST /api/alarm/test|ok|help       → alarm actions
  POST /api/tests                    → save test results

Frontend default URL: http://127.0.0.1:8771
Heart-rate page proxy: http://127.0.0.1:8770  (heart_rate_page.py)
Fall detector serial:  /dev/cu.usbserial-*    (460800 baud, fall_detection.ino)

Usage:
    .venv/bin/python tools/debug_bridge.py
    .venv/bin/python tools/debug_bridge.py --http-port 8771
"""

import argparse
import csv
import glob
import json
import re
import socket
import sys
import threading
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import URLError
from urllib.parse import parse_qs, urlparse
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tools'))
SERIAL_BAUD_FALL = 460800
FALL_TCP_PORT = 8765
FALL_LIVE_WINDOW_MS = 10_000
FALL_STALE_S = 5.0
HEART_PROXY = 'http://127.0.0.1:8770'

# ── helpers ──────────────────────────────────────────────────────────────────


def utc_now():
    return datetime.now(UTC).isoformat(timespec='milliseconds')


def _stream_token():
    """STREAM_TOKEN from fall_detection/secrets.h, or '' if absent."""
    try:
        from record_imu import stream_token

        return stream_token()
    except Exception:
        return ''


def _find_esp32(port: int, timeout: float = 2.0) -> str | None:
    """Scan the local subnet for an open TCP port (the ESP32 stream)."""
    local_ip = ''
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(('8.8.8.8', 80))
            local_ip = s.getsockname()[0]
    except Exception:
        return None
    prefix = '.'.join(local_ip.split('.')[:3])
    candidates = [f'{prefix}.{i}' for i in range(1, 255) if f'{prefix}.{i}' != local_ip]

    def try_host(h):
        try:
            socket.create_connection((h, port), timeout=timeout).close()
            return h
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=50) as pool:
        return next((h for h in pool.map(try_host, candidates) if h), None)


# ── heart-rate proxy ─────────────────────────────────────────────────────────


class HeartProxy:
    """Fetches http://127.0.0.1:8770/status and caches it."""

    def __init__(self):
        self._lock = threading.Lock()
        self._last: dict = {}
        self._ok = False
        self._t = 0.0
        threading.Thread(target=self._poll, daemon=True).start()

    def _poll(self):
        while True:
            try:
                with urlopen(f'{HEART_PROXY}/status', timeout=1) as r:
                    data = json.loads(r.read())
                with self._lock:
                    self._last = data
                    self._ok = True
                    self._t = time.time()
            except Exception:
                with self._lock:
                    self._ok = False
            time.sleep(0.4)

    def status(self) -> dict:
        with self._lock:
            d = dict(self._last)
            ok = self._ok
        fresh = time.time() - self._t < FALL_STALE_S
        h: dict = {
            'connected': ok,
            'streaming': ok and d.get('streaming', False) and fresh,
            'finger': d.get('finger'),
            'bpm': d.get('bpm'),
            'ir': d.get('ir'),
            'resets': d.get('resets', 0),
            'i2c_retries': None,
            'wave': d.get('wave', []),
        }
        rec = d.get('recording')
        if rec:
            h['recording'] = {
                'label': rec.get('label'),
                'elapsed': rec.get('elapsed'),
                'rows': rec.get('rows'),
            }
        return h

    def messages(self) -> list:
        with self._lock:
            return list(self._last.get('messages', []))

    def proxy_post(self, path: str, body: dict) -> dict:
        import urllib.request

        req = urllib.request.Request(
            f'{HEART_PROXY}{path}',
            data=json.dumps(body).encode(),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with urlopen(req, timeout=3) as r:
                return json.loads(r.read())
        except URLError as e:
            return {'error': f'Heart page not responding: {e}'}


# ── fall-detector serial reader ───────────────────────────────────────────────


class FallReader:
    """Reads fall_detection.ino CSV from the ESP32 serial port."""

    # CSV columns from fall_detection.ino CSV_HEADER
    COLS = [
        't_ms',
        'ax',
        'ay',
        'az',
        'gx',
        'gy',
        'gz',
        'accel_g',
        'gyro_dps',
        'state',
        'fall',
        'raw_ax',
        'raw_ay',
        'raw_az',
        'raw_gx',
        'raw_gy',
        'raw_gz',
        'event_id',
        'last_fall_ms',
        'still_ms',
        'cooldown_ms',
    ]

    def __init__(self, wifi_only: bool = False, fall_host: str | None = None):
        self._wifi_only = wifi_only
        self._fixed_host = fall_host  # never cleared; skips scan entirely
        self._last_wifi_host = fall_host
        self._lock = threading.Lock()
        self._connected = False
        self._live: deque = deque()  # [t_ms, accel_g, gyro_dps]
        self._last_state = 'Unknown'
        self._last_accel = None
        self._last_gyro = None
        self._last_rate = None
        self._detections: deque = deque(maxlen=5)  # {age, source, text}
        self._now_ms = 0
        self._messages: deque = deque(maxlen=8)
        self._last_sample_at = 0.0
        self._wifi_gaps = 0
        self._session: dict | None = None  # active recording session
        threading.Thread(target=self._reader, daemon=True).start()

    # ── recording control ─────────────────────────────────────────────────────

    CSV_HEADER = [
        'host_time_utc',
        'segment',
        'gap_ms',
        'activity_label',
        't_ms',
        'ax',
        'ay',
        'az',
        'gx',
        'gy',
        'gz',
        'accel_g',
        'gyro_dps',
        'state',
        'fall',
        'raw_ax',
        'raw_ay',
        'raw_az',
        'raw_gx',
        'raw_gy',
        'raw_gz',
        'event_id',
        'last_fall_ms',
        'still_ms',
        'cooldown_ms',
    ]

    def start_recording(
        self, label: str, notes: str = '', expected: str = 'unsure', duration: float = 0
    ) -> str | None:
        label = label.strip()
        if not label:
            return 'Type the motion first.'
        if expected not in ('yes', 'no', 'unsure'):
            expected = 'unsure'
        with self._lock:
            if self._session:
                return 'Already recording. Press Stop first.'
            safe = re.sub(r'[^a-zA-Z0-9_-]+', '_', label)[:60] or 'unlabelled'
            stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%S_%fZ')
            folder = ROOT / 'recordings' / f'fall_{stamp}_{safe}'
            folder.mkdir(parents=True, exist_ok=True)
            csv_fh = (folder / 'samples.csv').open('x', newline='')
            writer = csv.DictWriter(csv_fh, fieldnames=self.CSV_HEADER, extrasaction='ignore')
            writer.writeheader()
            self._session = {
                'folder': folder,
                'csv': csv_fh,
                'writer': writer,
                'started': time.monotonic(),
                'started_utc': utc_now(),
                'duration': duration,
                'label': label,
                'notes': notes.strip(),
                'expected': expected,
                'rows': 0,
                'falls': 0,
                'gaps': 0,
                'markers': [],
                'last_device_ms': None,
            }
        return None

    def stop_recording(self) -> str | None:
        with self._lock:
            return self._finish_recording('stopped by user')

    def mark_moment(self, note: str = '') -> str | None:
        with self._lock:
            if not self._session:
                return 'Not recording.'
            self._session['markers'].append(
                {
                    'host_time_utc': utc_now(),
                    'elapsed_s': round(time.monotonic() - self._session['started'], 3),
                    'device_t_ms': self._session['last_device_ms'],
                    'note': note.strip() or 'mark',
                }
            )
        return None

    def _finish_recording(self, reason: str) -> str | None:
        s = self._session
        if not s:
            return 'Not recording.'
        self._session = None
        s['csv'].close()
        elapsed = round(time.monotonic() - s['started'], 3)
        meta = {
            'started_utc': s['started_utc'],
            'label': s['label'],
            'notes': s['notes'],
            'expected': s['expected'],
            'requested_duration_s': s['duration'],
            'samples': s['rows'],
            'fall_events': s['falls'],
            'gaps_over_100ms': s['gaps'],
            'elapsed_s': elapsed,
            'markers': s['markers'],
            'stop_reason': reason,
            'ended_utc': utc_now(),
        }
        (s['folder'] / 'session.json').write_text(json.dumps(meta, indent=2) + '\n')
        return None

    def _reader(self):
        while True:
            ports = [] if self._wifi_only else sorted(glob.glob('/dev/cu.usbserial-*'))
            if ports:
                self._reader_serial(ports[0])
            else:
                self._reader_wifi()

    def _reader_serial(self, port: str):
        import serial

        try:
            with serial.Serial(port, SERIAL_BAUD_FALL, timeout=1) as s:
                with self._lock:
                    self._connected = True
                    self._messages.append(f'Fall detector: connected to {port}')
                buf = b''
                while True:
                    buf += s.read(4096)
                    *lines, buf = buf.split(b'\n')
                    for raw in lines:
                        self._handle(raw.decode(errors='replace').strip())
        except Exception as e:
            with self._lock:
                self._connected = False
                self._messages.append(f'Fall detector disconnected: {e.__class__.__name__}')
            time.sleep(1)

    def _reader_wifi(self):
        # Fixed host skips scan entirely; otherwise use last known or scan.
        host = self._fixed_host or self._last_wifi_host
        if not host:
            with self._lock:
                self._messages.append('No serial port; scanning for ESP32 on Wi-Fi…')
            host = _find_esp32(FALL_TCP_PORT)
            if not host:
                with self._lock:
                    self._messages.append('ESP32 not found on Wi-Fi; retrying in 5 s')
                time.sleep(5)
                return
        token = _stream_token()
        sock = None
        try:
            sock = socket.create_connection((host, FALL_TCP_PORT), timeout=5)
            time.sleep(0.1)  # give ESP32 a moment to be ready for the token
            if token:
                sock.sendall(token.encode() + b'\n')
            sock.settimeout(1)
            self._last_wifi_host = host
            with self._lock:
                self._connected = True
                self._messages.append(
                    f'Fall detector: connected via Wi-Fi ({host}:{FALL_TCP_PORT})'
                )
            buf = b''
            while True:
                # Switch back to serial if a port appears (unless wifi-only mode)
                if not self._wifi_only and glob.glob('/dev/cu.usbserial-*'):
                    break
                try:
                    chunk = sock.recv(4096)
                except TimeoutError:
                    continue  # no data yet, keep waiting
                if not chunk:
                    # ESP32 closed the connection — reconnect immediately
                    raise OSError('ESP32 closed the stream')
                buf += chunk
                *lines, buf = buf.split(b'\n')
                for raw in lines:
                    self._handle(raw.decode(errors='replace').strip())
        except Exception as e:
            if not self._fixed_host:
                self._last_wifi_host = None  # force re-scan; not needed if host is fixed
            with self._lock:
                self._connected = False
                self._messages.append(f'Wi-Fi disconnected ({e.__class__.__name__}); reconnecting…')
            time.sleep(1)
        finally:
            if sock:
                try:
                    sock.close()
                except Exception:
                    pass

    def _handle(self, line: str):
        if not line or line.startswith('t_ms'):
            return
        with self._lock:
            if line.startswith('#'):
                self._messages.append(line.lstrip('# ').strip())
                if 'gap' in line.lower():
                    self._wifi_gaps += 1
                return
            parts = line.split(',')
            if len(parts) < 11:
                return
            try:
                vals = {k: parts[i] for i, k in enumerate(self.COLS) if i < len(parts)}
                t_ms = int(vals['t_ms'])
                accel_g = float(vals['accel_g'])
                gyro_dps = float(vals['gyro_dps'])
                state = vals.get('state', '')
                fall = vals.get('fall', '0') == '1'
            except (ValueError, KeyError):
                return
            self._last_sample_at = time.time()
            self._now_ms = t_ms
            if self._live and t_ms <= self._live[-1][0]:
                self._live.clear()  # device clock went backwards: the ESP32 rebooted
            self._live.append([t_ms, round(accel_g, 3), round(gyro_dps, 1)])
            cutoff = t_ms - FALL_LIVE_WINDOW_MS
            while self._live and self._live[0][0] < cutoff:
                self._live.popleft()
            span_ms = self._live[-1][0] - self._live[0][0]
            if len(self._live) > 1 and span_ms > 0:
                self._last_rate = round((len(self._live) - 1) * 1000 / span_ms, 1)
            self._last_state = state
            self._last_accel = round(accel_g, 3)
            self._last_gyro = round(gyro_dps, 1)
            if fall:
                self._detections.append(
                    {'age': 0, 'source': 'rule', 'text': f'FALL detected: {state}'}
                )
            # ── write CSV row if recording ────────────────────────────────────
            if self._session:
                s = self._session
                prev_ms = s['last_device_ms']
                gap_ms = (t_ms - prev_ms) if prev_ms is not None else None
                if gap_ms is not None and gap_ms > 100:
                    s['gaps'] += 1
                s['last_device_ms'] = t_ms
                row = {k: vals.get(k, '') for k in self.COLS}
                row['host_time_utc'] = utc_now()
                row['segment'] = 0
                row['gap_ms'] = '' if gap_ms is None else round(gap_ms, 1)
                row['activity_label'] = s['label']
                s['writer'].writerow(row)
                s['rows'] += 1
                if fall:
                    s['falls'] += 1
                dur = s['duration']
                if dur > 0 and time.monotonic() - s['started'] >= dur:
                    self._finish_recording('duration reached')

    def status(self) -> dict:
        with self._lock:
            fresh = time.time() - self._last_sample_at < FALL_STALE_S
            dets = list(reversed(self._detections))
            rec = None
            if self._session:
                s = self._session
                rec = {
                    'label': s['label'],
                    'elapsed': round(time.monotonic() - s['started'], 1),
                    'rows': s['rows'],
                    'falls': s['falls'],
                    'gaps': s['gaps'],
                    'markers': len(s['markers']),
                }
            return {
                'connected': self._connected and fresh,
                'state': self._last_state if fresh else 'NOT STREAMING',
                'accel_g': self._last_accel,
                'gyro_dps': self._last_gyro,
                'sample_rate_hz': self._last_rate,
                'wifi_gaps': self._wifi_gaps,
                'live': list(self._live),
                'recording': rec,
                'detections': dets,
            }

    def messages(self) -> list:
        with self._lock:
            return list(self._messages)


# ── recordings list ───────────────────────────────────────────────────────────


def list_recordings(sensor: str) -> list:
    recs = []
    for p in sorted(
        Path(ROOT / 'recordings').glob(
            'hr_*/session.json' if sensor == 'heart' else 'fall_*/session.json'
        ),
        reverse=True,
    )[:20]:
        try:
            m = json.loads(p.read_text())
        except Exception:
            continue
        recs.append(
            {
                'id': p.parent.name,
                'file': str(p.parent),
                'start': m.get('started_utc'),
                'label': m.get('label'),
                'notes': m.get('notes'),
                'elapsed': m.get('elapsed_s'),
                'samples': m.get('samples'),
                'median_bpm': m.get('median_bpm'),
                'resets': m.get('sensor_resets', 0),
                'expected': m.get('expected'),
            }
        )
    return recs


# ── nodes + edges ─────────────────────────────────────────────────────────────


def build_nodes(
    heart_ok: bool, fall_ok: bool, heart_msgs: list, fall_msgs: list, fusion=None
) -> dict:
    def ns(ok):
        return 'ok' if ok else 'error'

    nodes = {
        'xiao': {
            'status': ns(heart_ok),
            'cause': None if heart_ok else 'ESP32 not responding on USB',
            'fix': []
            if heart_ok
            else ['Plug the ESP32 into USB', 'Check heart_rate_page.py is running'],
            'metrics': {'port': '/dev/cu.usbserial-*', 'baud': 115200},
            'messages': heart_msgs[-3:],
        },
        'max30102': {
            'status': ns(heart_ok),
            'cause': None if heart_ok else 'Sensor not detected on I²C',
            'fix': [] if heart_ok else ['Check SDA→D10, SCL→D9', 'Check 3V3 and GND'],
            'metrics': {'address': '0x57'},
            'messages': [],
        },
        'hr_page': {
            'status': ns(heart_ok),
            'cause': None if heart_ok else 'heart_rate_page.py not running',
            'fix': [] if heart_ok else ['.venv/bin/python tools/heart_rate_page.py'],
            'metrics': {'port': 8770},
            'messages': [],
        },
        'esp32': {
            'status': ns(fall_ok),
            'cause': None if fall_ok else 'ESP32 not streaming (USB or Wi-Fi)',
            'fix': []
            if fall_ok
            else [
                'Check USB /dev/cu.usbserial-* or Wi-Fi connection',
                'Flash fall_detection.ino if needed',
            ],
            'metrics': {'baud': 460800},
            'messages': fall_msgs[-3:],
        },
        'imu': {
            'status': ns(fall_ok),
            'cause': None if fall_ok else 'No IMU data',
            'fix': [],
            'metrics': {},
            'messages': [],
        },
        'mac_page': {
            'status': 'ok',
            'cause': None,
            'fix': [],
            'metrics': {'port': 8771},
            'messages': [],
        },
        'wifi': {
            'status': 'ok' if fall_ok else 'unknown',
            'cause': None,
            'fix': [],
            'metrics': {},
            'messages': [],
        },
        'alarm': {
            'status': 'ok' if fusion else 'not_built',
            'cause': None if fusion else 'Fusion controller not running',
            'fix': [] if fusion else ['.venv/bin/python tools/debug_bridge.py'],
            'metrics': {},
            'messages': [],
        },
        'telegram': {
            'status': (
                'ok'
                if (fusion and fusion.telegram_configured())
                else 'error'
                if fusion
                else 'not_built'
            ),
            'cause': (
                None
                if (fusion and fusion.telegram_configured())
                else 'Telegram not configured'
                if fusion
                else 'Fusion controller not running'
            ),
            'fix': (
                []
                if (fusion and fusion.telegram_configured())
                else ['.venv/bin/python tools/alerts.py setup']
                if fusion
                else []
            ),
            'metrics': {},
            'messages': [],
        },
    }
    return nodes


def build_edges(heart_ok: bool, fall_ok: bool) -> dict:
    def es(ok):
        return 'ok' if ok else 'error'

    return {
        'imu-esp32': {'status': es(fall_ok), 'label': 'I²C'},
        'esp32-wifi': {'status': es(fall_ok), 'label': 'serial'},
        'wifi-mac_page': {'status': 'ok', 'label': 'bridge'},
        'max30102-xiao': {'status': es(heart_ok), 'label': 'I²C'},
        'xiao-hr_page': {'status': es(heart_ok), 'label': 'USB'},
        'hr_page-mac_page': {'status': es(heart_ok), 'label': 'HTTP'},
        'mac_page-alarm': {'status': 'unknown', 'label': ''},
        'alarm-telegram': {'status': 'unknown', 'label': ''},
    }


# ── dashboard HTML ────────────────────────────────────────────────────────────

DASHBOARD_PAGE = """<!doctype html><html><head><meta charset="utf-8">
<title>Sensor dashboard</title>
<meta name="viewport" content="width=device-width,initial-scale=1">
<style>
*{box-sizing:border-box}
body{font-family:-apple-system,system-ui,sans-serif;margin:0;background:#f0f2f5;color:#1d2433}
h1{font-size:18px;font-weight:700;margin:0}
header{background:#1d2433;color:#fff;padding:14px 20px;display:flex;align-items:center;gap:12px}
.ts{font-size:12px;opacity:.6;margin-left:auto}
main{max-width:1100px;margin:0 auto;padding:16px;display:grid;grid-template-columns:1fr 1fr;gap:16px}
@media(max-width:700px){main{grid-template-columns:1fr}}
.card{background:#fff;border-radius:10px;padding:16px;box-shadow:0 1px 4px rgba(0,0,0,.08)}
.card h2{font-size:14px;font-weight:600;margin:0 0 12px;color:#444;text-transform:uppercase;letter-spacing:.04em}
.big{font-size:48px;font-weight:700;line-height:1}
.small{font-size:13px;color:#667}
.pill{display:inline-block;padding:3px 10px;border-radius:12px;font-size:12px;font-weight:600}
.ok{background:#d4edda;color:#155724}.warn{background:#fff3cd;color:#856404}.bad{background:#f8d7da;color:#721c24}
canvas{width:100%;height:120px;display:block}
.nodes{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
.node{padding:5px 10px;border-radius:8px;font-size:12px;font-weight:600;border:2px solid transparent}
.node.ok{background:#d4edda;border-color:#c3e6cb;color:#155724}
.node.error{background:#f8d7da;border-color:#f5c6cb;color:#721c24}
.node.unknown{background:#e2e3e5;border-color:#d6d8db;color:#383d41}
.log{font-size:12px;font-family:monospace;color:#445;line-height:1.6;max-height:120px;overflow-y:auto}
.full{grid-column:1/-1}
</style></head><body>
<header><h1>Sensor dashboard</h1><span id="ts" class="ts">--</span></header>
<main>
  <div class="card">
    <h2>Heart rate</h2>
    <div class="big" id="bpm">--</div>
    <div class="small">bpm &nbsp; <span id="hr-status" class="pill warn">--</span></div>
    <canvas id="wave" height="120"></canvas>
  </div>
  <div class="card">
    <h2>Fall detector</h2>
    <div class="big" id="accel">--</div>
    <div class="small">accel g &nbsp; <span id="fall-status" class="pill warn">--</span></div>
    <div style="margin-top:8px;font-size:13px" id="fall-state">--</div>
  </div>
  <div class="card full">
    <h2>System nodes</h2>
    <div class="nodes" id="nodes"></div>
  </div>
  <div class="card full">
    <h2>Recent events</h2>
    <div class="log" id="log"></div>
  </div>
</main>
<script>
function pill(el, cls, txt){el.className='pill '+cls;el.textContent=txt}
function drawWave(w){
  const c=document.getElementById('wave');
  const g=c.getContext('2d');
  c.width=c.offsetWidth; c.height=120;
  g.clearRect(0,0,c.width,c.height);
  if(!w||!w.length)return;
  const m=Math.max(...w.map(Math.abs))||1;
  g.strokeStyle='#c0392b';g.lineWidth=2;g.beginPath();
  w.forEach((v,i)=>{
    const x=i/(w.length-1)*c.width, y=c.height/2-v/m*c.height*.42;
    i?g.lineTo(x,y):g.moveTo(x,y);
  });
  g.stroke();
}
async function tick(){
  try{
    const s=await(await fetch('/api/status')).json();
    document.getElementById('ts').textContent=new Date(s.time).toLocaleTimeString();
    // heart
    const h=s.heart;
    document.getElementById('bpm').textContent=h.bpm??'--';
    const hpill=document.getElementById('hr-status');
    if(!h.connected) pill(hpill,'bad','Disconnected');
    else if(!h.streaming) pill(hpill,'bad','No data');
    else if(!h.finger) pill(hpill,'warn','No finger');
    else if(h.bpm==null) pill(hpill,'warn','Finding pulse…');
    else pill(hpill,'ok','Pulse found');
    drawWave(h.wave);
    // fall
    const f=s.fall;
    document.getElementById('accel').textContent=f.accel_g!=null?f.accel_g.toFixed(2):'--';
    const fpill=document.getElementById('fall-status');
    pill(fpill, f.connected?'ok':'bad', f.connected?'Connected':'Disconnected');
    document.getElementById('fall-state').textContent='State: '+(f.state||'--');
    // nodes
    const nd=document.getElementById('nodes');
    nd.innerHTML='';
    Object.entries(s.nodes||{}).forEach(([k,v])=>{
      const d=document.createElement('div');
      d.className='node '+(v.status||'unknown');
      d.textContent=k.replace(/_/g,' ')+(v.cause?' — '+v.cause:'');
      d.title=(v.fix||[]).join('; ')||v.cause||'';
      nd.appendChild(d);
    });
    // log
    const lg=document.getElementById('log');
    const entries=(s.alarm?.log||[]).map(e=>`${e.text}`);
    lg.textContent=entries.length?entries.join('\\n'):'No events yet.';
  }catch(e){console.warn(e)}
}
setInterval(tick,500);tick();
</script></body></html>"""


# ── HTTP handler ──────────────────────────────────────────────────────────────

CORS = {
    'Access-Control-Allow-Origin': '*',
    'Access-Control-Allow-Methods': 'GET, POST, OPTIONS',
    'Access-Control-Allow-Headers': 'Content-Type, X-Bridge-Key',
}


def make_handler(heart: HeartProxy, fall: FallReader, fusion=None):
    class Handler(BaseHTTPRequestHandler):
        server_version = 'debug-bridge'
        sys_version = ''

        def _send(self, code: int, body, ctype='application/json'):
            data = json.dumps(body) if not isinstance(body, (bytes, str)) else body
            if isinstance(data, str):
                data = data.encode()
            self.send_response(code)
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(data)))
            for k, v in CORS.items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def _read_body(self) -> dict:
            length = min(int(self.headers.get('Content-Length') or 0), 65536)
            try:
                return json.loads(self.rfile.read(length) or b'{}')
            except Exception:
                return {}

        def do_OPTIONS(self):
            self.send_response(204)
            for k, v in CORS.items():
                self.send_header(k, v)
            self.end_headers()

        def do_GET(self):
            parsed = urlparse(self.path)
            path = parsed.path.rstrip('/')

            if path == '':
                return self._send(200, DASHBOARD_PAGE.encode(), 'text/html; charset=utf-8')

            if path == '/api/status':
                hs = heart.status()
                fs = fall.status()
                heart_ok = bool(hs.get('connected') and hs.get('streaming'))
                fall_ok = bool(fs.get('connected'))
                alarm = (
                    fusion.alarm_status()
                    if fusion
                    else {'state': 'IDLE', 'seconds_left': None, 'telegram': False, 'log': []}
                )
                body = {
                    'time': utc_now(),
                    'mock': False,
                    'heart': hs,
                    'fall': fs,
                    'nodes': build_nodes(
                        heart_ok, fall_ok, heart.messages(), fall.messages(), fusion
                    ),
                    'edges': build_edges(heart_ok, fall_ok),
                    'alarm': alarm,
                }
                return self._send(200, body)

            if path == '/api/recordings':
                sensor = parse_qs(parsed.query).get('sensor', ['fall'])[0]
                return self._send(200, list_recordings(sensor))

            self._send(404, {'error': 'not found'})

        def do_POST(self):
            path = self.path.rstrip('/')
            body = self._read_body()

            if path == '/api/heart/start':
                result = heart.proxy_post('/start', body)
                return self._send(200, result)

            if path == '/api/heart/stop':
                result = heart.proxy_post('/stop', {})
                return self._send(200, result)

            if path == '/api/fall/start':
                err = fall.start_recording(
                    body.get('label', ''),
                    body.get('notes', ''),
                    body.get('expected', 'unsure'),
                    float(body.get('duration') or 0),
                )
                return self._send(200, {'error': err})

            if path == '/api/fall/stop':
                return self._send(200, {'error': fall.stop_recording()})

            if path == '/api/fall/mark':
                return self._send(200, {'error': fall.mark_moment(body.get('note', ''))})

            if path == '/api/alarm/telegram-test':
                if not fusion:
                    return self._send(200, {'error': 'Fusion controller not running'})
                err = fusion.send_test_message()
                return self._send(200, {'error': err})

            if path == '/api/alarm/test':
                if fusion:
                    fusion.mgr.trigger('dashboard test button')
                return self._send(200, {'error': None})

            if path == '/api/alarm/ok':
                if fusion:
                    fusion.respond('ok')
                return self._send(200, {'error': None})

            if path == '/api/alarm/help':
                if fusion:
                    fusion.respond('help')
                return self._send(200, {'error': None})

            if path == '/api/tests':
                # Save test results as JSON
                out = ROOT / 'recordings' / 'tests'
                out.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')
                (out / f'test_{stamp}.json').write_text(json.dumps(body, indent=2) + '\n')
                return self._send(200, {'error': None})

            self._send(404, {'error': 'not found'})

        def log_message(self, *_):
            pass

    return Handler


# ── main ──────────────────────────────────────────────────────────────────────


def main():
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument('--http-port', type=int, default=8771)
    p.add_argument(
        '--no-fusion',
        action='store_true',
        help='disable the fusion controller (no Telegram alerts)',
    )
    p.add_argument(
        '--wifi-only', action='store_true', help='skip USB serial scan and always connect via Wi-Fi'
    )
    p.add_argument(
        '--fall-host', default=None, help='ESP32 IP address; skips Wi-Fi scan (e.g. 192.168.1.108)'
    )
    p.add_argument('--still-g', type=float, default=0.15)
    p.add_argument('--still-s', type=float, default=10.0)
    p.add_argument('--bpm-low', type=float, default=50.0)
    p.add_argument('--bpm-high', type=float, default=150.0)
    p.add_argument('--hr-missing-s', type=float, default=20.0)
    p.add_argument('--hr-low-s', type=float, default=60.0)
    p.add_argument('--fall-timeout-s', type=float, default=30.0)
    args = p.parse_args()

    heart = HeartProxy()
    fall_reader = FallReader(
        wifi_only=args.wifi_only or bool(args.fall_host), fall_host=args.fall_host
    )

    # Build a combined status dict for the fusion controller (avoids HTTP round-trip)
    def current_status():
        hs = heart.status()
        fs = fall_reader.status()
        return {'heart': hs, 'fall': fs}

    fusion = None
    if not args.no_fusion:
        try:
            import alerts as alerts_mod
            from fusion_controller import FusionController

            cfg = alerts_mod.load_config()
            sender = None
            mgr_ref: list = []
            if cfg.get('telegram_token'):
                sender = alerts_mod.Telegram(cfg['telegram_token'])

                def on_reply(chat_id, answer):
                    if mgr_ref:
                        mgr_ref[0].on_telegram(chat_id, answer)

                stop = threading.Event()
                threading.Thread(target=sender.poll, args=(on_reply, stop), daemon=True).start()
            mgr = alerts_mod.AlertManager(cfg, sender)
            if cfg.get('telegram_token'):
                mgr_ref.append(mgr)
            fusion = FusionController(args, mgr, status_fn=current_status)
            threading.Thread(target=fusion.run, daemon=True).start()
            print('Fusion controller: active (Telegram alerts enabled)', flush=True)
        except Exception as e:
            print(f'Fusion controller could not start ({e}); continuing without it.', flush=True)

    server = ThreadingHTTPServer(
        ('127.0.0.1', args.http_port), make_handler(heart, fall_reader, fusion)
    )
    print(f'Debug bridge running at http://127.0.0.1:{args.http_port}', flush=True)
    print('Heart-rate page:  http://127.0.0.1:8770  (must be running separately)', flush=True)
    print('Fall detector:    /dev/cu.usbserial-*  (fall_detection.ino, 460800 baud)', flush=True)
    print('Ctrl+C to stop.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == '__main__':
    main()
