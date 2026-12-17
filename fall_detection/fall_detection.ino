/* ESP32 + LSM6DS3 / LSM6DSOX / MPU6050 fall detection, based on the working raw-I2C sketch.
 * Open this folder in Arduino IDE. Only the ESP32 board package is required.
 * Boards: ESP32 Dev Module (SDA 18, SCL 5) or XIAO_ESP32C3 (SDA D4, SCL D5).
 * Serial Monitor: 460800 baud. Optional outputs are disabled in config.h.
 */
#include <Wire.h>
#include <esp_system.h>
#include "config.h"
#include "fall_detector.h"
#include "alert.h"
#include "wifi_stream.h"
#include "ai_detector.h"

const char *CSV_HEADER = "t_ms,ax,ay,az,gx,gy,gz,accel_g,gyro_dps,state,fall,raw_ax,raw_ay,raw_az,"
                         "raw_gx,raw_gy,raw_gz,event_id,last_fall_ms,still_ms,cooldown_ms";

// ST LSM6DS3 / LSM6DSOX registers.
constexpr uint8_t REG_WHO_AM_I = 0x0F;
constexpr uint8_t REG_CTRL1_XL = 0x10;
constexpr uint8_t REG_CTRL2_G = 0x11;
constexpr uint8_t REG_CTRL3_C = 0x12;
constexpr uint8_t REG_STATUS = 0x1E;
constexpr uint8_t REG_OUTX_L_G = 0x22;

// InvenSense MPU6050 (GY-521) registers.
constexpr uint8_t MPU_SMPLRT_DIV = 0x19;
constexpr uint8_t MPU_CONFIG = 0x1A;
constexpr uint8_t MPU_GYRO_CONFIG = 0x1B;
constexpr uint8_t MPU_ACCEL_CONFIG = 0x1C;
constexpr uint8_t MPU_INT_ENABLE = 0x38;
constexpr uint8_t MPU_INT_STATUS = 0x3A;
constexpr uint8_t MPU_ACCEL_XOUT_H = 0x3B;
constexpr uint8_t MPU_PWR_MGMT_1 = 0x6B;
constexpr uint8_t MPU_WHO_AM_I = 0x75;

enum class ImuKind { ST, MPU };
enum class Sample { READY, NOT_READY, FAILED };

FallDetector detector;
FallAlarm fallAlarm;
WifiStream wifiStream;
AiDetector ai; // second opinion: SisFall-trained tree (tools/fall_model.py)
uint32_t lastGoodSampleAt = 0;
uint32_t lastErrorAt = 0;
bool reportedError = false;
uint32_t fallEventId = 0;
uint32_t lastFallAt = 0;
uint8_t imuAddr = 0;
const char *imuName = "";
ImuKind imuKind = ImuKind::ST;
bool imuReady = false;
uint32_t lastImuAttemptAt = 0;
uint32_t lastStatusAt = 0;
const char *resetReason = "";
float accelScale = 0.000244f; // g per count
float gyroScale = 0.070f;     // degrees/s per count

bool writeReg(uint8_t reg, uint8_t value) {
    Wire.beginTransmission(imuAddr);
    Wire.write(reg);
    Wire.write(value);
    return Wire.endTransmission() == 0;
}

bool readBytes(uint8_t reg, uint8_t *data, uint8_t length) {
    Wire.beginTransmission(imuAddr);
    Wire.write(reg);
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom(imuAddr, length) != length) {
        while (Wire.available()) Wire.read();
        return false;
    }
    for (uint8_t i = 0; i < length; ++i) data[i] = Wire.read();
    return true;
}

// These ST parts share the registers and scaling used below.
const char *stModel(uint8_t who) {
    switch (who) {
    case 0x69:
        return "LSM6DS3";
    case 0x6A:
        return "LSM6DS3TR-C";
    case 0x6C:
        return "LSM6DSOX";
    }
    return nullptr;
}

// MPU6050 and its register-compatible successors (often sold on GY-521 boards).
const char *mpuModel(uint8_t who) {
    switch (who) {
    case 0x68:
        return "MPU6050";
    case 0x70:
        return "MPU6500";
    case 0x71:
        return "MPU9250";
    case 0x73:
        return "MPU9255";
    }
    return nullptr;
}

