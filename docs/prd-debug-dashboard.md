# PRD: System debug dashboard

Front end to build in Lovable. Back end: a small local "debug bridge" in this repository
(section 7) that the dashboard reads.

## 1. Summary

A single-page web dashboard that draws the system architecture as a live diagram. Each
box (sensor, board, network, Mac page, alarm, Telegram, dataset) shows whether it is
working right now, why not if it isn't, and what to do. It replaces reading serial logs
to find which part of the chain is broken.

## 2. Problem

The system is a chain: IMU → ESP32 → Wi-Fi → Mac recording page → alarm → Telegram, plus a
second chain MAX30102 → XIAO → heart-rate page. When something fails (sensor not found,
Wi-Fi password wrong, sensor resetting from a power dip, page not running), the evidence
is spread over two serial logs and two web pages. Debugging takes long, and the user
(who prefers clear, literal, short information) has to know where to look.

## 3. Users

| User | Need |
| --- | --- |
| Developer/student (primary) | See at a glance which link is broken and the exact next step |
| Examiner watching the demo video | Understand the architecture and see it working live |

## 4. Goals and non-goals

Goals:
1. Show every component's state within 1 s of it changing.
2. For every non-OK state, show a plain-language cause and one concrete fix.
3. Show the live data that proves each link works (sample rate, last message, bpm).
4. Work with mock data when no hardware is connected (for building and for the video).

Non-goals:
- No control of the devices (read-only; no start/stop recording, no alarm buttons).
- No accounts, no cloud storage, no health data leaving the computer.
- Not a replacement for the recording page (tools/collect.py) or heart-rate page.

## 5. Screens and layout

One page, desktop first (1280 px wide), usable on a laptop screen without scrolling the
diagram. Light theme. Font: system sans-serif.

### 5.1 Header bar
- Title "Collapse detector: system debug".
- Overall status pill: "All working" (green) / "N problems" (red) / "Mock data" (grey).
- "Data source" switch: Live / Mock. Live reads the bridge URL (default
  `http://127.0.0.1:8771/api/debug`, editable in a settings popover, saved in
  localStorage). Mock cycles through the scenarios in section 8.
- Last update time ("updated 0.4 s ago"); turns red if older than 3 s with text
  "Bridge not responding: is tools/debug_bridge.py running?".

### 5.2 Architecture diagram (main area)
Three horizontal rows of node cards connected by arrows, matching
`docs/figures/0_architecture.png`:

Row 1, collapse detection: `imu` → `esp32` → `wifi` → `mac_page` → `alarm` → `telegram`
Row 2, heart rate: `max30102` → `xiao` → `hr_page`
Row 3, offline data: `sisfall`, `d1namo`, `analysis` (static info cards, no live status)

Node card:
- Title (e.g. "ESP32 at the waist"), one-line role ("rules + AI tree, works offline").
- Status dot and word: OK (green), Warning (amber), Error (red), Unknown (grey),
  Not built (dashed grey border).
- Up to 3 key metrics (see section 6), e.g. "100.9 Hz", "up 1,510 s", "-58 dBm".
- Cards in Error get a red border and a short cause line, e.g. "Sensor not found".

Arrow (edge):
- Label: protocol and port, e.g. "I²C", "TCP :8765 (token)", "HTTPS".
- Colour: green if data flowed through it in the last 2 s, grey if idle, red if broken.
- Animated dots moving along green arrows (data flowing). Respect prefers-reduced-motion.

### 5.3 Detail panel (right side, 360 px)
Opens when a card is clicked:
- Status, cause and **"What to do"** as a numbered list (from the bridge, not hard-coded).
- All metrics for that node.
- Last 8 device messages for that node (monospace).
- For `esp32`: small live chart of acceleration magnitude (g), last 10 s.
- For `hr_page`: live pulse waveform (last 8 s) and big bpm number.
- For `alarm`: state (idle / checking with countdown / ok / escalated) and its log.

### 5.4 Event timeline (bottom strip)
Horizontal list of the last 20 events, newest left: detections (Rules FALL, AI FALL /
not a fall), alarm changes, Wi-Fi connect/disconnect, sensor resets. Each item: time,
icon, one line. Clicking an event highlights the related node.

## 6. Nodes, states and metrics

| id | Title | States the bridge can report | Metrics shown |
| --- | --- | --- | --- |
| `imu` | IMU (LSM6DSOX) | ok, error ("not found") | model, range |
| `esp32` | ESP32 at the waist | ok, warning (brownout reset), error (no data) | uptime s, sample rate Hz, last reset reason |
| `wifi` | Home Wi-Fi link | ok, warning (gaps/reconnects), error (not connected + reason) | host IP, reconnects, gaps > 100 ms |
| `mac_page` | Recording page | ok, error (not running) | recording label/elapsed, rows |
| `alarm` | "Are you OK?" alarm | ok (idle), warning (checking), error (escalated) | state, seconds left |
| `telegram` | Telegram | ok (configured), warning (not configured), error (last send failed) | configured yes/no |
| `max30102` | Pulse sensor | ok, warning (no finger), error (resetting / not found) | resets, finger, IR level |
| `xiao` | XIAO ESP32C3 | ok, error (no data) | connected via USB/Wi-Fi, I2C retries |
| `hr_page` | Heart-rate page | ok, error (not running) | bpm, recording |
| `sisfall`, `d1namo`, `analysis` | Datasets / analysis | static | counts from section 8 mock |

