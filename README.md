# fall-detection-sensing-iot

Diabetes / hypoglycemia fall detection device built on ESP32 + MPU6050.

## Hardware

| Component | Notes |
|-----------|-------|
| ESP32 dev board | Any 38-pin variant |
| MPU6050 | I2C, 3.3 V |
| Buzzer / LED | Optional, GPIO 25 |

**Wiring (MPU6050 → ESP32)**

```
VCC → 3.3V
GND → GND
SDA → GPIO 21
SCL → GPIO 22
```

## Fall detection algorithm

Three-phase state machine:

1. **Free-fall** — total acceleration magnitude drops below `0.5 g` for ≥ 80 ms
2. **Impact** — magnitude spikes above `2.5 g` within 500 ms of free-fall ending
3. **Stillness** — magnitude change stays below `0.3 g` for ≥ 2 s (person lying down)

Only when all three phases complete in order is an alert fired.
A 30-second cooldown prevents duplicate alerts.

All thresholds are configurable in `src/config.h`.

## Setup

1. Install [PlatformIO](https://platformio.org/) (VS Code extension or CLI)
2. Edit `src/config.h`:
   - Set `WIFI_SSID` / `WIFI_PASSWORD`
   - Set `ALERT_HOST`, `ALERT_PORT`, `ALERT_PATH` to your webhook endpoint
   - Adjust `PIN_BUZZER` / `PIN_STATUS_LED` if your board differs
3. Build and flash:
   ```bash
   pio run --target upload
   pio device monitor
   ```

## Alert payload

The device sends an HTTP POST with:

```json
{
  "device_id": "esp32-fall-sensor",
  "event": "fall_detected",
  "accel_x": -0.12,
  "accel_y": 0.04,
  "accel_z": -2.98,
  "timestamp_ms": 123456
}
```

## Tuning thresholds

| Threshold | Default | Lower = more sensitive |
|-----------|---------|----------------------|
| `FREEFALL_THRESHOLD_G` | 0.5 g | Yes |
| `IMPACT_THRESHOLD_G` | 2.5 g | Yes (lower catches softer landings) |
| `STILLNESS_THRESHOLD_G` | 0.3 g | Yes |
| `FREEFALL_MIN_MS` | 80 ms | Lower = catches shorter drops |
| `STILLNESS_DURATION_MS` | 2000 ms | Lower = faster confirmation |

Start with defaults and adjust based on test drops.

## Project structure

```
src/
  config.h          — all tuneable parameters
  fall_detector.h   — state machine (pure logic, no hardware deps)
  alert.h           — WiFi HTTP POST + buzzer
  main.cpp          — Arduino setup/loop, IMU init, wiring it together
platformio.ini      — board, framework, dependencies
```
