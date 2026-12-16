# PRD: Sensor dashboard (fall sensor + heart-rate sensor)

Front end to build in Lovable. Back end: a small local "bridge" in this repository
(`tools/debug_bridge.py`, section 8) that connects the dashboard to the two existing local
pages: the fall recording page (`tools/collect.py`) and the heart-rate page
(`tools/heart_rate_page.py`).

## 1. Summary

One web app with **three tabs**, each covering **both sensors**:

| Tab | Purpose | Changes anything? |
| --- | --- | --- |
| **1. Live** | Just reading: live values, waveforms and the system status diagram | No (read-only) |
| **2. Data collection** | Make labelled recordings for each sensor and browse past ones | Starts/stops recordings |
| **3. Testing** | Run guided tests (falls, normal activities, alarm, heart rate) and score the results | Starts/stops test runs, test alarm |

The two sensors:
- **Fall sensor:** LSM6DSOX IMU on an ESP32 at the waist; rules + AI tree on the device;
  streams over Wi-Fi to `tools/collect.py`.
- **Heart-rate sensor:** MAX30102 on a XIAO ESP32C3; streams over USB or Wi-Fi to
  `tools/heart_rate_page.py`, which computes beats per minute.

## 2. Problem

Today each sensor has its own page, recording and testing are mixed on one screen, and
when something fails the cause is spread over serial logs. The user (who prefers clear,
literal, short information and one thing per screen) needs to see each job separately:
watch, record, or test.

## 3. Users

| User | Need |
| --- | --- |
| Developer/student (primary) | Record clean labelled data, run tests, see what is broken and the next step |
| Examiner watching the demo video | See both sensors working live and the test results |

## 4. Goals and non-goals

Goals:
1. Each tab does one job; the active tab is always obvious.
2. Every value updates within 1 s; every problem shows a plain-language cause and one fix.
3. Recordings and test results are labelled consistently and saved by the existing tools.
4. Works with **mock data** when no hardware is connected (for building and for filming).

Non-goals:
- No accounts, no cloud storage; no data leaves the computer.
- No changes to device firmware from the dashboard.
- Not a medical device: no diagnosis wording ("possible fall", not "hypoglycaemia detected").

## 5. Global layout

- **Header:** title "Collapse detector", tabs (Live / Data collection / Testing), overall
  status pill ("All working" green / "N problems" red / "Mock data" grey), "updated X s ago"
  (red after 3 s: "Bridge not responding: is tools/debug_bridge.py running?"), settings
  cog (bridge URL, bridge key; stored in localStorage).
- **Sensor chips** under the header, visible on every tab: "Fall sensor ● OK" and
  "Heart-rate sensor ● Error". Clicking a chip opens its detail drawer (section 6.3).
- **Alarm banner** on every tab while an "Are you OK?" check is running: big red banner,
  countdown, buttons **I'm OK** and **I need help**. This must never be hidden by a tab.
- Desktop first (1280 px), usable on a phone (tabs become a bottom bar).

## 6. Tab 1: Live (just reading)

Read-only. No buttons except opening details.

### 6.1 Fall sensor panel (left)
- Big state word from the detector: MONITORING / FREE FALL / IMPACT / CHECKING STILLNESS /
  COOLDOWN.
- Live chart, last 10 s: acceleration magnitude (g) with dashed lines at 0.9 g, 1.8 g
  (AI trigger) and 2.5 g (rule impact); second line: rotation speed (°/s).
- Numbers: acceleration g, rotation °/s, sample rate Hz, Wi-Fi gaps.
- Last 5 detections: "Rules: FALL", "AI: not a fall (2.1 g, tilt 12°, still 40%)", with time.

### 6.2 Heart-rate panel (right)
- Big bpm number (or "--" with reason: "No finger", "Finding pulse...", "Sensor resetting").
- Pulse waveform, last 8 s.
- Numbers: finger yes/no, infrared level, sensor resets, I²C retries.

### 6.3 System status diagram (below both panels)
Node cards with arrows:
- Row 1: IMU → ESP32 → Wi-Fi → recording page → alarm → Telegram.
- Row 2: MAX30102 → XIAO → heart-rate page.

Each card has a status (ok green / warning amber / error red / unknown grey) shown as a
dot plus a word plus an icon, never colour only, and up to 3 metrics. An arrow is green
with moving dots if data flowed in the last 2 s, grey if idle, red if broken. Clicking a
card opens a drawer: cause, numbered **What to do** list, all metrics and the last 8
device messages. Causes and fixes come from the bridge; the front end never invents them.

## 7. Tab 2: Data collection

Two side-by-side cards, **Fall sensor recording** and **Heart-rate recording**, each with
the same structure. Only one recording per sensor at a time; both can record together.

