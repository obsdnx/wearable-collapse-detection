#pragma once

// ── WiFi ──────────────────────────────────────────────────────────────────────
#define WIFI_SSID       "your_ssid"
#define WIFI_PASSWORD   "your_password"

// ── Alert webhook (HTTP POST, JSON body) ─────────────────────────────────────
// e.g. https://hooks.zapier.com/... or your own server
#define ALERT_HOST      "your.server.com"
#define ALERT_PORT      80
#define ALERT_PATH      "/fall-alert"

// ── Hardware pins ────────────────────────────────────────────────────────────
#define PIN_SDA         21
#define PIN_SCL         22
#define PIN_BUZZER      25   // GPIO connected to buzzer/LED; set -1 to disable
#define PIN_STATUS_LED  2    // onboard LED

// ── Fall detection thresholds ────────────────────────────────────────────────
// All in units of g (1 g ≈ 9.81 m/s²)
#define FREEFALL_THRESHOLD_G    0.5f   // accel magnitude below this → free-fall
#define IMPACT_THRESHOLD_G      2.5f   // accel magnitude above this → impact
#define STILLNESS_THRESHOLD_G   0.3f   // change in magnitude below this → still
#define FREEFALL_MIN_MS         80     // free-fall must last at least this long
#define IMPACT_WINDOW_MS        500    // impact must follow free-fall within this window
#define STILLNESS_DURATION_MS   2000   // must be still this long to confirm fall
#define ALERT_COOLDOWN_MS       30000  // min ms between consecutive alerts

// ── Sampling ─────────────────────────────────────────────────────────────────
#define SAMPLE_RATE_HZ  100            // MPU6050 sample rate
