# 1. Hardware and wiring

[← Home](Home.md)

## Parts

| Part | Role |
| --- | --- |
| ESP32 dev board (ESP32-WROOM-32) | Sampling, detection, Wi-Fi |
| Adafruit LSM6DSOX + LIS3MDL (STEMMA QT) | 6-axis IMU, ±8 g / ±2000 °/s at 104 Hz |
| STEMMA QT cable | Keyed plug, fixed colours: prevents reversed power |
| USB power bank or wall charger | Power (the dev board has no LiPo charger) |
| Optional: active buzzer / LED | Local alarm (`PIN_BUZZER`, `PIN_STATUS_LED`) |

Also supported: LSM6DS3, LSM6DS3TR-C, MPU6050/6500/9250 (auto-detected), and the XIAO
ESP32C3 (smaller, built-in LiPo charger; planned for the next version).

## Wiring

| Sensor pin | ESP32 dev board | XIAO ESP32C3 | STEMMA QT colour |
| --- | --- | --- | --- |
| VIN | 3V3 | 3V3 | red |
| GND | GND | GND | black |
| SDA | GPIO 18 | D4 | blue |
| SCL | GPIO 5 | D5 | yellow |

I²C addresses: LSM6DSOX 0x6A, its LIS3MDL magnetometer 0x1C, LSM6DS3 0x6B, MPU6050 0x68.
`i2c_scanner/` lists what answers on the bus.

## Safety rules (learned the hard way)

1. Unplug USB and battery before changing any wire.
2. Power sensors from **3V3 only**; never 5V/VIN, never a LiPo straight to a pin.
3. Before first power-up, check 3V3–GND with a multimeter on continuity: it must **not** beep.
4. After power-up, hold a finger *above* the chip: any warmth means a short or reversed
   power — unplug at once. A burned sensor stays shorted and must be discarded.
5. Add one sensor at a time and confirm it is detected before adding the next.

## Wearing it

The sensor must turn with the trunk: strap the board **flat and tight** to the lower back
or hip (belt, elastic band, case with belt tunnel). Fix the cable and power bank. A loose
or pocketed sensor barely tilts when you lie down and falls are missed.

## Enclosures

`hardware/enclosure/` has printable waist and thigh cases (STL) and a XIAO waist unit (3MF).
The board is clamped by lid pegs so the IMU cannot rattle and create fake impacts.
