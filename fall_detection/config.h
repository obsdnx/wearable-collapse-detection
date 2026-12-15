#pragma once

// I2C pins are chosen from the board selected in Arduino IDE.
#if defined(ARDUINO_XIAO_ESP32C3)
#define PIN_SDA                    6     // XIAO pin D4
#define PIN_SCL                    7     // XIAO pin D5
#define PIN_HEARTBEAT_LED          -1    // no user LED on the XIAO ESP32C3
#else
#define PIN_SDA                    18    // ESP32 dev board, original wiring
#define PIN_SCL                    5
#define PIN_HEARTBEAT_LED          2     // built-in blue LED on most ESP32 dev boards
#endif
// Heartbeat LED: 1 blink/s = sensor + Wi-Fi OK; 2 blinks/s = sensor OK, no Wi-Fi;
// fast flashing = motion sensor not found. Off = no power or not running.
#define STATUS_REPORT_MS           10000U  // "# status" line over Serial and Wi-Fi
#define AI_ENABLED                 1       // "# AI:" verdicts from the SisFall-trained tree
// LSM6DS3 / LSM6DSOX (0x6A/0x6B) or MPU6050 (0x68/0x69) are found automatically.
#define SERIAL_BAUD                 460800

// TCP CSV stream for one recorder on the same Wi-Fi network.
// Credentials belong in secrets.h (gitignored), not this file.
#define WIFI_STREAM_PORT           8765
#define WIFI_RETRY_MS              3000U  // the first join often fails; retry quickly
#define WIFI_AUTH_TIMEOUT_MS       1000U  // recorder must send STREAM_TOKEN within this
#define WIFI_SEND_TIMEOUT_MS       2000U // drop the recorder only after 2 s without progress
// Keep the radio awake: steadier streaming, and enough constant current that
// USB power banks do not switch off. Set to 1 on battery to save power.
#define WIFI_MODEM_SLEEP           0

// Optional active buzzer / LED outputs. Leave disabled unless wired.
#define PIN_BUZZER                 -1
#define PIN_STATUS_LED             -1
#define ALARM_DURATION_MS          3000U

// Starting values for experiments; tune using recordings from the intended mount.
// Free fall is barely required: real and practice falls rarely feel light for long
// (LSM6DSOX recordings, 14 Dec 2026). The stillness check prevents false alarms.
#define FREEFALL_THRESHOLD_G       0.9f
#define FREEFALL_MIN_MS            20U
#define FREEFALL_MAX_MS            1000U
#define IMPACT_THRESHOLD_G         2.5f
#define IMPACT_WINDOW_MS           500U
#define STILLNESS_ACCEL_TOLERANCE_G 0.2f  // magnitude must be near gravity (1 g)
#define STILLNESS_GYRO_DPS          20.0f // total angular speed
#define STILLNESS_DURATION_MS      2000U
#define CONFIRM_WINDOW_MS          5000U // deadline measured from impact
#define ALERT_COOLDOWN_MS          30000U
#define MAX_SAMPLE_GAP_MS          100U  // missing data cancels a candidate