### 7.1 Start form
| Field | Fall sensor | Heart-rate sensor |
| --- | --- | --- |
| Activity label (required) | quick-pick chips: walking, sitting down hard, lying down, fall forward, fall backward, fall sideways, device drop; or free text | quick-pick chips: resting seated, standing, after stairs, after exercise, lying down; or free text |
| Is this a fall? (required) | Yes / No / Unsure | n/a |
| Notes | free text | free text |
| Duration | 0 = until Stop, or 10 / 30 / 60 / 120 s | same |

Primary button **Start recording**. Disabled with a reason if the sensor is not streaming.

### 7.2 While recording
- Large timer, sample count, (fall) falls detected so far, gaps > 100 ms, reconnects.
- **Mark moment** button (fall sensor) with optional note, e.g. "landed".
- **Stop** button (red). A countdown if a duration was chosen.
- Live mini chart of the same signal as tab 1.

### 7.3 Past recordings
Table per sensor, newest first: start time, label, length, samples, (fall) expected vs
detected falls with a ✓/✗ badge, (heart) median bpm and sensor resets. Filter by label.
Read-only (files stay in `recordings/` on the Mac).

## 8. Tab 3: Testing

Guided test sessions that produce a scored results table (this is Table III of the report).

### 8.1 Test plans
A test plan is a list of steps. Built-in plans:

**Fall sensor plan** (each step: instruction, expected result, recording length):
1. Walk 20 s; expected: no fall.
2. Sit down hard on a chair; expected: no fall.
3. Lie down on the bed quickly; expected: no fall (known hard case).
4. Fall forward onto the mattress, then lie still 10 s; expected: fall.
5. Fall sideways onto the mattress, then lie still 10 s; expected: fall.
6. Drop the device onto the bed; expected: no fall (known false alarm).

**Heart-rate plan:**
1. Rest seated 60 s; expected: steady pulse found within 15 s.
2. Remove the finger for 10 s; expected: "No finger" within 2 s.
3. After 30 s of stairs or jumping, 60 s; expected: bpm higher than step 1.

**Alarm plan:**
1. Press **Test alarm**; expected: banner, sound and a Telegram message to the wearer.
2. Answer "I'm OK" in Telegram; expected: alarm ends, nobody else alerted.
3. Press **Test alarm** and do not answer; expected: loved ones alerted after 30 s.

### 8.2 Running a test
- Step card: big instruction text, "Expected: ...", **Start step** (starts a recording with
  label = step name and expected = Yes/No), automatic stop after the step length.
- After each step, the result is filled in automatically from the bridge (rules result,
  AI result, alarm outcome, bpm) and shown as **Pass** / **Fail** / **Check manually**.
  The user can override with a reason.
- **Skip step** and **Repeat step** buttons.

### 8.3 Results
- Results table: step, expected, rules result, AI result, alarm, pass/fail, notes.
- Summary line: "Falls caught 2/2 (rules 1, AI 2); false alarms 1/4 (device drop)".
- **Copy as LaTeX table** and **Download CSV** buttons (for the report).

## 9. Data contract (bridge)

Base URL default `http://127.0.0.1:8771`. All write requests send header
`X-Bridge-Key: <key>` (shown by the bridge when it starts; entered once in settings).

| Method and path | Purpose |
| --- | --- |
| `GET /api/status` | Everything for tabs 1-3, polled every 500 ms (below) |
| `POST /api/fall/start` | `{label, notes, expected: "yes"/"no"/"unsure", duration}` |
| `POST /api/fall/stop` | stop the fall recording |
| `POST /api/fall/mark` | `{note}` |
| `POST /api/heart/start` | `{label, notes, duration}` |
| `POST /api/heart/stop` | stop the heart-rate recording |
| `POST /api/alarm/test`, `/api/alarm/ok`, `/api/alarm/help` | alarm controls |
| `GET /api/recordings?sensor=fall\|heart` | past recordings (section 7.3) |
| `POST /api/tests` / `GET /api/tests/{id}` | save and load test sessions (JSON as in 8.3) |

Every response: `{"error": null}` or `{"error": "plain-language reason"}`; show errors in a
toast and never lose form input on error.

`GET /api/status`:

