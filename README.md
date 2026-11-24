# ESP32 + LSM6DS3 fall detection

Arduino sketch based on the working LSM6DS3 raw-I2C code: **SDA 18, SCL 5,
address 0x6B, Serial 460800 baud**. No additional sensor library or Wi-Fi setup
is needed. Alerts go to Serial, with optional local LED / active buzzer outputs.
The earlier MPU6050 and HTTP webhook implementation has been replaced.

## Upload

1. Open `fall_detection/fall_detection.ino` in Arduino IDE. Keep `config.h`,
   `fall_detector.h`, and `alert.h` in the same folder.
2. Install/select the **esp32 by Espressif Systems** board package and select
   your ESP32 board (for a classic ESP32 development board: **ESP32 Dev Module**).
3. Select the connected USB port and upload. Use **Upload Speed: 115200** if
   faster uploads fail. If it stays at `Connecting...`, hold BOOT, tap EN/RST,
   and release BOOT once the uploader connects.
4. Open Serial Monitor at **460800 baud**. Look for `# Ready` and CSV samples.

Keep the wiring that already works:

| LSM6DS3 | ESP32 |
| --- | --- |
| VCC | 3.3 V |
| GND | GND |
| SDA | GPIO 18 |
| SCL | GPIO 5 |

## What triggers an alert

The detector looks for this sequence, independently of which sensor axis is up:

1. **Low acceleration:** total acceleration below **0.5 g** for at least **80 ms**.
2. **Impact:** at least **2.5 g** within **500 ms** of leaving low acceleration.
   An impact on the very first sample leaving low-g also counts.
3. **Stillness:** acceleration within **0.2 g of 1 g**, and total angular speed
   at most **20 degrees/s**, continuously for **2 seconds**. This must finish
   within **5 seconds** after impact; movement restarts the stillness timer.
4. **Alert:** print `# POSSIBLE FALL DETECTED` with the time and peak acceleration.
   The CSV `fall` column is `1` on that sample. Ignore further events for **30 seconds**.

Missing/invalid readings cancel an in-progress candidate. A gap longer than
100 ms also cancels it. Low-g episodes longer than 1 second are rejected.
Sampling and CSV output continue throughout the alarm and cooldown.

