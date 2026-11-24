#pragma once
#include <Arduino.h>
#include "config.h"

// Local alarm only; no networking or delays in the sampling path.
class FallAlarm {
public:
    void begin() {
#if PIN_BUZZER >= 0
        pinMode(PIN_BUZZER, OUTPUT);
        digitalWrite(PIN_BUZZER, LOW);
#endif
#if PIN_STATUS_LED >= 0
        pinMode(PIN_STATUS_LED, OUTPUT);
        digitalWrite(PIN_STATUS_LED, LOW);
#endif
    }

    void trigger(uint32_t now, float peakG) {
        active = true;
        startedAt = now;
        Serial.printf("# POSSIBLE FALL DETECTED,t_ms=%lu,peak_g=%.2f\n",
                      static_cast<unsigned long>(now), peakG);
        update(now);
    }

    void update(uint32_t now) {
        if (active && uint32_t(now - startedAt) >= ALARM_DURATION_MS) active = false;
#if PIN_BUZZER >= 0
        digitalWrite(PIN_BUZZER, active && ((now - startedAt) % 400U < 200U) ? HIGH : LOW);
#endif
#if PIN_STATUS_LED >= 0
        digitalWrite(PIN_STATUS_LED, active ? HIGH : LOW);
#endif
    }

private:
    bool active = false;
    uint32_t startedAt = 0;
};
