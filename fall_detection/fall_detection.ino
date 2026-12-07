/* ESP32 + LSM6DS3 fall detection, based on the working raw-I2C sketch.
 * Open this folder in Arduino IDE. Only the ESP32 board package is required.
 * Serial Monitor: 460800 baud. Optional outputs are disabled in config.h.
 */
#include <Wire.h>
#include "config.h"
#include "fall_detector.h"
#include "alert.h"
#include "wifi_stream.h"

const char* CSV_HEADER = "t_ms,ax,ay,az,gx,gy,gz,accel_g,gyro_dps,state,fall,raw_ax,raw_ay,raw_az,raw_gx,raw_gy,raw_gz,event_id,last_fall_ms,still_ms,cooldown_ms";

constexpr uint8_t REG_WHO_AM_I = 0x0F;
constexpr uint8_t REG_CTRL1_XL = 0x10;
constexpr uint8_t REG_CTRL2_G = 0x11;
constexpr uint8_t REG_CTRL3_C = 0x12;
constexpr uint8_t REG_STATUS = 0x1E;
constexpr uint8_t REG_OUTX_L_G = 0x22;

FallDetector detector;
FallAlarm fallAlarm;
WifiStream wifiStream;
uint32_t lastGoodSampleAt = 0;
uint32_t lastErrorAt = 0;
bool reportedError = false;
uint32_t fallEventId = 0;
uint32_t lastFallAt = 0;

bool writeReg(uint8_t reg, uint8_t value) {
    Wire.beginTransmission(LSM_ADDR);
    Wire.write(reg);
    Wire.write(value);
    return Wire.endTransmission() == 0;
}

bool readBytes(uint8_t reg, uint8_t* data, uint8_t length) {
    Wire.beginTransmission(LSM_ADDR);
    Wire.write(reg);
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom(static_cast<uint8_t>(LSM_ADDR), length) != length) {
        while (Wire.available()) Wire.read();
        return false;
    }
    for (uint8_t i = 0; i < length; ++i) data[i] = Wire.read();
    return true;
}

bool initImu() {
    uint8_t who = 0;
    if (!readBytes(REG_WHO_AM_I, &who, 1) || who != 0x69) {
        Serial.printf("# LSM6DS3 not found at 0x%02X (WHO_AM_I=0x%02X)\n", LSM_ADDR, who);
        return false;
    }
    if (!writeReg(REG_CTRL3_C, 0x01)) return false; // software reset
    uint32_t started = millis();
    uint8_t ctrl = 1;
    do {
        delay(1);
        if (!readBytes(REG_CTRL3_C, &ctrl, 1)) return false;
        if (millis() - started > 100) return false;
    } while (ctrl & 0x01);

    // ST LSM6DS3: BDU + register auto-increment; 104 Hz on both sensors.
    // ±8 g: 0.244 mg/LSB. ±2000 degrees/s: 70 mdps/LSB.
    if (!writeReg(REG_CTRL3_C, 0x44) ||
        !writeReg(REG_CTRL1_XL, 0x4C) ||
        !writeReg(REG_CTRL2_G, 0x4C)) return false;
    delay(300); // let both sensors settle before starting detection
    return true;
}

int16_t rawAxis(const uint8_t* bytes) {
    return static_cast<int16_t>((static_cast<uint16_t>(bytes[1]) << 8) | bytes[0]);
}

void sensorError(uint32_t now) {
    detector.resetCandidate();
    if (!reportedError || uint32_t(now - lastErrorAt) >= 1000U) {
        Serial.println("# IMU read failed or data stopped; check wiring. Candidate cancelled.");
        wifiStream.publish("# IMU read failed or data stopped; candidate cancelled.", now);
        lastErrorAt = now;
        reportedError = true;
    }
}

void setup() {
    Serial.begin(SERIAL_BAUD);
    fallAlarm.begin();
    Wire.begin(PIN_SDA, PIN_SCL);
    Wire.setClock(400000);
    Wire.setTimeOut(20);
    while (!initImu()) {
        Serial.println("# IMU initialization failed; retrying in 1 second");
        delay(1000);
    }
    Serial.println("# Ready: low-g -> impact -> stillness. Detection runs locally.");
    Serial.println(CSV_HEADER);
    wifiStream.begin(CSV_HEADER);
    lastGoodSampleAt = millis();
}

void loop() {
    uint32_t now = millis();
    fallAlarm.update(now);
    wifiStream.update(now);

    // Consume each fresh sensor pair at its native 104 Hz rather than counting
    // repeated register values as independent motion/stillness samples.
    uint8_t status = 0;
    if (!readBytes(REG_STATUS, &status, 1)) {
        sensorError(millis());
        delay(1);
        return;
    }
    if ((status & 0x03) != 0x03) {
        if (uint32_t(now - lastGoodSampleAt) > MAX_SAMPLE_GAP_MS) sensorError(now);
        delay(1);
        return;
    }

    // Gyro at 0x22 followed immediately by acceleration at 0x28.
    uint8_t data[12];
    if (!readBytes(REG_OUTX_L_G, data, sizeof(data))) {
        sensorError(millis());
        delay(1);
        return;
    }
    now = millis();
    lastGoodSampleAt = now;
    reportedError = false;
    float gx = rawAxis(data)     * 0.070f;
    float gy = rawAxis(data + 2) * 0.070f;
    float gz = rawAxis(data + 4) * 0.070f;
    float ax = rawAxis(data + 6) * 0.000244f;
    float ay = rawAxis(data + 8) * 0.000244f;
    float az = rawAxis(data + 10)* 0.000244f;

    bool fall = detector.update(ax, ay, az, gx, gy, gz, now);
    if (fall) {
        ++fallEventId;
        lastFallAt = now;
    }
    char line[256];
    snprintf(line, sizeof(line), "%lu,%.4f,%.4f,%.4f,%.2f,%.2f,%.2f,%.3f,%.2f,%s,%u,%d,%d,%d,%d,%d,%d,%lu,%lu,%lu,%lu",
                  static_cast<unsigned long>(now), ax, ay, az, gx, gy, gz,
                  detector.accelerationG, detector.angularSpeedDps,
                  detector.stateName(), fall ? 1U : 0U,
                  rawAxis(data + 6), rawAxis(data + 8), rawAxis(data + 10),
                  rawAxis(data), rawAxis(data + 2), rawAxis(data + 4),
                  static_cast<unsigned long>(fallEventId),
                  static_cast<unsigned long>(lastFallAt),
                  static_cast<unsigned long>(detector.stillnessMs(now)),
                  static_cast<unsigned long>(detector.cooldownRemainingMs(now)));
    Serial.println(line);
    wifiStream.publish(line, now);
    if (fall) fallAlarm.trigger(now, detector.peakImpactG);
}
