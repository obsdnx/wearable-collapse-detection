// Standalone MAX30102 heart-rate test. Uploading this replaces the fall detector;
// re-upload fall_detection.ino afterwards.
// Wiring: VIN -> 3V3, GND -> GND, SDA -> GPIO 18, SCL -> GPIO 5, INT not connected.
// Library: "SparkFun MAX3010x Pulse and Proximity Sensor Library" (Library Manager).
// Serial Monitor: 115200 baud.

#include <Wire.h>
#include "MAX30105.h"
#include "heartRate.h"

#define PIN_SDA            18
#define PIN_SCL            5
#define SERIAL_BAUD        115200
#define FINGER_IR_MIN      50000   // IR below this = no finger on the sensor
#define BPM_MIN            30
#define BPM_MAX            220
#define AVERAGE_BEATS      4
#define PRINT_INTERVAL_MS  250

MAX30105 sensor;

float beats[AVERAGE_BEATS];
uint8_t beatIndex = 0;
uint8_t beatCount = 0;
uint32_t lastBeatAt = 0;
uint32_t lastPrintAt = 0;
float bpm = 0;

void resetBeats() {
    beatIndex = beatCount = 0;
    lastBeatAt = 0;
    bpm = 0;
}

float averageBpm() {
    if (beatCount == 0) return 0;
    float sum = 0;
    for (uint8_t i = 0; i < beatCount; ++i) sum += beats[i];
    return sum / beatCount;
}

void setup() {
    Serial.begin(SERIAL_BAUD);
    delay(200);
    Wire.begin(PIN_SDA, PIN_SCL);
    while (!sensor.begin(Wire, I2C_SPEED_FAST)) {
        Serial.println("# MAX30102 not found. Check wiring (SDA 18, SCL 5, VIN 3V3). Retrying...");
        delay(1000);
    }
    // Library defaults: 4-sample averaging, red+IR LEDs, 400 Hz sample rate, 411 us pulse.
    sensor.setup();
    sensor.setPulseAmplitudeRed(0x0A);  // low red LED: only shows the sensor is on
    sensor.setPulseAmplitudeGreen(0);   // MAX30102 has no green LED
    Serial.println("# Ready. Rest a fingertip lightly on the sensor and keep still.");
    Serial.println("ir,finger,bpm,avg_bpm");
}

void loop() {
    long ir = sensor.getIR();
    uint32_t now = millis();
    bool finger = ir >= FINGER_IR_MIN;

    if (!finger) {
        if (beatCount) resetBeats();
    } else if (checkForBeat(ir)) {
        if (lastBeatAt != 0) {
            float candidate = 60000.0f / (now - lastBeatAt);
            if (candidate >= BPM_MIN && candidate <= BPM_MAX) {  // ignore missed/double beats
                bpm = candidate;
                beats[beatIndex] = candidate;
                beatIndex = (beatIndex + 1) % AVERAGE_BEATS;
                if (beatCount < AVERAGE_BEATS) ++beatCount;
            }
        }
        lastBeatAt = now;
    }

    if (now - lastPrintAt >= PRINT_INTERVAL_MS) {
        lastPrintAt = now;
        Serial.printf("%ld,%d,%.0f,%.0f\n", ir, finger ? 1 : 0, bpm, averageBpm());
    }
}
