# Plan: fall detection (SIoT coursework) — deadline Wed 16 Dec 2026

Tick a box when its "Done" line is true.
**You** = needs your hands or the sensor. **Claude** = Claude does it.

**Not built (Future Work in the report):** heart rate, barometer, LoRa, binary payload, TLS,
battery circuit.

---

## Sun 13 Dec — build the wearable

Design: elastic running belt holding the main case (ESP32 + IMU 1 at the waist) and a
power bank. IMU 2 on a ~50 cm cable to a Velcro strap on the thigh. Both IMUs on one I2C
bus: IMU 1 = 0x6B (as now), IMU 2 = 0x6A.

- [ ] **H1. Set IMU 2 address** (You, 10 min). Find the pin marked SDO, SA0 or AD0 on IMU 2.
  Connect it to GND. Done: you know which pin it is.
- [ ] **H2. Breadboard test** (You wire, Claude writes the scanner, 10 min).
  Done: I2C scanner prints both 0x6A and 0x6B.
- [ ] **H3. Two-IMU firmware + recorder** (Claude). Stream both IMUs; detection keeps using the
  waist IMU. Done: tests pass; both IMUs show in recordings.
- [ ] **H4. Solder the main board** (You, ~1 h). ESP32 on female headers, IMU 1 soldered flat,
  4-pin socket (3V3, GND, SDA, SCL) for IMU 2. Done: H2 scanner still finds both.
- [ ] **H5. Solder the IMU 2 cable** (You, 30 min). ~50 cm, heat-shrink every joint, twist SDA
  with GND. Done: H2 scanner still finds both.
- [ ] **H6. Cases** (You, ~1 h design). Main box: screw bosses (board can't move), USB opening,
  belt slot, X/Y/Z arrows. Small IMU 2 case with a strap slot. One print, no redesigns.
  Done: printing. Backup: tape boards firmly inside small boxes.
- [ ] **H7. Wear test** (You, 10 min). Belt on, thigh strap on, stream with `tools/collect.py`.
  Done: both IMUs move correctly when you walk.

## Mon 14 Dec — record + results

Record in batches: one recording per activity with 10 repeats, pressing
**Mark moment** at each repeat. 8 recordings instead of 80.

- [ ] **A1. Falls** (You). `fall_forward`, `fall_backward`, `fall_side`, `slow_collapse` × 10, onto a mattress.
- [ ] **A2. Non-falls** (You). `walking`, `sit_down_hard`, `lie_down`, `device_drop` × 10.
- [ ] **A3. `daily_living`** (You). 15 minutes of normal activity in one recording.
- [ ] **A4. Second person** (You, optional). 3–5 per activity.
- [ ] **A5. Results** (Claude). Split batches at the marks, threshold baseline, ML table,
  1 IMU vs 2 IMUs, confusion matrix, false alarms per hour, figures in `docs/figures/`.
- [ ] **Claude in parallel:** `docs/payload.md`, `docs/security.md`, report draft.

## Tue 15 Dec — report + video

- [ ] **R1. Edit the report draft** (You). Template order.
- [ ] **R2. Photos** (You, 30 min). Boards, cases, worn on the body, collection page.
- [ ] **R3. Film + edit the video** (You). Ignored drop/sit, then a detected fall onto a mattress.

## Wed 16 Dec — final checks, push code, submit.
