// I2C scanner for the two-IMU wearable. Uploading this replaces the fall detector;
// re-upload fall_detection.ino afterwards.
// Expected: 0x6A (IMU 2, SDO/SA0 to GND) and 0x6B (IMU 1).
// Serial Monitor: 115200 baud.

#include <Wire.h>

#define PIN_SDA      18
#define PIN_SCL      5
#define SERIAL_BAUD  115200

void setup() {
    Serial.begin(SERIAL_BAUD);
    delay(200);
    Wire.begin(PIN_SDA, PIN_SCL);
    Wire.setClock(400000);
}

void loop() {
    uint8_t found = 0;
    Serial.print("Found:");
    for (uint8_t addr = 1; addr < 127; ++addr) {
        Wire.beginTransmission(addr);
        if (Wire.endTransmission() == 0) {
            Serial.printf(" 0x%02X", addr);
            ++found;
        }
    }
    if (!found) Serial.print(" nothing (check 3V3, GND, SDA 18, SCL 5)");
    Serial.println();
    delay(2000);
}
