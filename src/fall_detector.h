#pragma once
#include <Arduino.h>
#include "config.h"

enum class FallState {
    NORMAL,
    FREEFALL,
    IMPACT_WAIT,
    STILLNESS_WAIT,
    FALL_CONFIRMED,
};

struct FallDetector {
    FallState state = FallState::NORMAL;
    uint32_t stateEnteredAt = 0;
    float prevMag = 1.0f;
    uint32_t lastAlertAt = 0;

    // Returns true if a new fall event is confirmed this call.
    bool update(float ax, float ay, float az) {
        float mag = sqrtf(ax*ax + ay*ay + az*az);
        uint32_t now = millis();
        bool confirmed = false;

        switch (state) {
            case FallState::NORMAL:
                if (mag < FREEFALL_THRESHOLD_G) {
                    state = FallState::FREEFALL;
                    stateEnteredAt = now;
                }
                break;

            case FallState::FREEFALL:
                if (mag >= FREEFALL_THRESHOLD_G) {
                    // Free-fall ended too soon — false trigger (e.g. putting device down)
                    if ((now - stateEnteredAt) < FREEFALL_MIN_MS) {
                        state = FallState::NORMAL;
                        break;
                    }
                    // Free-fall long enough → wait for impact
                    state = FallState::IMPACT_WAIT;
                    stateEnteredAt = now;
                }
                break;

            case FallState::IMPACT_WAIT:
                if ((now - stateEnteredAt) > IMPACT_WINDOW_MS) {
                    // No impact arrived in time → not a fall
                    state = FallState::NORMAL;
                    break;
                }
                if (mag > IMPACT_THRESHOLD_G) {
                    state = FallState::STILLNESS_WAIT;
                    stateEnteredAt = now;
                }
                break;

            case FallState::STILLNESS_WAIT:
                if (fabsf(mag - prevMag) < STILLNESS_THRESHOLD_G) {
                    if ((now - stateEnteredAt) >= STILLNESS_DURATION_MS) {
                        state = FallState::FALL_CONFIRMED;
                    }
                } else {
                    // Movement resumed — reset stillness timer
                    stateEnteredAt = now;
                }
                break;

            case FallState::FALL_CONFIRMED:
                if ((now - lastAlertAt) >= ALERT_COOLDOWN_MS) {
                    lastAlertAt = now;
                    confirmed = true;
                }
                state = FallState::NORMAL;
                break;
        }

        prevMag = mag;
        return confirmed;
    }

    const char* stateName() const {
        switch (state) {
            case FallState::NORMAL:         return "NORMAL";
            case FallState::FREEFALL:       return "FREEFALL";
            case FallState::IMPACT_WAIT:    return "IMPACT_WAIT";
            case FallState::STILLNESS_WAIT: return "STILLNESS_WAIT";
            case FallState::FALL_CONFIRMED: return "FALL_CONFIRMED";
        }
        return "?";
    }
};
