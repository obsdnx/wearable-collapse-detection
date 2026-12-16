# 2. Firmware

[← Home](Home.md)

Source: `fall_detection/` (Arduino IDE sketch). Files: `fall_detection.ino` (sensor driver,
status, AI hook), `fall_detector.h` (rules), `ai_detector.h` + `fall_model.h` (AI),
`wifi_stream.h` (Wi-Fi), `alert.h` (optional buzzer/LED), `config.h` (all settings).

## Setup and upload

1. Copy `secrets.example.h` to `secrets.h` (gitignored) and set `WIFI_SSID`,
   `WIFI_PASSWORD` (2.4 GHz network) and a random `STREAM_TOKEN`:
   `python3 -c "import secrets; print(secrets.token_urlsafe(18))"`.
2. Arduino IDE → board **ESP32 Dev Module** (or **XIAO_ESP32C3**), the USB port
   (`/dev/cu.usbserial-…`), **Upload Speed 115200**. Close Serial Monitor before uploading.
3. Serial Monitor at **460800 baud**.

## What it reports

| Message | Meaning |
| --- | --- |
| `# Wi-Fi scan: …` / `-> "name"` | Networks the ESP32 can see (2.4 GHz only) |
| `# LSM6DSOX at 0x6A on SDA 18, SCL 5` | IMU found |
| `# AI self-test: PASS …` | The decision tree classified a synthetic fall at boot |
| `# Wi-Fi ready: --host <ip>` | Connected; recorder can connect |
| `# status: up …, sensor …, Wi-Fi …, last reset: …` | Every 10 s; reset reason shows power problems (`BROWNOUT`) |
| `# POSSIBLE FALL DETECTED,…` | Rule detector fired |
| `# AI: FALL (…)` / `# AI: not a fall (…)` | AI verdict ~6 s after a peak ≥ 1.8 g |
| CSV rows | `t_ms, ax…gz, accel_g, gyro_dps, state, fall, raw counts, event_id, last_fall_ms, still_ms, cooldown_ms` |

Status LED (dev board): 1 blink/s OK · 2 blinks/s no Wi-Fi · fast flashing no IMU · off no power.

## Main settings (`config.h`)

| Setting | Value | Purpose |
| --- | --- | --- |
| `FREEFALL_THRESHOLD_G` / `FREEFALL_MIN_MS` | 0.9 g / 20 ms | Low-g stage (deliberately loose) |
| `IMPACT_THRESHOLD_G` / `IMPACT_WINDOW_MS` | 2.5 g / 500 ms | Impact stage |
| `STILLNESS_ACCEL_TOLERANCE_G` / `STILLNESS_GYRO_DPS` | 0.2 g / 20 °/s | What counts as still |
| `STILLNESS_DURATION_MS` / `CONFIRM_WINDOW_MS` | 2 s / 5 s | Stillness needed, and deadline after impact |
| `ALERT_COOLDOWN_MS` | 30 s | Ignore new falls after one |
| `MAX_SAMPLE_GAP_MS` | 100 ms | Missing data cancels a candidate |
| `AI_ENABLED` | 1 | On-device decision tree |
| `WIFI_RETRY_MS` / `WIFI_AUTH_TIMEOUT_MS` / `WIFI_SEND_TIMEOUT_MS` | 3 s / 1 s / 2 s | Wi-Fi retry, recorder token deadline, stalled-recorder limit |
| `WIFI_MODEM_SLEEP` | 0 | Steady current (keeps power banks on); set 1 on battery |

## Data stream

TCP port 8765, one recorder at a time. The recorder must send `STREAM_TOKEN` and a newline
within 1 s; until then it receives nothing, and an unauthenticated client is replaced by
the next connection. The stream keeps sampling and detecting if Wi-Fi drops.
