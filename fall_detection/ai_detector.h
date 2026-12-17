#pragma once
#include <cmath>
#include <cstdint>
#include "fall_model.h"

// On-device copy of tools/fall_model.py, running beside the rule-based detector.
// Stage A: the largest acceleration peak >= 1.8 g within 2.5 s of crossing it.
// Stage B: 6 s after that peak, compute the training features and run the tree.
// Windows are counted in samples at the training rate of 104 Hz.
class AiDetector {
public:
    struct Result {
        bool fall;
        uint32_t peakMs;
        float f[AI_FEATURE_COUNT];
    };

    void reset() {
        count = 0;
        peak = -1;
        lastPeak = -SEPARATION;
    }

    // Returns true when a candidate has just been classified (details in result()).
    bool update(float ax, float ay, float az, float gx, float gy, float gz, uint32_t now) {
        if (count > 0 && uint32_t(now - lastMs) > MAX_GAP_MS) reset(); // never bridge gaps
        lastMs = now;
        int32_t i = count++;
        Sample &s = buf[i % N];
        s.ax = ax;
        s.ay = ay;
        s.az = az;
        s.mag = std::sqrt(ax * ax + ay * ay + az * az);
        s.wmag = std::sqrt(gx * gx + gy * gy + gz * gz);
        s.ms = now;

        if (peak < 0) {
            if (s.mag >= CANDIDATE_G && i >= PRE && i - lastPeak >= SEPARATION) {
                peak = i;
                searchEnd = i + PEAK_SEARCH;
            }
        } else if (i <= searchEnd && s.mag > at(peak).mag) {
            peak = i;
        }
        if (peak >= 0 && i == peak + POST) {
            classify(peak);
            lastPeak = peak;
            peak = -1;
            return true;
        }
        return false;
    }

    const Result &result() const { return last; }

private:
    static constexpr int32_t PRE = 260;         // 2.5 s of history before the peak
    static constexpr int32_t POST = 624;        // 6 s after the peak
    static constexpr int32_t N = 1024;          // ring buffer, > PRE + POST
    static constexpr int32_t PEAK_SEARCH = 260; // 2.5 s to find the local maximum
    static constexpr int32_t SEPARATION = 520;  // 5 s between candidates
    static constexpr float CANDIDATE_G = 1.8f;
    static constexpr uint32_t MAX_GAP_MS = 100;
    static constexpr float FS = 104.0f;

    struct Sample {
        float ax, ay, az, mag, wmag;
        uint32_t ms;
    };
    Sample buf[N];
    int32_t count = 0, peak = -1, lastPeak = -SEPARATION, searchEnd = 0;
    uint32_t lastMs = 0;
    Result last{};

    const Sample &at(int32_t i) const { return buf[i % N]; }

    // Same windows as fall_model.window(): [i + int(start_s * 104), i + int(end_s * 104)).
    void classify(int32_t i) {
        float *f = last.f;
        f[AI_PEAK_G] = at(i).mag;

        float minPre = 1e9f;
        for (int32_t k = i - 104; k < i; ++k) minPre = std::fmin(minPre, at(k).mag);
        f[AI_MIN_PRE_G] = minPre;

        int run = 0, best = 0;
        for (int32_t k = i - 156; k < i; ++k) {
            run = at(k).mag < 0.8f ? run + 1 : 0;
            if (run > best) best = run;
        }
        f[AI_LOW_MS] = best / FS * 1000.0f;

        float jerk = 0, gyroPeak = 0;
        for (int32_t k = i - 52; k < i + 52; ++k) {
            if (k > i - 52) jerk = std::fmax(jerk, std::fabs(at(k).mag - at(k - 1).mag));
            gyroPeak = std::fmax(gyroPeak, at(k).wmag);
        }
        f[AI_JERK_GPS] = jerk * FS;
        f[AI_GYRO_PEAK_DPS] = gyroPeak;
        f[AI_PRE_STD_G] = stdMag(i - 260, i - 52);

        float gyroSum = 0;
        int still = 0;
        for (int32_t k = i + 104; k < i + 624; ++k) {
            gyroSum += at(k).wmag;
            still += std::fabs(at(k).mag - 1.0f) < 0.15f && at(k).wmag < 20.0f;
        }
        f[AI_POST_STD_G] = stdMag(i + 104, i + 624);
        f[AI_POST_GYRO_DPS] = gyroSum / 520.0f;
        f[AI_POST_STILL_FRAC] = still / 520.0f;

        float b[3] = {0, 0, 0}, a[3] = {0, 0, 0};
        meanAcc(i - 260, i - 104, b);
        meanAcc(i + 156, i + 624, a);
        float dot = b[0] * a[0] + b[1] * a[1] + b[2] * a[2];
        float norms = std::sqrt(b[0] * b[0] + b[1] * b[1] + b[2] * b[2]) *
                          std::sqrt(a[0] * a[0] + a[1] * a[1] + a[2] * a[2]) +
                      1e-9f;
        float c = std::fmax(-1.0f, std::fmin(1.0f, dot / norms));
        f[AI_TILT_CHANGE_DEG] = std::acos(c) * 57.29578f;

        last.peakMs = at(i).ms;
        last.fall = aiTreePredictsFall(f);
    }

    float stdMag(int32_t from, int32_t to) const { // population std (two-pass), like numpy
        float n = float(to - from), mean = 0, sq = 0;
        for (int32_t k = from; k < to; ++k) mean += at(k).mag;
        mean /= n;
        for (int32_t k = from; k < to; ++k) sq += (at(k).mag - mean) * (at(k).mag - mean);
        return std::sqrt(sq / n);
    }

    void meanAcc(int32_t from, int32_t to, float out[3]) const {
        for (int32_t k = from; k < to; ++k) {
            out[0] += at(k).ax;
            out[1] += at(k).ay;
            out[2] += at(k).az;
        }
        for (int j = 0; j < 3; ++j) out[j] /= float(to - from);
    }
};
