#pragma once
#include <Arduino.h>
#include <WiFi.h>
#include <HTTPClient.h>
#include <ArduinoJson.h>
#include "config.h"

// Sends an HTTP POST with a JSON body describing the fall event.
// Returns true on 2xx response.
bool sendFallAlert(const char* deviceId, float ax, float ay, float az) {
    if (WiFi.status() != WL_CONNECTED) {
        Serial.println("[alert] WiFi not connected, skipping HTTP alert");
        return false;
    }

    JsonDocument doc;
    doc["device_id"] = deviceId;
    doc["event"]     = "fall_detected";
    doc["accel_x"]   = ax;
    doc["accel_y"]   = ay;
    doc["accel_z"]   = az;
    doc["timestamp_ms"] = millis();

    String body;
    serializeJson(doc, body);

    String url = String("http://") + ALERT_HOST + ":" + ALERT_PORT + ALERT_PATH;

    HTTPClient http;
    http.begin(url);
    http.addHeader("Content-Type", "application/json");

    int code = http.POST(body);
    http.end();

    if (code >= 200 && code < 300) {
        Serial.printf("[alert] POST %s → %d\n", url.c_str(), code);
        return true;
    }
    Serial.printf("[alert] POST failed: %d\n", code);
    return false;
}

void buzzAlert() {
#if PIN_BUZZER >= 0
    for (int i = 0; i < 3; i++) {
        digitalWrite(PIN_BUZZER, HIGH);
        delay(200);
        digitalWrite(PIN_BUZZER, LOW);
        delay(100);
    }
#endif
}