bool findImu() {
    struct Candidate {
        uint8_t addr, whoReg;
        ImuKind kind;
    };
    const Candidate candidates[] = {
        {0x6A, REG_WHO_AM_I, ImuKind::ST},
        {0x6B, REG_WHO_AM_I, ImuKind::ST},
        {0x68, MPU_WHO_AM_I, ImuKind::MPU},
        {0x69, MPU_WHO_AM_I, ImuKind::MPU},
    };
    for (const Candidate &c : candidates) {
        imuAddr = c.addr;
        uint8_t who = 0;
        if (!readBytes(c.whoReg, &who, 1)) continue;
        const char *name = c.kind == ImuKind::ST ? stModel(who) : mpuModel(who);
        if (name) {
            imuName = name;
            imuKind = c.kind;
            return true;
        }
        Serial.printf("# Unsupported sensor at 0x%02X (WHO_AM_I=0x%02X)\n", c.addr, who);
    }
    // Scan the whole bus so the serial log shows what IS there
    char scanBuf[120];
    int scanLen = snprintf(scanBuf, sizeof(scanBuf),
                           "# No IMU found on SDA %d SCL %d. I2C scan:", PIN_SDA, PIN_SCL);
    int found = 0;
    for (uint8_t a = 1; a < 127; ++a) {
        Wire.beginTransmission(a);
        if (Wire.endTransmission() == 0) {
            scanLen += snprintf(scanBuf + scanLen, sizeof(scanBuf) - scanLen, " 0x%02X", a);
            ++found;
        }
    }
    if (!found) scanLen += snprintf(scanBuf + scanLen, sizeof(scanBuf) - scanLen, " none");
    Serial.println(scanBuf);
    return false;
}

bool initSt() {
    if (!writeReg(REG_CTRL3_C, 0x01)) return false; // software reset
    uint32_t started = millis();
    uint8_t ctrl = 1;
    do {
        delay(1);
        if (!readBytes(REG_CTRL3_C, &ctrl, 1)) return false;
        if (millis() - started > 100) return false;
    } while (ctrl & 0x01);

    // BDU + register auto-increment; 104 Hz on both sensors.
    // ±8 g: 0.244 mg/LSB. ±2000 degrees/s: 70 mdps/LSB.
    accelScale = 0.000244f;
    gyroScale = 0.070f;
    return writeReg(REG_CTRL3_C, 0x44) && writeReg(REG_CTRL1_XL, 0x4C) &&
           writeReg(REG_CTRL2_G, 0x4C);
}

bool initMpu() {
    if (!writeReg(MPU_PWR_MGMT_1, 0x80)) return false; // device reset
    delay(100);
    // Wake on the gyro PLL; 44 Hz low-pass with a 1 kHz base rate divided to 100 Hz.
    // ±8 g: 4096 LSB/g. ±2000 degrees/s: 16.4 LSB per degree/s.
    accelScale = 1.0f / 4096.0f;
    gyroScale = 1.0f / 16.4f;
    return writeReg(MPU_PWR_MGMT_1, 0x01) && writeReg(MPU_CONFIG, 0x03) &&
           writeReg(MPU_SMPLRT_DIV, 9) && writeReg(MPU_GYRO_CONFIG, 0x18) &&
           writeReg(MPU_ACCEL_CONFIG, 0x10) &&
           writeReg(MPU_INT_ENABLE, 0x01); // data-ready flag in INT_STATUS
}

bool initImu() {
    if (!findImu()) return false;
    if (!(imuKind == ImuKind::ST ? initSt() : initMpu())) return false;
    delay(300); // let both sensors settle before starting detection
    return true;
}

int16_t rawAxis(const uint8_t *bytes) {
    return static_cast<int16_t>((static_cast<uint16_t>(bytes[1]) << 8) | bytes[0]);
}

int16_t rawAxisBigEndian(const uint8_t *bytes) {
    return static_cast<int16_t>((static_cast<uint16_t>(bytes[0]) << 8) | bytes[1]);
}

