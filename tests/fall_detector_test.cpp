#include <cassert>
#include <iostream>
#include <limits>
#include "../fall_detection/fall_detector.h"

struct Trace {
    FallDetector detector;
    uint32_t now = 0;
    int alerts = 0;

    void sample(float g, float dps = 0.0f) {
        alerts += detector.update(0, 0, g, dps, 0, 0, now) ? 1 : 0;
        now += 10;
    }
    void hold(float g, unsigned duration, float dps = 0.0f) {
        for (unsigned i = 0; i < duration; i += 10) sample(g, dps);
    }
    void impact() {
        hold(0.1f, 100);
        sample(3.5f);
        assert(detector.state == FallState::STILLNESS_WAIT);
    }
    void fall() {
        impact();
        hold(1.0f, 2100);
    }
};

int main() {
    { // First event must work before 30 seconds uptime; single-sample impact.
        Trace t;
        t.fall();
        assert(t.alerts == 1);
        assert(t.detector.peakImpactG == 3.5f);
        assert(t.detector.state == FallState::COOLDOWN);
        t.hold(1, 100);
        t.hold(0.1f, 100);
        t.sample(4);
        t.hold(1, 2100);
        assert(t.alerts == 1);
        t.hold(1, ALERT_COOLDOWN_MS);
        t.fall();
        assert(t.alerts == 2);
    }
    { // Stationary, ordinary movement and an isolated tap are not falls.
        Trace t;
        t.hold(1, 3000);
        for (int i = 0; i < 100; ++i) {
            t.sample(0.8f, 50);
            t.sample(1.3f, 60);
        }
        t.sample(3.5f);
        t.hold(1, 3000);
        assert(t.alerts == 0);
    }
    { // A low-g glitch shorter than FREEFALL_MIN_MS is rejected.
        Trace t;
        t.hold(0.1f, FREEFALL_MIN_MS - 10);
        t.sample(3.5f);
        t.hold(1, 3000);
        assert(t.alerts == 0);
    }
    { // Impact may arrive after leaving low-g.
        Trace t;
        t.hold(0.1f, 100);
        t.hold(1, 200);
        t.sample(3.5f);
        t.hold(1, 2100);
        assert(t.alerts == 1);
    }
    { // An expired impact window cannot trigger later.
        Trace t;
        t.hold(0.1f, 100);
        t.hold(1, 600);
        t.sample(3.5f);
        t.hold(1, 3000);
        assert(t.alerts == 0);
    }
    { // Rotation at constant acceleration magnitude is not stillness.
        Trace t;
        t.impact();
        t.hold(1, CONFIRM_WINDOW_MS + 100, 200); // 200 dps > STILLNESS_GYRO_DPS (150)
        t.hold(1, 3000);
        assert(t.alerts == 0);
        assert(t.detector.state == FallState::NORMAL);
    }
    { // Constant low acceleration is not stillness either.
        Trace t;
        t.impact();
        t.hold(0.5f, CONFIRM_WINDOW_MS + 100); // |0.5-1.0|=0.5 > STILLNESS_ACCEL_TOLERANCE_G (0.4)
        t.hold(1, 3000);
        assert(t.alerts == 0);
    }
    { // Stillness must be continuous, starting after motion stops.
        Trace t;
        t.impact();
        t.hold(1, STILLNESS_DURATION_MS - 10); // just under the threshold — no detection
        t.sample(1, 200);                      // interrupt (200 dps > STILLNESS_GYRO_DPS)
        t.hold(1, STILLNESS_DURATION_MS - 10); // reset again — still no detection
        assert(t.alerts == 0);
        t.hold(1, STILLNESS_DURATION_MS + 20); // full continuous window — detected
        assert(t.alerts == 1);
    }
    { // A missing sample interval must not bridge free-fall into impact.
        Trace t;
        t.sample(0.1f);
        t.now += 500;
        t.sample(3.5f);
        t.hold(1, 3000);
        assert(t.alerts == 0);
    }
    { // Nor may a sample gap bridge the stillness timer.
        Trace t;
        t.impact();
        t.hold(1, STILLNESS_DURATION_MS - 10); // just under threshold — no detection yet
        t.now += 2000;                         // gap > MAX_SAMPLE_GAP_MS cancels candidate
        t.hold(1, 3000);
        assert(t.alerts == 0);
    }
    { // Explicit I2C faults and invalid values cancel candidates.
        Trace t;
        t.impact();
        t.detector.resetCandidate();
        t.hold(1, 3000);
        assert(t.alerts == 0);
        t.impact();
        t.sample(std::numeric_limits<float>::quiet_NaN());
        t.hold(1, 3000);
        assert(t.alerts == 0);
        t.fall();
        t.detector.resetCandidate();
        assert(t.detector.state == FallState::COOLDOWN);
    }
    { // Millisecond rollover during a fall and cooldown.
        Trace t;
        t.now = UINT32_MAX - 1000U;
        t.fall();
        assert(t.alerts == 1);
        t.hold(1, ALERT_COOLDOWN_MS);
        t.fall();
        assert(t.alerts == 2);
    }
    { // Reject abnormally long low-g periods.
        Trace t;
        t.hold(0.1f, FREEFALL_MAX_MS + 20);
        t.sample(3.5f);
        t.hold(1, 3000);
        assert(t.alerts == 0);
    }
    std::cout << "13 fall detector scenarios passed\n";
}
