// Runs the on-device AI (fall_detection/ai_detector.h) over a recording on the Mac.
// stdin: "t_ms ax ay az gx gy gz" per line. stdout per classified candidate:
// "<peak t_ms> <fall 0/1> <10 features>".
#include <cstdio>
#include "ai_detector.h"

static AiDetector ai;  // large ring buffer: keep it off the stack

int main() {
    unsigned long t;
    float ax, ay, az, gx, gy, gz;
    while (std::scanf("%lu %f %f %f %f %f %f", &t, &ax, &ay, &az, &gx, &gy, &gz) == 7) {
        if (ai.update(ax, ay, az, gx, gy, gz, static_cast<uint32_t>(t))) {
            const AiDetector::Result& r = ai.result();
            std::printf("%lu %d", static_cast<unsigned long>(r.peakMs), r.fall ? 1 : 0);
            for (float v : r.f) std::printf(" %.6f", v);
            std::printf("\n");
            std::fflush(stdout);  // live use: deliver each decision immediately
        }
    }
    return 0;
}