// Fills raw = {ax, ay, az, gx, gy, gz} in sensor counts once per fresh sample, so
// repeated register values are never counted as independent motion/stillness.
Sample readSample(int16_t raw[6]) {
    if (imuKind == ImuKind::ST) {
        uint8_t status = 0;
        if (!readBytes(REG_STATUS, &status, 1)) return Sample::FAILED;
        if ((status & 0x03) != 0x03) return Sample::NOT_READY;
        uint8_t data[12]; // gyro at 0x22 followed immediately by acceleration at 0x28
        if (!readBytes(REG_OUTX_L_G, data, sizeof(data))) return Sample::FAILED;
        for (int i = 0; i < 3; ++i) {
            raw[i] = rawAxis(data + 6 + 2 * i);
            raw[3 + i] = rawAxis(data + 2 * i);
        }
        return Sample::READY;
    }
    uint8_t status = 0;
    if (!readBytes(MPU_INT_STATUS, &status, 1)) return Sample::FAILED; // reading clears it
    if (!(status & 0x01)) return Sample::NOT_READY;
    uint8_t data[14]; // accel, temperature, gyro; big-endian
    if (!readBytes(MPU_ACCEL_XOUT_H, data, sizeof(data))) return Sample::FAILED;
    for (int i = 0; i < 3; ++i) {
        raw[i] = rawAxisBigEndian(data + 2 * i);
        raw[3 + i] = rawAxisBigEndian(data + 8 + 2 * i);
    }
    return Sample::READY;
}

void sensorError(uint32_t now) {
    detector.resetCandidate();
    ai.reset();
    if (!reportedError || uint32_t(now - lastErrorAt) >= 1000U) {
        Serial.println("# IMU read failed or data stopped; check wiring. Candidate cancelled.");
        wifiStream.publish("# IMU read failed or data stopped; candidate cancelled.", now);
        lastErrorAt = now;
        reportedError = true;
    }
}

const char *describeReset(esp_reset_reason_t reason) {
    switch (reason) {
    case ESP_RST_POWERON:
        return "power on";
    case ESP_RST_BROWNOUT:
        return "BROWNOUT - supply voltage dipped too low";
    case ESP_RST_PANIC:
        return "crash (panic)";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:
        return "watchdog - program froze";
    case ESP_RST_SW:
        return "software restart";
    case ESP_RST_EXT:
        return "reset button";
    default:
        return "other";
    }
}

// Status that is visible without a computer; also used while the IMU is missing.
void updateHeartbeat(uint32_t now) {
#if PIN_HEARTBEAT_LED >= 0
    uint32_t phase = now % 1000;
    bool on;
    if (!imuReady)
        on = (now / 100) % 2 == 0; // fast flashing
    else if (wifiStream.connected())
        on = phase < 100; // 1 blink per second
    else
        on = phase < 100 || (phase >= 250 && phase < 350); // 2 blinks per second
    digitalWrite(PIN_HEARTBEAT_LED, on ? HIGH : LOW);
#endif
}

void reportStatus(uint32_t now) {
    if (uint32_t(now - lastStatusAt) < STATUS_REPORT_MS) return;
    lastStatusAt = now;
    char line[220];
    const char *wifiFailure = wifiStream.failure();
    snprintf(line, sizeof(line), "# status: up %lu s, sensor %s, Wi-Fi %s%s%s, last reset: %s",
             static_cast<unsigned long>(now / 1000), imuReady ? imuName : "NOT FOUND",
             wifiStream.connected() ? "connected" : "not connected",
             !wifiStream.connected() && *wifiFailure ? " - " : "",
             !wifiStream.connected() ? wifiFailure : "", resetReason);
    Serial.println(line);
    wifiStream.publish(line, now);
}

// Verdict about 6 s after each candidate impact, beside the rule-based result.
void reportAi(uint32_t now, uint32_t computeUs) {
    const AiDetector::Result &r = ai.result();
    char line[192];
    snprintf(line, sizeof(line),
             "# AI: %s (impact at t_ms=%lu, %.1f g, tilt change %.0f deg, still %.0f%%, "
             "computed in %lu us)",
             r.fall ? "FALL" : "not a fall", static_cast<unsigned long>(r.peakMs), r.f[AI_PEAK_G],
             r.f[AI_TILT_CHANGE_DEG], r.f[AI_POST_STILL_FRAC] * 100.0f,
             static_cast<unsigned long>(computeUs));
    Serial.println(line);
    wifiStream.publish(line, now);
}

