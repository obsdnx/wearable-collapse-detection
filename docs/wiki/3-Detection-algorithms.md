# 3. Detection algorithms

[← Home](Home.md)

Two detectors run on every sample; both use orientation-independent quantities, so the
sensor can be mounted any way round.

## Rule-based detector (`fall_detector.h`)

A state machine: NORMAL → FREEFALL → IMPACT_WAIT → STILLNESS_WAIT → COOLDOWN.

1. **Low g:** |a| < 0.9 g for ≥ 20 ms (at most 1 s).
2. **Impact:** |a| ≥ 2.5 g within 500 ms.
3. **Stillness:** ||a| − 1| ≤ 0.2 g and |ω| ≤ 20 °/s for 2 s, finished within 5 s of the impact.
4. **Alert**, then a 30 s cooldown.

Why: real and practice falls rarely show a long free fall (Bagalà 2012: threshold methods
averaged 57% sensitivity on real falls), so the low-g stage is loose; the stillness stage
is what rejects hard sit-downs (up to 13 g) and dropped devices.

## On-device AI (`ai_detector.h`, `fall_model.h`)

* **Stage A:** the largest acceleration peak ≥ 1.8 g within 2.5 s of crossing it; at least
  5 s between candidates.
* **Stage B:** 6 s after the peak, ten features from a 9.8 s ring buffer (24 KB), counted
  in samples at 104 Hz exactly as in training: peak |a|, minimum and time below 0.8 g before
  the peak, impact sharpness, rotation at impact, movement before, and movement, rotation,
  stillness fraction and **tilt change** after.
* Tilt change: angle between the mean acceleration vector 2.5–1 s before and 1.5–6 s after
  the peak, θ = arccos(a_pre · a_post / (|a_pre| |a_post|)).
* **Classifier:** depth-4 decision tree (13 leaves) trained on SisFall, exported to C by
  `tools/export_tree.py`. 0.56 ms per decision on the ESP32.

What it relies on (random-forest importance): tilt change 48%, rotation after 17%, movement
after 13%, stillness 10%, impact strength 3% — a fall is recognised by what happens *after*
the impact.

## Verification

* `tests/fall_detector_test.cpp`: 13 rule scenarios. `tests/ai_detector_test.cpp`: 6 AI scenarios.
* `tools/check_ai_port.py`: replays recordings through the C++ AI and compares with Python
  (12/12 verdicts identical, features within 0.02%).
* Boot self-test on the device classifies a synthetic fall.
