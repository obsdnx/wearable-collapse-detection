#include <Arduino.h>
#include <Wire.h>
#include <WiFi.h>
#include <MPU6050.h>

#include "config.h"
#include "fall_detector.h"
#include "alert.h"

// ── Globals ──────────────────────────────────────────────────────────────────
MPU6050 mpu;
FallDetector detector;

// Store last raw reading for alert payload
float lastAx = 0, lastAy = 0, lastAz = 0;

// ── Helpers ──────────────────────────────────────────────────────────────────
void connectWifi() {
    Serial.printf("[wifi] Connecting to %s", WIFI_SSID);
    WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
    uint8_t attempts = 0;
    while (WiFi.status() != WL_CONNECTED && attempts < 30) {
        delay(500);
        Serial.print(".");
        attempts++;
    }
    if (WiFi.status() == WL_CONNECTED) {
        Serial.printf("\n[wifi] Connected. IP: %s\n", WiFi.localIP().toString().c_str());
    } else {
        Serial.println("\n[wifi] Failed — will retry in background");
    }
}

void onFall() {
    Serial.println("!!! FALL DETECTED !!!");

    // Local alert
    buzzAlert();
    digitalWrite(PIN_STATUS_LED, HIGH);

    // Remote alert (best-effort)
    sendFallAlert("esp32-fall-sensor", lastAx, lastAy, lastAz);

    delay(3000);
    digitalWrite(PIN_STATUS_LED, LOW);
}

// ── Setup ────────────────────────────────────────────────────────────────────
void setup() {
    Serial.begin(115200);
    delay(500);
    Serial.println("[boot] Fall detection device starting");

    pinMode(PIN_STATUS_LED, OUTPUT);
#if PIN_BUZZER >= 0
    pinMode(PIN_BUZZER, OUTPUT);
#endif

    // I2C + IMU init
    Wire.begin(PIN_SDA, PIN_SCL);
    mpu.initialize();
    if (!mpu.testConnection()) {
        Serial.println("[imu] MPU6050 not found! Check wiring.");
        while (true) {
            digitalWrite(PIN_STATUS_LED, !digitalRead(PIN_STATUS_LED));
            delay(200);
        }
    }
    Serial.println("[imu] MPU6050 OK");

    // Configure MPU6050: ±4g range, 100 Hz DLPF
    mpu.setFullScaleAccelRange(MPU6050_ACCEL_FS_4);
    mpu.setDLPFMode(MPU6050_DLPF_BW_42);
    mpu.setRate(9);  // sample rate divider: 1000/(1+9) = 100 Hz

    connectWifi();

    // Brief startup blink to show we're alive
    for (int i = 0; i < 3; i++) {
        digitalWrite(PIN_STATUS_LED, HIGH); delay(100);
        digitalWrite(PIN_STATUS_LED, LOW);  delay(100);
    }

    Serial.println("[boot] Ready — monitoring for falls");
}

// ── Loop ─────────────────────────────────────────────────────────────────────
void loop() {
    static uint32_t lastSample = 0;
    static uint32_t lastWifiCheck = 0;
    uint32_t now = millis();

    // Reconnect WiFi if dropped
    if (now - lastWifiCheck > 10000) {
        lastWifiCheck = now;
        if (WiFi.status() != WL_CONNECTED) {
            Serial.println("[wifi] Reconnecting...");
            WiFi.reconnect();
        }
    }

    // Sample at SAMPLE_RATE_HZ
    uint32_t intervalMs = 1000 / SAMPLE_RATE_HZ;
    if (now - lastSample < intervalMs) return;
    lastSample = now;

    // Read raw 16-bit values and convert to g
    // MPU6050 ±4g → scale = 4.0 / 32768
    int16_t rawAx, rawAy, rawAz;
    mpu.getAcceleration(&rawAx, &rawAy, &rawAz);
    constexpr float SCALE = 4.0f / 32768.0f;
    lastAx = rawAx * SCALE;
    lastAy = rawAy * SCALE;
    lastAz = rawAz * SCALE;

    // Debug output (comment out when not needed)
    // Serial.printf("ax=%.3f ay=%.3f az=%.3f state=%s\n",
    //     lastAx, lastAy, lastAz, detector.stateName());

    if (detector.update(lastAx, lastAy, lastAz)) {
        onFall();
    }
}
