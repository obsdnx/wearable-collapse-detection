# Wearable fall and collapse detection (ESP32 + IMU)

[![CI](https://github.com/obsdnx/fall-detection-sensing-iot/actions/workflows/ci.yml/badge.svg)](https://github.com/obsdnx/fall-detection-sensing-iot/actions/workflows/ci.yml)

A belt-worn ESP32 with a 6-axis IMU detects falls on the device (impact, then lying
still) and streams labelled data over Wi-Fi to a recording page on a Mac. Offline tools
replay recordings through the exact firmware logic and train a fall classifier on the
public SisFall dataset, tested on our own recordings.

Prototype for coursework. Not a medical device: it cannot detect hypoglycaemia and must
not replace CGM alarms or medical advice.

## Results at a glance

| | Result |
| --- | --- |
| Deployed decision tree on SisFall (38 people, tested on unseen people) | 99.2% falls caught, 99.1% daily activities ignored (random forest: 99.2% / 99.3%) |
| On our own LSM6DSOX recordings (18 falls, 13 normal recordings) | Rules 2/18 falls, AI tree 11/18 (2 false alarms), random forest 10/18 (1) |
| AI on the ESP32 | Same verdicts as Python (12/12), 0.56 ms per decision, boot self-test |
| False alarms from walking, hard sitting, lying down | 0 (rules) |
| Alarm | Full-screen "Are you OK?", Mac alarm sound and Telegram escalation to loved ones |
| Security assessment | Stream eavesdropping and blocking fixed; residual risks documented |

Details: [wiki](docs/wiki/Home.md), [report notes](docs/report-notes.md),
[security assessment](docs/security.md), [figures](docs/figures/).

## Quick start

1. Wire the IMU (table below), create `fall_detection/secrets.h` from the example and upload
   `fall_detection/` with Arduino IDE.
2. Check the board LED blinks once per second (sensor and Wi-Fi OK).
3. On the Mac: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`, then
   `.venv/bin/python tools/collect.py` to watch detections live and record labelled motions.
4. Optional: set up Telegram alerts (`tools/alerts.py setup`, below).
5. Analyse with `tools/replay.py`, `tools/data_table.py` and the fall model (below).

## Dashboard

The debug dashboard is a React app (built with [Lovable](https://lovable.dev)) that shows
both sensors live, records labelled sessions and runs guided test plans. The React frontend
is not part of this repository; `tools/debug_bridge.py` serves the JSON API it reads, and
`tools/collect.py` and `tools/heart_rate_page.py` work on their own without it.

![Live tab: fall sensor state, IMU charts and heart-rate waveform](docs/figures/dashboard_live.png)

![System status: node graph showing all data-flow paths](docs/figures/dashboard_system_status.png)

**Start the back end** (two terminal windows):

```sh
# 1 — heart-rate sensor page (reads XIAO over USB)
.venv/bin/python tools/heart_rate_page.py

# 2 — debug bridge (aggregates both sensors, serves API at :8771)
.venv/bin/python tools/debug_bridge.py
```

The bridge API is at `http://127.0.0.1:8771/api/status`.

The bridge also runs the **fusion controller** automatically if `alerts.json` exists
(set up Telegram first — see below).  To disable it: `--no-fusion`.

## Architecture

```mermaid
flowchart LR
    IMU[IMU: LSM6DSOX / LSM6DS3 / MPU6050] -->|I2C, ~104 Hz| ESP[ESP32: rules + AI tree on device]
    ESP -->|Wi-Fi TCP :8765| NET[Home Wi-Fi, 2.4 GHz]
    NET --> PAGE[Mac: tools/collect.py recording page]
    ESP -.->|USB serial, optional| PAGE
    PAGE --> REC[recordings/: CSV + session.json]
    PAGE --> ALARM[Are you OK? alarm]
    ALARM -.->|no answer| TG[Telegram: wearer, then loved ones]
    REC --> TOOLS[replay, data table, fall model, figures]
    PPG[MAX30102 pulse sensor] -->|I2C, 50 Hz| XIAO[XIAO ESP32C3]
    XIAO -->|USB serial| HRP[Mac: tools/heart_rate_page.py :8770]
    HRP --> BRIDGE[Mac: tools/debug_bridge.py :8771]
    ESP -.->|USB serial| BRIDGE
    BRIDGE --> FUSION[tools/fusion_controller.py]
    FUSION -.->|fall + abnormal HR| TG
    BRIDGE --> DASH[Dashboard: localhost:5173]
    SIS[SisFall: training] --> TOOLS
    D1[D1NAMO: glucose + heart rate] --> TOOLS
```

Figure: [docs/figures/0_architecture.png](docs/figures/0_architecture.png), drawn by
`tools/architecture_figure.py`.

Detection runs on the ESP32; the network only carries data to the recorder. Recordings
stay on the Mac (`recordings/` is ignored by Git). The only cloud service is the optional
Telegram alert, which carries no sensor data.

## Repository

| Path | Contents |
| --- | --- |
| `fall_detection/` | Arduino firmware: sensor driver, detector, Wi-Fi stream, status LED |
| `tools/collect.py` | Recording page: live detections, alarm, labelling, live graph, device messages |
| `tools/alerts.py` | "Are you OK?" check and Telegram escalation; one-time setup helper |
| `tools/record_imu.py` | Command-line recorder (USB or Wi-Fi); shared CSV parsing |
| `tools/replay.py`, `replay_detector.cpp` | Replays recordings through the firmware detector; HTML report |
| `tools/data_table.py` | One-page PDF table of all recordings |
| `tools/fall_model.py`, `model_figures.py` | SisFall-trained classifier and report figures |
| `tools/fusion_analysis.py` | Accelerometer vs gyroscope vs fused; fainting falls; end-to-end scores |
| `tools/debug_bridge.py` | Aggregates both sensors into a single JSON API (:8771); runs the fusion controller |
| `tools/fusion_controller.py` | Combines fall + heart-rate readings and fires Telegram alerts on confirmed collapse |
| `heart_rate/`, `tools/heart_rate_page.py` | XIAO + MAX30102 pulse sketch (USB and Wi-Fi) and live heart-rate page (:8770) |
| `tools/architecture_figure.py` | Draws the architecture figure |
| `tools/glucose_fusion.py` | Glucose, heart rate and movement on the open D1NAMO dataset |
| `tools/export_tree.py`, `check_ai_port.py`, `ai_replay.cpp` | Export the tree to C; check the on-device AI matches Python |
| `tests/` | C++ detector and AI scenarios; recorder, security and alert tests |
| `.github/workflows/ci.yml` | Runs all tests and builds the firmware for both boards on every push |
| `i2c_scanner/` | Standalone sketch that lists I2C devices (wiring check) |
| `hardware/enclosure/` | Printable cases (see its README) |
| `docs/` | Report notes, security assessment, generated figures |

## Hardware

| Sensor pin | ESP32 dev board | XIAO ESP32C3 |
| --- | --- | --- |
| VIN / VCC | 3V3 | 3V3 |
| GND | GND | GND |
| SDA | GPIO 18 | D4 |
| SCL | GPIO 5 | D5 |

The firmware picks the pins from the board selected in Arduino IDE and finds the IMU
automatically: LSM6DS3, LSM6DS3TR-C or LSM6DSOX at 0x6A/0x6B, or MPU6050/6500/9250 at
0x68/0x69. All are configured for ±8 g and ±2000 °/s at about 100 Hz.

Wire with the board unplugged and power sensors from 3V3 only. A sensor that gets warm
is shorted or reverse-powered: unplug it immediately.

## Firmware

1. Copy `fall_detection/secrets.example.h` to `fall_detection/secrets.h` and enter the
   Wi-Fi name and password (the ESP32 needs a 2.4 GHz network) and a random `STREAM_TOKEN` (recorders must send it before receiving
   data). `secrets.h` is ignored by Git. Without it, the firmware runs over USB only.
2. Open `fall_detection/fall_detection.ino` in Arduino IDE with the **esp32 by Espressif**
   package, select **ESP32 Dev Module** (or **XIAO_ESP32C3**) and upload. Use
   **Upload Speed 115200** if faster uploads fail, and close Serial Monitor first.
3. Serial Monitor at **460800 baud** shows the Wi-Fi scan, the detected IMU, a
   `# status` line every 10 s (sensor, Wi-Fi, reason for the last reset) and CSV samples.

The built-in LED on the ESP32 dev board shows status without a computer:

| LED | Meaning |
| --- | --- |
| 1 blink per second | Sensor and Wi-Fi OK |
| 2 blinks per second | Sensor OK, no Wi-Fi |
| Fast flashing | IMU not found; check wiring |
| Off | No power |

If Wi-Fi fails, the serial output names the cause: network not visible (wrong name,
router off or 5 GHz only), wrong password, or connection refused. A `BROWNOUT` reset
reason means the power supply cannot provide enough current.

## Detection

Every sample, independently of sensor orientation:

1. **Low g:** total acceleration below `FREEFALL_THRESHOLD_G` (0.9 g) for at least
   `FREEFALL_MIN_MS` (20 ms). Kept deliberately loose: real and practice falls rarely
   show a long free fall.
2. **Impact:** at least `IMPACT_THRESHOLD_G` (2.5 g) within `IMPACT_WINDOW_MS` (500 ms).
3. **Stillness:** acceleration within 0.2 g of 1 g and rotation below 20 °/s for 2 s,
   completed within 5 s of the impact.
4. **Alert:** `fall=1` on that sample, `# POSSIBLE FALL DETECTED` message, optional
   buzzer/LED (`PIN_BUZZER`, `PIN_STATUS_LED`), then a 30 s cooldown.

**AI second opinion.** About 6 s after each acceleration peak ≥ 1.8 g, the firmware computes
the same 10 features as `tools/fall_model.py` over a 9.8 s ring buffer and runs the
SisFall-trained depth-4 decision tree (`fall_model.h`, generated by `tools/export_tree.py`).
It prints `# AI: FALL` or `# AI: not a fall` beside the rule result; it does not drive the
device's optional buzzer. Over Wi-Fi that message can be dropped when it is queued in the
same loop as a sample, so the recording page runs the same C++ code on the live stream and
both rule and AI detections start the alarm described below. A decision takes about
0.56 ms on the ESP32; at boot a synthetic fall is classified as a self-test
(`# AI self-test: PASS`). Set `AI_ENABLED` to 0 to turn it off. `tools/check_ai_port.py`
confirms the C++ features and verdicts match Python on our recordings.

Sensor faults and sample gaps over 100 ms cancel a candidate. All values are in
`fall_detection/config.h`. Each CSV sample also carries `event_id`, `last_fall_ms`,
`still_ms` and `cooldown_ms`, so a recorder that misses the single `fall=1` sample
still sees the event.

## Recording data

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python tools/collect.py --phone
```

The page opens in the browser and finds the ESP32 on the Mac's
current network. Add `--serial /dev/cu.usbserial-110` to read over USB instead, `--key`
to keep the same link between restarts, and `--phone` to allow a phone on the same
network to open the page. The link contains a random code; on first use it moves into a
protected cookie and disappears from the address bar. The recorders read `STREAM_TOKEN`
from `secrets.h` automatically.

On the page: choose a motion (fall buttons set a 20 s auto-stop), answer *Is this a
fall?*, press **Record**. For falls, stay completely still for 10 s after landing and let
the recording stop by itself; the detector needs that stillness. Short Wi-Fi drops are
reconnected automatically and appear as `gap_ms` in the CSV.

Each recording is a folder in `recordings/` with `samples.csv` (scaled and raw axes,
detector state, fall flag, event telemetry, `gap_ms`), `serial.log` (raw stream) and
`session.json` (label, expected fall, notes, marks, counts, config snapshot).

`tools/record_imu.py --port <usb port>` or `--host <ESP32 IP>` records from the command
line instead.

## Testing detection live

The top of the recording page shows the live result without recording anything: green
*No fall detected*, yellow *Checking* while an impact is being judged, and a red
**FALL DETECTED** banner for 30 s naming which detector fired (rules and/or AI), with a
list of recent detections. The page runs the firmware's AI code on the live stream, so
AI verdicts appear about 6 s after an impact.

For a fair test the sensor must move with the trunk: strap the board flat and tight to
the lower back or hip, fix the cable and power bank, fall properly onto a mattress and lie
completely still for 10 s. Wait 40 s between falls (30 s cooldown). A loose sensor barely
tilts, and soft landings below 1.8 g are not judged.

## Alarm and Telegram alert

When the rules or the AI detect a fall, the recording page shows a full-screen **ARE YOU
OK?** with a 30 s countdown, the Mac plays an alarm and, if set up, Telegram asks the
wearer (buttons *I'm OK* / *I need help*). No answer, or *I need help*, messages every
loved one: only the time and "may have fallen", no sensor data. **Test alarm** on the page
demonstrates it. Set up once:

1. In Telegram, message **@BotFather**, send `/newbot` and copy the bot token.
2. The wearer and each loved one open the bot and press **Start**.
3. `.venv/bin/python tools/alerts.py setup --token <token> --name <wearer's name>` and pick
   who is who. This writes the gitignored `alerts.json`; restart `tools/collect.py`.

## Sensor fusion and automatic alerts

`tools/fusion_controller.py` runs inside `debug_bridge.py` and combines the fall and
heart-rate streams to reduce false alarms and catch collapses the fall detector alone would
miss.

| Trigger | Condition | Action |
| --- | --- | --- |
| Confirmed collapse | Fall detected + still < 0.15 g for 10 s + HR < 50 bpm or no HR reading | Immediate Telegram escalation (skips the 30 s check-in) |
| Probable collapse | Fall detected + still for 10 s + HR normal | 30 s "Are you OK?" check-in; no reply → alert |
| HR-only emergency | BPM < 50 for 60 s continuously (no fall required) | 30 s check-in |

All thresholds are CLI flags (`--still-g`, `--still-s`, `--bpm-low`, `--bpm-high`,
`--hr-missing-s`, `--hr-low-s`).  Test without sending real messages:

```sh
.venv/bin/python tools/debug_bridge.py --no-fusion   # disable
.venv/bin/python tools/fusion_controller.py --dry-run # standalone, prints actions only
```

## Analysis

```sh
.venv/bin/python tools/replay.py --since 20261214T16      # HTML report, settings compared
.venv/bin/python tools/data_table.py --since 20261214T16  # PDF table of recordings
```

`--since` selects recordings by folder name (here: those made with the LSM6DSOX).

**Fall model.** `tools/fall_model.py` trains on SisFall (38 people, 1,798 falls,
2,706 daily activities; waist sensor) after converting it to g, °/s and 104 Hz. Stage A
takes acceleration peaks ≥ 1.8 g; Stage B classifies each from orientation-independent
features (impact, rotation, tilt change, stillness afterwards). It is validated on
SisFall subjects never seen in training and then tested on our own recordings.

```sh
git clone --depth 1 https://github.com/Fall-Prevention-Team/sisfallData.git .context/datasets/sisfall
python3.11 -m venv .context/ml-venv
.context/ml-venv/bin/pip install -r requirements-ml.txt
.context/ml-venv/bin/python tools/fall_model.py
.context/ml-venv/bin/python tools/model_figures.py   # writes docs/figures/
.context/ml-venv/bin/python tools/fusion_analysis.py # sensor fusion and fainting falls
.context/ml-venv/bin/python tools/glucose_fusion.py  # D1NAMO glucose + heart rate (download: see script)
```

The repository above is an unofficial mirror of SisFall (Sucerquia et al., *Sensors*
2017), which is free for research use.

## Checks

```sh
c++ -std=c++17 -Wall -Wextra -Werror tests/fall_detector_test.cpp -o /tmp/fall_detector_test && /tmp/fall_detector_test
c++ -std=c++17 -Wall -Wextra -Werror tests/ai_detector_test.cpp -o /tmp/ai_detector_test && /tmp/ai_detector_test
.venv/bin/python -m unittest tests.test_record_imu tests.test_collect tests.test_alerts
arduino-cli compile --fqbn esp32:esp32:esp32 fall_detection
```

GitHub Actions (`.github/workflows/ci.yml`) runs the same tests and compiles the firmware
for the ESP32 dev board and the XIAO ESP32C3 on every push.

## Limitations

- Practice falls onto a mattress differ from real falls; results come from one person.
- Slow collapses without an impact (below 1.8 g), and falls followed by movement, can be missed.
- A dropped device, or lying down quickly on purpose, can look like a fall; the "Are you
  OK?" check exists to cancel these.
- Detection relies on the sensor turning with the trunk; a loose or pocketed sensor fails.
- The firmware's `# AI` line can be dropped over Wi-Fi (the page compensates); the device
  needs a USB upload for firmware fixes.
- Telegram alerts depend on a cloud service and internet access.
- The Wi-Fi stream is authenticated but not encrypted; the Wi-Fi password can be read from
  the flash with physical access. See `docs/security.md` for the assessment and fixes.