The dashboard must not invent causes: it displays `cause` and `fix` strings from the
bridge. If a field is missing, show "Unknown" in grey.

## 7. Data contract (debug bridge)

`GET {bridgeUrl}` every 500 ms, JSON. All fields optional except `time` and `nodes`.

```json
{
  "time": "2026-12-16T03:10:22.481Z",
  "mock": false,
  "nodes": {
    "esp32": {
      "status": "ok",
      "cause": null,
      "fix": [],
      "metrics": {"uptime_s": 1510, "sample_rate_hz": 100.9, "last_reset": "power on"},
      "messages": ["status: up 1510 s, sensor LSM6DSOX, Wi-Fi connected, last reset: power on"]
    },
    "max30102": {
      "status": "error",
      "cause": "Sensor resets itself when it starts sampling (151 times)",
      "fix": ["Check VIN and GND solder joints", "Measure 3.2-3.4 V between VIN and GND"],
      "metrics": {"resets": 151, "finger": false, "ir": null},
      "messages": ["Sensor reset itself (151 so far): power dip; check VIN/GND solder joints"]
    }
  },
  "edges": {
    "imu-esp32": {"status": "ok", "label": "I²C"},
    "esp32-wifi": {"status": "ok", "label": "TCP :8765 (token)"},
    "max30102-xiao": {"status": "error", "label": "I²C"}
  },
  "live": {
    "accel_g": [[1739000000000, 1.01], [1739000000020, 0.99]],
    "pulse": [0.0, 12.5, 30.1],
    "bpm": null
  },
  "alarm": {"state": "idle", "seconds_left": null, "log": [{"age": 120, "text": "Wearer is OK (Telegram)"}]},
  "events": [{"time": "2026-12-16T03:09:58Z", "node": "esp32", "kind": "detection", "text": "AI: not a fall (2.1 g)"}]
}
```

`status` is one of `ok | warning | error | unknown | not_built`.

Bridge requirements (implemented in this repo as `tools/debug_bridge.py`, not in Lovable):
- Listens on 127.0.0.1 only; read-only GET; no Wi-Fi password, stream token, page key or
  Telegram token ever appears in the JSON.
- Reads the existing local pages' status and the device messages.
- CORS: `Access-Control-Allow-Origin` set to the dashboard's origin (configurable),
  plus `Access-Control-Allow-Private-Network: true` so an HTTPS page may call localhost.

## 8. Mock scenarios (built into the front end)

Mock mode cycles every 8 s through these, so every state can be designed and filmed:
1. **All working**: every node ok, data flowing, bpm 72.
2. **Fall detected**: `esp32` event "Rules FALL", `alarm` checking with 30 s countdown.
3. **Wi-Fi down**: `wifi` error "Wrong password (code 15)", fix "Check secrets.h".
4. **Pulse sensor resetting**: `max30102` error with resets counting up.
5. **Page not running**: `mac_page` error "Recording page not running", fix
   "Run: .venv/bin/python tools/collect.py --phone".

Static dataset cards: SisFall "38 people, 1,798 falls, 2,707 activities"; D1NAMO "9 people
with type 1 diabetes, 451 h, 8,055 glucose readings"; Analysis "tree 98.8% falls caught
end to end, 1.0% false alarms".

## 9. Non-functional requirements

- Accessibility: status is never colour-only (dot + word + icon); contrast AA; keyboard
  navigation between cards; focus ring visible.
- Performance: polling at 500 ms must not leak memory; keep at most 10 s of chart data.
- Robustness: if the bridge is unreachable, keep the last data greyed out and say so.
- Privacy: no analytics, no external fonts or CDNs, nothing stored except the bridge URL.

## 10. Acceptance criteria

1. In mock mode, all five scenarios render with the right colours, causes and fixes.
2. Clicking any live node opens the detail panel with its "What to do" list.
3. Stopping the bridge shows "Bridge not responding" within 3 s.
4. A green edge turns grey within 2 s after its data stops.
5. No request goes anywhere except the configured bridge URL (check the browser network tab).

## 11. Prompt to paste into Lovable

> Build a single-page React + Tailwind dashboard called "Collapse detector: system debug".
> It shows a system architecture as three rows of clickable node cards connected by
> labelled arrows: row 1 IMU → ESP32 at the waist → Home Wi-Fi → Recording page →
> "Are you OK?" alarm → Telegram; row 2 Pulse sensor (MAX30102) → XIAO ESP32C3 →
> Heart-rate page; row 3 static cards SisFall, D1NAMO, Offline analysis. Each card shows a
> status (ok green, warning amber, error red, unknown grey, not built dashed) with a word
> and icon, a one-line role and up to 3 metrics. Arrows are green with moving dots when
> data flowed in the last 2 s, grey when idle, red when broken. Clicking a card opens a
> right-hand panel with cause, a numbered "What to do" list, all metrics and the last 8
> device messages; the ESP32 panel has a 10 s acceleration chart and the heart-rate panel a
> pulse waveform with a big bpm number. A bottom strip lists the last 20 events. A header
> shows an overall status pill, a Live/Mock switch and "updated X s ago". Live mode polls
> GET http://127.0.0.1:8771/api/debug every 500 ms using the JSON contract below (paste
> section 7); Mock mode cycles through five scenarios (paste section 8). Read-only, no
> login, no external requests, accessible (not colour-only, keyboard navigable).
