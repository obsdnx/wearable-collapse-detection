#pragma once
#include <cmath>
#include <cstdint>
#include "config.h"

enum class FallState { NORMAL, FREEFALL, IMPACT_WAIT, STILLNESS_WAIT, COOLDOWN };

// Pure logic: acceleration in g, angular speed in degrees/s, explicit clock in ms.
class FallDetector {
public:
    FallState state = FallState::NORMAL;
    float accelerationG = 1.0f;
    float angularSpeedDps = 0.0f;
    float peakImpactG = 0.0f;

    // Bad/missing sensor data must never count as free-fall or stillness.
    // Keep any active cooldown so a sensor fault cannot create duplicate alerts.
    void resetCandidate() {
        if (state != FallState::COOLDOWN) state = FallState::NORMAL;
        stillnessStarted = false;
        haveSample = false;
    }

    bool update(float ax, float ay, float az, float gx, float gy, float gz,
                uint32_t now) {
        accelerationG = std::sqrt(ax*ax + ay*ay + az*az);
        angularSpeedDps = std::sqrt(gx*gx + gy*gy + gz*gz);
        if (!std::isfinite(accelerationG) || !std::isfinite(angularSpeedDps)) {
            resetCandidate();
            return false;
        }
        if (haveSample && uint32_t(now - lastSampleAt) > MAX_SAMPLE_GAP_MS) {
            resetCandidate();
        }
        haveSample = true;
        lastSampleAt = now;

        if (state == FallState::COOLDOWN) {
            if (uint32_t(now - stateEnteredAt) < ALERT_COOLDOWN_MS) return false;
            state = FallState::NORMAL;
        }

        switch (state) {
            case FallState::NORMAL:
                if (accelerationG < FREEFALL_THRESHOLD_G) {
                    state = FallState::FREEFALL;
                    stateEnteredAt = now;
                    peakImpactG = 0.0f;
                }
                break;
            case FallState::FREEFALL:
                if (uint32_t(now - stateEnteredAt) > FREEFALL_MAX_MS) {
                    state = FallState::NORMAL;
                } else if (accelerationG >= FREEFALL_THRESHOLD_G) {
                    if (uint32_t(now - stateEnteredAt) < FREEFALL_MIN_MS) {
                        state = FallState::NORMAL;
                    } else {
                        state = FallState::IMPACT_WAIT;
                        stateEnteredAt = now;
                        // The first sample leaving low-g may already be the impact.
                        if (accelerationG >= IMPACT_THRESHOLD_G) beginImpact(now);
                    }
                }
                break;
            case FallState::IMPACT_WAIT:
                if (uint32_t(now - stateEnteredAt) > IMPACT_WINDOW_MS) {
                    state = FallState::NORMAL;
                } else if (accelerationG >= IMPACT_THRESHOLD_G) {
                    beginImpact(now);
                }
                break;
            case FallState::STILLNESS_WAIT:
                if (uint32_t(now - stateEnteredAt) > CONFIRM_WINDOW_MS) {
                    state = FallState::NORMAL;
                    stillnessStarted = false;
                    break;
                }
                if (accelerationG > peakImpactG) peakImpactG = accelerationG;
                if (std::fabs(accelerationG - 1.0f) <= STILLNESS_ACCEL_TOLERANCE_G &&
                    angularSpeedDps <= STILLNESS_GYRO_DPS) {
                    if (!stillnessStarted) {
                        stillnessStarted = true;
                        stillSince = now;
                    }
                    if (uint32_t(now - stillSince) >= STILLNESS_DURATION_MS) {
                        state = FallState::COOLDOWN;
                        stateEnteredAt = now;
                        return true;
                    }
                } else {
                    stillnessStarted = false;
                }
                break;
            case FallState::COOLDOWN:
                break;
        }
        return false;
    }

    const char* stateName() const {
        switch (state) {
            case FallState::NORMAL: return "NORMAL";
            case FallState::FREEFALL: return "FREEFALL";
            case FallState::IMPACT_WAIT: return "IMPACT_WAIT";
            case FallState::STILLNESS_WAIT: return "STILLNESS_WAIT";
            case FallState::COOLDOWN: return "COOLDOWN";
        }
        return "UNKNOWN";
    }

    uint32_t stillnessMs(uint32_t now) const {
        return state == FallState::STILLNESS_WAIT && stillnessStarted
            ? uint32_t(now - stillSince) : 0U;
    }

    uint32_t cooldownRemainingMs(uint32_t now) const {
        uint32_t elapsed = now - stateEnteredAt;
        return state == FallState::COOLDOWN && elapsed < ALERT_COOLDOWN_MS
            ? ALERT_COOLDOWN_MS - elapsed : 0U;
    }

private:
    uint32_t stateEnteredAt = 0;
    uint32_t lastSampleAt = 0;
    uint32_t stillSince = 0;
    bool haveSample = false;
    bool stillnessStarted = false;

    void beginImpact(uint32_t now) {
        state = FallState::STILLNESS_WAIT;
        stateEnteredAt = now;
        peakImpactG = accelerationG;
        stillnessStarted = false;
    }
};