#if AI_ENABLED
// Boot check: a synthetic fall (upright with sway, 3.5 g impact, then lying still)
// must be classified as a fall. Uses its own detector so the live one is untouched.
void aiSelfTest() {
    static AiDetector test;
    for (uint32_t k = 0; k < 1000; ++k) {
        float ax = 0, ay = 0, az = 1, g = 5;
        if (k < 300) {
            ax = 0.05f * sinf(k * 0.3f);
            az = 1 + 0.05f * cosf(k * 0.2f);
        } else if (k == 300) {
            az = 3.5f;
            g = 200;
        } else {
            ax = 1;
            az = 0;
            g = 0;
        } // lying on the side, still
        uint32_t start = micros();
        if (test.update(ax, ay, az, g, 0, 0, k * 10)) {
            Serial.printf("# AI self-test: %s (decision took %lu us)\n",
                          test.result().fall ? "PASS, synthetic fall detected" : "FAILED",
                          static_cast<unsigned long>(micros() - start));
            return;
        }
    }
    Serial.println("# AI self-test: FAILED, no decision");
}
#endif

bool tryStartImu(uint32_t now) {
    lastImuAttemptAt = now;
    if (!initImu()) {
        Serial.println("# IMU initialization failed; retrying in 1 second");
        wifiStream.publish("# Motion sensor not found; check wiring. Retrying.", now);
        return false;
    }
    char line[96];
    snprintf(line, sizeof(line), "# %s at 0x%02X on SDA %d, SCL %d", imuName, imuAddr, PIN_SDA,
             PIN_SCL);
    Serial.println(line);
    wifiStream.publish(line, now);
    Serial.println("# Ready: low-g -> impact -> stillness. Detection runs locally.");
    Serial.println(CSV_HEADER);
    lastGoodSampleAt = millis();
    return true;
}

void setup() {
    Serial.begin(SERIAL_BAUD);
#if PIN_HEARTBEAT_LED >= 0
    pinMode(PIN_HEARTBEAT_LED, OUTPUT);
#endif
    resetReason = describeReset(esp_reset_reason());
    Serial.printf("# Started; last reset: %s\n", resetReason);
    fallAlarm.begin();
    Wire.begin(PIN_SDA, PIN_SCL);
    Wire.setClock(400000);
    Wire.setTimeOut(20);
    // Wi-Fi first, so a missing sensor is still reported to the recorder.
    wifiStream.begin(CSV_HEADER);
#if AI_ENABLED
    aiSelfTest();
#endif
    imuReady = tryStartImu(millis());
}

void loop() {
    uint32_t now = millis();
    fallAlarm.update(now);
    wifiStream.update(now);
    updateHeartbeat(now);
    reportStatus(now);
    if (!imuReady) {
        if (uint32_t(now - lastImuAttemptAt) >= 1000U) imuReady = tryStartImu(now);
        delay(1);
        return;
    }

    int16_t raw[6];
    Sample sample = readSample(raw);
    if (sample == Sample::FAILED) {
        sensorError(millis());
        delay(1);
        return;
    }
    if (sample == Sample::NOT_READY) {
        if (uint32_t(now - lastGoodSampleAt) > MAX_SAMPLE_GAP_MS) sensorError(now);
        delay(1);
        return;
    }
    now = millis();
    lastGoodSampleAt = now;
    reportedError = false;
    float ax = raw[0] * accelScale;
    float ay = raw[1] * accelScale;
    float az = raw[2] * accelScale;
    float gx = raw[3] * gyroScale;
    float gy = raw[4] * gyroScale;
    float gz = raw[5] * gyroScale;

    bool fall = detector.update(ax, ay, az, gx, gy, gz, now);
    if (fall) {
        ++fallEventId;
        lastFallAt = now;
    }
    char line[256];
    snprintf(line, sizeof(line),
             "%lu,%.4f,%.4f,%.4f,%.2f,%.2f,%.2f,%.3f,%.2f,%s,%u,%d,%d,%d,%d,%d,%d,%lu,%lu,%lu,%lu",
             static_cast<unsigned long>(now), ax, ay, az, gx, gy, gz, detector.accelerationG,
             detector.angularSpeedDps, detector.stateName(), fall ? 1U : 0U, raw[0], raw[1], raw[2],
             raw[3], raw[4], raw[5], static_cast<unsigned long>(fallEventId),
             static_cast<unsigned long>(lastFallAt),
             static_cast<unsigned long>(detector.stillnessMs(now)),
             static_cast<unsigned long>(detector.cooldownRemainingMs(now)));
    Serial.println(line);
    wifiStream.publish(line, now);
    if (fall) fallAlarm.trigger(now, detector.peakImpactG);
#if AI_ENABLED
    uint32_t aiStart = micros();
    if (ai.update(ax, ay, az, gx, gy, gz, now)) reportAi(now, micros() - aiStart);
#endif
}
