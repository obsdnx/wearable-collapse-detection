#pragma once

// Same wiring, address and Serial speed as the working LSM6DS3 sketch.
#define PIN_SDA                    18
#define PIN_SCL                    5
#define LSM_ADDR                   0x6B
#define SERIAL_BAUD                 460800

// TCP CSV stream for one recorder on the same Wi-Fi network.
// Credentials belong in secrets.h (gitignored), not this file.
#define WIFI_STREAM_PORT           8765
#define WIFI_RETRY_MS              10000U
#define WIFI_SEND_TIMEOUT_MS       500U

// Optional active buzzer / LED outputs. Leave disabled unless wired.
#define PIN_BUZZER                 -1
#define PIN_STATUS_LED             -1
#define ALARM_DURATION_MS          3000U

// Starting values for experiments; tune using recordings from the intended mount.
#define FREEFALL_THRESHOLD_G       0.5f
#define FREEFALL_MIN_MS            80U
#define FREEFALL_MAX_MS            1000U
#define IMPACT_THRESHOLD_G         2.5f
#define IMPACT_WINDOW_MS           500U
#define STILLNESS_ACCEL_TOLERANCE_G 0.2f  // magnitude must be near gravity (1 g)
#define STILLNESS_GYRO_DPS          20.0f // total angular speed
#define STILLNESS_DURATION_MS      2000U
#define CONFIRM_WINDOW_MS          5000U // deadline measured from impact
#define ALERT_COOLDOWN_MS          30000U
#define MAX_SAMPLE_GAP_MS          100U  // missing data cancels a candidate
