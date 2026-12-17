// Replays recorded samples through the firmware's FallDetector on the Mac.
// stdin: "t_ms ax ay az gx gy gz" per line. stdout: "<furthest stage> <falls>".
// Stages: 0 no low-g, 1 low-g too short, 2 no impact, 3 impact but not still, 4 fall.
#include <cstdio>
#include "fall_detector.h"

int main() {
    FallDetector detector;
    unsigned long t;
    float ax, ay, az, gx, gy, gz;
    int furthest = 0, falls = 0;
    while (std::scanf("%lu %f %f %f %f %f %f", &t, &ax, &ay, &az, &gx, &gy, &gz) == 7) {
        bool fall = detector.update(ax, ay, az, gx, gy, gz, static_cast<uint32_t>(t));
        int stage = fall                                    ? 4
                    : detector.state == FallState::COOLDOWN ? 0
                                                            : static_cast<int>(detector.state);
        falls += fall;
        if (stage > furthest) furthest = stage;
    }
    std::printf("%d %d\n", furthest, falls);
    return 0;
}