Both sensors run at 104 Hz. The sketch checks data-ready flags before reading a
12-byte gyro/accelerometer burst, checks I2C transfer lengths, and enables block
data update. Acceleration uses **±8 g** (`CTRL1_XL=0x4C`, 0.000244 g/LSB), and the
gyro uses **±2000 degrees/s** (`CTRL2_G=0x4C`, 0.070 degrees/s/LSB). These ranges
and sensitivities follow [ST's register definitions](https://github.com/STMicroelectronics/lsm6ds3-pid/blob/master/lsm6ds3_reg.h)
and [conversion functions](https://github.com/STMicroelectronics/lsm6ds3-pid/blob/master/lsm6ds3_reg.c).
The original ±2 g setting could clip impacts on individual axes.

The tap flag and Madgwick roll/pitch output have been replaced by acceleration
magnitude, angular speed, detector state, and the fall flag. This version uses
raw acceleration and angular speed; it does not infer a lying-down posture.

## Record data and detect falls live

Close Arduino Serial Monitor and Serial Plotter so the recorder can use the
USB port. In a terminal, from this repository's folder, run this once:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Start a recording:

```sh
.venv/bin/python tools/record_imu.py --port /dev/cu.usbserial-110 --label walking
```

The ESP32 continues detecting falls while the Mac records. The terminal shows
sample counts and prints `POSSIBLE FALL` when the device flags an event. Press
**Ctrl+C** to stop and save. Add `--duration 60` for a 60-second session. Use
`--list-ports` if the USB port changes; omitting `--port` auto-selects a sole USB
serial device. Recording uses **460800 baud**, independently of upload speed.

Each session gets a new timestamped folder under `recordings/` containing:

- `samples.csv`: six scaled axes, six raw integer axes when available, device
  time, host UTC reception time, detector state, and the `fall` flag.
- `serial.log`: the exact received bytes, including sensor faults and messages.
- `session.json`: port, baud, activity label, sample/event counts and a snapshot
  of the local configuration. This snapshot does not verify what was flashed.

The recorder also adds `gap_ms` and `segment` columns. A segment change marks
an inferred device restart; normal 32-bit timestamp rollover is handled. Gaps
over 100 ms are counted. Host time is reception time, not a precise sensor clock.
Files flush every second and close on Ctrl+C or a reported disconnection.

**The already-uploaded 11-column sketch works with this recorder.** Upload the
updated sketch to also get `raw_ax` through `raw_gz`: signed 16-bit sensor counts
before scaling or rounding. Older firmware leaves those columns empty.

Record separate sessions with labels such as `rest`, `walking`, `sitting`, or
`padded_drop`. Labels describe the activity you supply; the `fall` column is the
detector's prediction, not independently verified ground truth. Keep the sensor
mount consistent when comparing sessions. Recordings are ignored by Git.

## Inspect and tune

CSV columns are:

```text
t_ms,ax,ay,az,gx,gy,gz,accel_g,gyro_dps,state,fall,raw_ax,raw_ay,raw_az,raw_gx,raw_gy,raw_gz
```

Acceleration is in g; gyro values are degrees/s. Lines starting with `#` are
status/error/event messages, not CSV rows. At rest, expect `accel_g` near 1 and
`gyro_dps` near 0. If these are far off, investigate mounting, sensor offset or
wiring before adjusting thresholds.

All tuning values are in `fall_detection/config.h`:

| Setting | Default | Effect |
| --- | --- | --- |
| `FREEFALL_THRESHOLD_G` | 0.5 g | Higher allows less pronounced low-g motion |
| `FREEFALL_MIN_MS` | 80 ms | Lower allows shorter low-g episodes |
| `IMPACT_THRESHOLD_G` | 2.5 g | Lower allows softer impacts |
| `IMPACT_WINDOW_MS` | 500 ms | Longer allows later impacts |
| `STILLNESS_ACCEL_TOLERANCE_G` | 0.2 g | Higher allows more acceleration variation around gravity |
| `STILLNESS_GYRO_DPS` | 20 degrees/s | Higher allows more rotation |
| `STILLNESS_DURATION_MS` | 2000 ms | Shorter confirms sooner |
| `CONFIRM_WINDOW_MS` | 5000 ms | Longer allows more time to settle |

Start by securing the sensor to the intended mounting point; waist/torso and
wrist motion differ substantially. Record normal activities such as walking,
sitting and standing to check false alarms. For initial bench experiments,
secure the board and sensor in a padded object, protect the connections and
use a soft landing. Do not deliberately fall to test it. A short padded drop
may not cross every default threshold; inspect the CSV to see which stage failed.

This is a prototype motion heuristic. Slow collapses, soft impacts, or continued
movement after a fall can be missed, and dropping the device can trigger it.
Synthetic tests verify the programmed sequence, not real-world detection accuracy.
It cannot determine hypoglycemia or the cause of a fall.

## Optional local alarm

`PIN_BUZZER` and `PIN_STATUS_LED` default to `-1` (disabled). Set them to the pins
of your connected active buzzer / LED, using appropriate drive circuitry for
that hardware. The alarm lasts 3 seconds and does not block sampling. A passive
buzzer would need a tone/PWM driver. Remote notifications are not implemented.

## Checks

Run the pure C++ detector scenarios without hardware, from the repository root:

```sh
mkdir -p .context
c++ -std=c++11 -Wall -Wextra -Werror tests/fall_detector_test.cpp -o .context/fall_detector_test
.context/fall_detector_test
```

They cover valid sequences, first-boot alerts, single-sample impacts, normal
motion, short low-g glitches, impact and confirmation timeouts, uninterrupted
stillness, sensor faults, sample gaps, cooldown, and clock rollover.

With Arduino CLI and the ESP32 core installed:

```sh
arduino-cli compile --fqbn esp32:esp32:esp32 fall_detection
```

Check recorder parsing and file output (no hardware needed):

```sh
.venv/bin/python -m unittest discover -s tests -p 'test_*.py'
```