```json
{
  "time": "2026-12-16T03:10:22.481Z",
  "mock": false,
  "fall": {
    "connected": true, "state": "MONITORING", "accel_g": 1.01, "gyro_dps": 3.2,
    "sample_rate_hz": 100.9, "live": [[1739000000000, 1.01, 3.2]],
    "recording": {"label": "walking", "elapsed": 12.4, "rows": 1250, "falls": 0, "gaps": 0, "markers": 1},
    "detections": [{"age": 4.2, "source": "AI", "text": "not a fall (2.1 g, tilt change 12 deg, still 40%)"}]
  },
  "heart": {
    "connected": true, "streaming": false, "finger": false, "bpm": null, "ir": null,
    "resets": 151, "wave": [0.0, 12.5, 30.1],
    "recording": null
  },
  "alarm": {"state": "idle", "seconds_left": null, "telegram": true,
            "log": [{"age": 120, "text": "Wearer is OK (Telegram)"}]},
  "nodes": {
    "max30102": {"status": "error", "cause": "Sensor resets itself when it starts sampling (151 times)",
                 "fix": ["Check VIN and GND solder joints", "Measure 3.2-3.4 V between VIN and GND"],
                 "metrics": {"resets": 151}, "messages": ["Sensor reset itself (151 so far): power dip"]}
  },
  "edges": {"max30102-xiao": {"status": "error", "label": "I²C"}}
}
```

Node ids: `imu, esp32, wifi, mac_page, alarm, telegram, max30102, xiao, hr_page`.
Status values: `ok | warning | error | unknown | not_built`. Missing fields show "Unknown".

Bridge requirements (built in this repo, not in Lovable):
- Listens on 127.0.0.1 only; forwards to `collect.py` (with its page key) and
  `heart_rate_page.py`; never returns the Wi-Fi password, stream token, page key or
  Telegram token.
- Write requests require `X-Bridge-Key`; CORS limited to the dashboard origin;
  `Access-Control-Allow-Private-Network: true` so an HTTPS page may call localhost.

## 10. Mock mode

A Live/Mock switch in settings. Mock cycles every 8 s through these scenarios, and mock
start/stop/test buttons work against in-memory data:
1. **All working:** both sensors streaming, bpm 72, fall state MONITORING.
2. **Fall detected:** state goes IMPACT → CHECKING STILLNESS → COOLDOWN; "Rules: FALL" and
   "AI: FALL"; alarm banner with 30 s countdown.
3. **Wi-Fi down:** fall sensor error "Wrong password (code 15)", fix "Check secrets.h".
4. **Heart sensor resetting:** heart-rate error with resets counting up.
5. **Page not running:** recording page error, fix
   "Run: .venv/bin/python tools/collect.py --phone".

## 11. Non-functional requirements

- Accessibility: status never colour-only; contrast AA; full keyboard use; visible focus.
- Clarity: one primary action per card; buttons say exactly what they do; no jargon in
  messages (show "Sensor not found", not "I2C NACK").
- Performance: 500 ms polling without memory growth; charts keep at most 10 s.
- Robustness: if the bridge stops, keep the last data greyed out and say so; never lose a
  half-filled form.
- Privacy: no analytics, no external fonts or CDNs; only the bridge URL is contacted.

## 12. Acceptance criteria

1. Live tab shows both sensors and the status diagram; it has no buttons that change anything.
2. Data collection: start → stop a fall and a heart-rate recording (mock), and both appear in
   their tables with the right label.
3. Testing: run the fall plan in mock mode; the results table fills in, scores pass/fail,
   and "Copy as LaTeX table" produces a valid table.
4. The alarm banner appears on every tab during a check, and I'm OK ends it.
5. Stopping the bridge shows "Bridge not responding" within 3 s.
6. The browser network tab shows requests only to the bridge URL.

## 13. Prompt to paste into Lovable

> Build a React + Tailwind web app called "Collapse detector" for two sensors: a fall
> sensor (IMU on an ESP32) and a heart-rate sensor (MAX30102 on a XIAO). It has three tabs.
> **Live** (read-only): left panel for the fall sensor with a big detector state word, a
> 10 s acceleration chart with dashed lines at 0.9, 1.8 and 2.5 g, numbers and the last 5
> detections; right panel for heart rate with a big bpm number, an 8 s pulse waveform and
> numbers; below, a system diagram of clickable node cards with arrows (row 1: IMU → ESP32
> → Wi-Fi → Recording page → Alarm → Telegram; row 2: MAX30102 → XIAO → Heart-rate page),
> each card showing ok/warning/error with dot, word and icon, and a drawer with cause and a
> numbered "What to do" list. **Data collection**: two cards (fall, heart rate) with a start
> form (label quick-pick chips or free text, "Is this a fall? Yes/No/Unsure" for the fall
> sensor, notes, duration), a running view with timer, counts, Mark moment and Stop, and a
> table of past recordings. **Testing**: guided test plans (fall, heart rate, alarm) shown
> one step at a time with big instructions and "Expected: ...", automatic pass/fail from
> the data, override, skip/repeat, and a results table with "Copy as LaTeX table" and
> "Download CSV". On every tab: sensor status chips under the header and, during an alarm, a
> red banner with countdown and "I'm OK" / "I need help". Data comes from a local bridge
> (paste section 9); include a Mock mode with five scenarios (paste section 10).
> Accessible, no external requests, no login.
