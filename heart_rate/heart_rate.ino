// MAX30102 pulse sensor on a XIAO ESP32C3: streams raw red and infrared light over USB
// at 50 Hz; tools/heart_rate_page.py computes the heart rate and records labelled sessions.
// Wiring (XIAO): VIN -> 3V3, GND -> GND, SDA -> D10, SCL -> D9 (ESP32 dev board: SDA 18, SCL 5).
// No library needed: the few registers used are written directly.
#include <Wire.h>

#if defined(ARDUINO_XIAO_ESP32C3)
#define PIN_SDA 10  // D10
#define PIN_SCL 9   // D9 (also the BOOT pin: fine, I2C idles high)
#else
#define PIN_SDA 18
#define PIN_SCL 5
#endif
#define SERIAL_BAUD 115200

constexpr uint8_t MAX_ADDR = 0x57;
constexpr uint8_t REG_FIFO_WR = 0x04, REG_OVF = 0x05, REG_FIFO_RD = 0x06, REG_FIFO_DATA = 0x07;
constexpr uint8_t REG_FIFO_CONFIG = 0x08, REG_MODE = 0x09, REG_SPO2_CONFIG = 0x0A;
constexpr uint8_t REG_LED_RED = 0x0C, REG_LED_IR = 0x0D, REG_PART_ID = 0xFF;
constexpr uint8_t PART_ID_MAX30102 = 0x15;

bool ready = false;
uint32_t lastAttemptAt = 0, lastStatusAt = 0, lastModeCheckAt = 0, samples = 0, overflows = 0, resets = 0;

uint32_t readFailures = 0;

// Retries: the ESP32 Arduino I2C driver occasionally rejects a transfer with
// ESP_ERR_INVALID_STATE (Wire error 4); the next attempt succeeds.
bool writeReg(uint8_t reg, uint8_t value) {
    for (int attempt = 0; attempt < 3; ++attempt) {
        Wire.beginTransmission(MAX_ADDR);
        Wire.write(reg);
        Wire.write(value);
        if (Wire.endTransmission() == 0) return true;
        ++readFailures;
    }
    return false;
}

// Register address, stop, then read: the repeated-start form left the driver in a bad state.
bool readRegs(uint8_t reg, uint8_t* out, size_t n) {
    for (int attempt = 0; attempt < 3; ++attempt) {
        Wire.beginTransmission(MAX_ADDR);
        Wire.write(reg);
        if (Wire.endTransmission() == 0 && Wire.requestFrom(MAX_ADDR, static_cast<uint8_t>(n)) == n) {
            for (size_t i = 0; i < n; ++i) out[i] = Wire.read();
            return true;
        }
        while (Wire.available()) Wire.read();
        ++readFailures;
    }
    return false;
}

void scanBus() {
    Serial.print("# I2C devices:");
    int found = 0;
    for (uint8_t a = 1; a < 127; ++a) {
        Wire.beginTransmission(a);
        if (Wire.endTransmission() == 0) {
            Serial.printf(" 0x%02X", a);
            ++found;
        }
    }
    Serial.println(found ? "" : " none (check wiring)");
}

bool startSensor() {
    lastAttemptAt = millis();
    uint8_t id = 0;
    bool idOk = readRegs(REG_PART_ID, &id, 1) && id == PART_ID_MAX30102;
    writeReg(REG_MODE, 0x40);  // reset
    delay(10);
    // Identify by writing a setting and reading it back (the part-id read is unreliable here).
    uint8_t check = 0;
    if (!writeReg(REG_LED_IR, 0x5A) || !readRegs(REG_LED_IR, &check, 1) || check != 0x5A) {
        Serial.printf("# MAX30102 not found at 0x57 (part id 0x%02X); SDA %d, SCL %d. Retrying.\n", id, PIN_SDA, PIN_SCL);
        scanBus();
        return false;
    }
    if (!idOk) Serial.printf("# Part id read as 0x%02X (expected 0x15); register test passed\n", id);
    // 4-sample averaging, FIFO rollover: 200 Hz / 4 = 50 Hz output.
    writeReg(REG_FIFO_CONFIG, (0b010 << 5) | 0x10);
    // ADC range 4096 nA, 200 samples/s, 411 us pulse (18-bit).
    writeReg(REG_SPO2_CONFIG, (0b01 << 5) | (0b010 << 2) | 0b11);
    writeReg(REG_LED_RED, 0x1F);  // about 6 mA
    writeReg(REG_LED_IR, 0x1F);
    writeReg(REG_FIFO_WR, 0);
    writeReg(REG_OVF, 0);
    writeReg(REG_FIFO_RD, 0);
    writeReg(REG_MODE, 0x03);  // SpO2 mode: red + infrared
    Serial.printf("# MAX30102 ready at 0x57 on SDA %d, SCL %d; 50 Hz red + IR\n", PIN_SDA, PIN_SCL);
    Serial.println("t_ms,red,ir");
    return true;
}

void setup() {
    Serial.begin(SERIAL_BAUD);
    delay(1500);  // give the USB serial port time to open
    Wire.begin(PIN_SDA, PIN_SCL);
    Wire.setClock(100000);
    Wire.setTimeOut(20);
    ready = startSensor();
}

void loop() {
    uint32_t now = millis();
    if (!ready) {
        if (now - lastAttemptAt >= 2000) ready = startSensor();
        return;
    }
    if (now - lastStatusAt >= 10000) {
        lastStatusAt = now;
        Serial.printf("# status: up %lu s, %lu samples, %lu FIFO overflows, %lu I2C retries, %lu sensor resets\n",
                      static_cast<unsigned long>(now / 1000), static_cast<unsigned long>(samples),
                      static_cast<unsigned long>(overflows), static_cast<unsigned long>(readFailures),
                      static_cast<unsigned long>(resets));
    }
    // A power dip resets the sensor to its defaults (mode 0): detect it and start again.
    if (now - lastModeCheckAt >= 500) {
        lastModeCheckAt = now;
        uint8_t mode = 0;
        if (readRegs(REG_MODE, &mode, 1) && mode != 0x03) {
            ++resets;
            Serial.printf("# Sensor reset itself (%lu so far): power dip; check VIN/GND solder joints\n",
                          static_cast<unsigned long>(resets));
            ready = startSensor();
            return;
        }
    }
    uint8_t ptr[3];  // write pointer, overflow counter, read pointer
    if (!readRegs(REG_FIFO_WR, ptr, 3)) {
        Serial.println("# MAX30102 read failed; reconnecting");
        ready = false;
        return;
    }
    overflows += ptr[1];
    int n = (ptr[0] - ptr[2]) & 0x1F;
    // Device time of the newest sample; older ones are 20 ms apart.
    for (int k = 0; k < n; ++k) {
        uint8_t b[6];
        if (!readRegs(REG_FIFO_DATA, b, 6)) return;
        uint32_t red = ((uint32_t(b[0]) << 16) | (uint32_t(b[1]) << 8) | b[2]) & 0x3FFFF;
        uint32_t ir = ((uint32_t(b[3]) << 16) | (uint32_t(b[4]) << 8) | b[5]) & 0x3FFFF;
        Serial.printf("%lu,%lu,%lu\n", static_cast<unsigned long>(now - (n - 1 - k) * 20),
                      static_cast<unsigned long>(red), static_cast<unsigned long>(ir));
        ++samples;
    }
    delay(5);
}
