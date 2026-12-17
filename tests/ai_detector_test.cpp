// Scenarios for the on-device AI (fall_detection/ai_detector.h); no hardware needed.
//   c++ -std=c++17 -Wall -Wextra -Werror tests/ai_detector_test.cpp -o /tmp/ai_test && /tmp/ai_test
#include <cassert>
#include <cmath>
#include <iostream>
#include "../fall_detection/ai_detector.h"

struct Run {
    AiDetector ai;
    uint32_t now = 0;
    int decisions = 0, falls = 0;
    float lastPeakG = 0;

    void sample(float ax, float ay, float az, float gyro) {
        if (ai.update(ax, ay, az, gyro, 0, 0, now)) {
            ++decisions;
            falls += ai.result().fall;
            lastPeakG = ai.result().f[AI_PEAK_G];
        }
        now += 10;
    }
    void upright(int n) { // standing with gentle sway (realistic, not perfectly still)
        for (int k = 0; k < n; ++k)
            sample(0.05f * std::sin(k * 0.3f), 0, 1 + 0.05f * std::cos(k * 0.2f), 5);
    }
    void walking(int n) {
        for (int k = 0; k < n; ++k)
            sample(0.3f * std::sin(k * 0.6f), 0, 1 + 0.4f * std::sin(k * 1.2f), 60);
    }
    void lying(int n) {
        for (int k = 0; k < n; ++k) sample(1, 0, 0, 0);
    }
    void impact(float g) { sample(0, 0, g, 200); }
};

int main() {
    static Run fall, stumble, normal, gap, twoPeaks, separated; // static: 24 KB ring buffers

    // Upright, impact, then lying still for 7 s: a fall.
    fall.upright(300);
    fall.impact(3.5f);
    fall.lying(700);
    assert(fall.decisions == 1 && fall.falls == 1);

    // Impact but the person stays upright and keeps moving: not a fall.
    stumble.upright(300);
    stumble.impact(3.5f);
    stumble.walking(700);
    assert(stumble.decisions == 1 && stumble.falls == 0);

    // Walking never reaches 1.8 g: no candidate, no decision.
    normal.walking(3000);
    assert(normal.decisions == 0);

    // A sample gap after the impact cancels the candidate (never judged on missing data).
    gap.upright(300);
    gap.impact(3.5f);
    gap.lying(100);
    gap.now += 500;
    gap.lying(700);
    assert(gap.decisions == 0);

    // Two peaks 1 s apart are one event, judged at the larger one.
    twoPeaks.upright(300);
    twoPeaks.impact(2.5f);
    twoPeaks.upright(100);
    twoPeaks.impact(4.0f);
    twoPeaks.lying(700);
    assert(twoPeaks.decisions == 1 && std::fabs(twoPeaks.lastPeakG - 4.0f) < 1e-4f);

    // A second impact 3 s later (inside the 5 s separation) is not a new candidate.
    separated.upright(300);
    separated.impact(3.5f);
    separated.lying(300);
    separated.impact(3.0f);
    separated.lying(700);
    assert(separated.decisions == 1);

    std::cout << "6 AI detector scenarios passed\n";
    return 0;
}
