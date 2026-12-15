# Report notes: design decisions and justification

Bullet notes for the DESE71003 report. Each decision: **choice** — alternatives — why — evidence — trade-off.
Numbers come from our own recordings (LSM6DSOX, from 14 Dec 2026) and the cited papers.

## 1. Problem and goal
- Gap: a CGM warns about low glucose but cannot tell whether the person has **collapsed** or responded; follower apps (Dexcom Follow, LibreLinkUp) send glucose alarms, not "collapsed and not responding".
- Goal: a wearable that detects a **collapse** (fall/slump, then lying still) and could raise help.
- Hypoglycaemia < 70 mg/dL (3.9 mmol/L); severe < 54 mg/dL (3.0 mmol/L) can cause confusion, seizures and loss of consciousness.
- Hypoglycaemia unawareness: frequent lows can remove warning signs (e.g. tremor), so collapse detection is the safety net.
- Scope: coursework prototype, **not a medical device**; does not detect hypoglycaemia itself and must not replace CGM alarms.

## 2. System architecture
- **Choice:** detection on the **ESP32**; Wi-Fi TCP stream (port 8765) to a **local Mac recorder**; no cloud.
- Why on-device: works when Wi-Fi drops, no network latency in the safety path, less data leaves the device.
- Why local storage: health data stays on the Mac, recordings are gitignored. The tennis report found the same: local InfluxDB avoided ~3 s gaps seen with cloud.
- Network: iPhone hotspot first, then **home Wi-Fi**. ESP32 is **2.4 GHz only**; the hotspot needs Maximise Compatibility. The firmware's Wi-Fi scan showed the hotspot was **not visible** to the ESP32; home Wi-Fi connected.
- Wi-Fi join: the router rejects the first 1–2 attempts; retry interval cut from 10 s to 3 s → connected ~13.5 s after power-on (was ~20 s).
- Diagnostics added: boot Wi-Fi scan, plain-language failure reasons, `# status` line every 10 s with last reset reason (e.g. BROWNOUT), status LED patterns.
- Robustness: Wi-Fi starts even with no IMU; recorder reconnects automatically; event counter repeated in every sample so a missed `fall=1` sample is recovered.
- Trade-off: stream is unencrypted — trusted local network only.

## 3. Sensor choice
- **Choice:** Adafruit **LSM6DSOX + LIS3MDL** (STEMMA QT).
- Alternatives: LSM6DS3 (used first, **burned out**; its recordings excluded), MPU6050 (supported as backup), BNO085 (HUNCH report: drift-free orientation but ~30 mA and ~half that project's budget — not needed because falls need **tilt from gravity**, not heading).
- Ranges ±8 g / ±2000 °/s; **no axis clipping** in 57,392 LSM6DSOX samples.
- ~104 Hz: hypoglycaemic tremor 4–14 Hz → ≥ 28 Hz by Nyquist; impacts last ~10–50 ms → several samples per impact. SisFall paper: a 5 Hz low-pass kept enough information for falls.
- Firmware auto-detects LSM6DS3/LSM6DS3TR-C/LSM6DSOX/MPU6050/6500/9250.

## 4. Sensor placement
- **Choice:** **waist / belt**.
- Evidence: best published results use the trunk — Bourke rules (trunk), SisFall (waist, belt buckle), FARSEEING 143 real falls (lower back). A commercial **pendant** caught ~94% of simulated but **25% of real falls**. HUNCH: sitting detection failed from the upper back; they concluded vertical motion should come from the belt.
- Alternatives: clipped short pendant (close to waist if it cannot swing); wrist (many fall false alarms, but needed for tremor/heart rate); thigh (best second sensor for sitting vs lying — planned, not built).
- Rule: same position and orientation every time.

## 5. Detection algorithm (rules, on the ESP32)
- Pipeline: low-g → impact (≥ 2.5 g within 500 ms) → **stillness** (within 0.2 g of 1 g, < 20 °/s, for 2 s, within 5 s of impact) → alert → **30 s cooldown**.
- Free-fall stage relaxed from 0.5 g / 80 ms to **0.9 g / 20 ms**:
  - Bagalà 2012 (29 real falls): 13 threshold methods averaged 57.0% sensitivity / 83.0% specificity; free-fall-based variants ~12–19% specificity, 22–85 false alarms/day.
  - Own falls: backward falls only dipped to ~0.55 g; sideways falls barely felt light.
  - 40 own recordings: new setting caught 2 fall recordings vs 1 for the original, **0 false alarms** either way.
- Stillness stage is essential: a hard sit-down reached the impact stage (3.0 g); device drops hit 5–10 g; LSM6DS3 data saw sitting peaks up to 13.2 g.
- Safety: sensor faults or gaps > 100 ms cancel a candidate; low-g longer than 1 s rejected.
- Validation: 13 C++ unit scenarios; replay tool runs recordings through the same detector code.

## 6. Data collection method
- Recording page: label, "Is this a fall?", notes, live graph, device messages, auto-reconnect, gap counting (`gap_ms`); fall buttons set 20 s auto-stop; Mark button.
- Lessons: most fall recordings were **stopped manually 2–5 s after impact** or showed movement afterwards (50–350 °/s vs ~4–10 °/s when truly still); falls ~10 s apart fell **inside the 30 s cooldown**; LSM6DS3 data excluded after the sensor change.
- Ethics: falls only onto a mattress, self-testing only.
- Data: 42 LSM6DSOX recordings (40 usable: 25 fall, 15 normal); 158 s walking recording with 0 gaps at ~105 Hz.

## 7. Machine learning
- **Why SisFall:** own data had only 2–4 falls with stillness. SisFall: **38 people (15 aged 60–75), 1,798 falls, 2,706 ADLs**, waist-worn, includes **fainting falls**. Own recordings kept as the unseen test set.
- Conversion: raw counts → g (±16 g, 13-bit) and °/s (±2000, 16-bit); 200 → 104 Hz.
- Two stages (like the tennis report): Stage A peaks ≥ 1.8 g (keeps 99.8% of SisFall falls); Stage B classifier on 10 **orientation-independent** features.
- Validation: GroupKFold by person (test people never seen in training).
- SisFall results: random forest 99.2% falls caught / 99.3% ADLs ignored; decision tree (depth 4) 99.2% / 99.1%; impact-only 92.0% / 90.4%; elderly ADLs 99.5% ignored.
- Own recordings (18 falls, 13 normal recordings): rules 2/18, 0/13 false alarms; random forest 10/18, 1/13; tree 11/18, 2/13; impact-only 16/18, 2/13.
- Feature importance: tilt change 48%, rotation after impact 17%, movement after 13%, stillness 10%, impact strength 3%.
- Misses: tilt change only ~10–35° (SisFall falls ~60–120°) and movement afterwards. False alarms: device drops (absent from SisFall).

## 7b. AI running on the ESP32
- **Choice:** the depth-4 tree (13 leaves) exported to C (`fall_model.h`, generated by `tools/export_tree.py`), with the 10 features computed on the device (`ai_detector.h`). Runs **beside** the rules as a second opinion; prints `# AI: FALL` / `# AI: not a fall` ~6 s after each candidate impact.
- Why a tree, not the forest: same SisFall accuracy, a handful of comparisons, no library, ~24 KB RAM (9.8 s ring buffer). Firmware RAM use 22%.
- Online design: candidate = largest peak ≥ 1.8 g within 2.5 s of crossing; ≥ 5 s between candidates; windows counted in samples at 104 Hz, identical to training.
- **Port verified:** C++ vs Python on our recordings — **12/12 verdicts identical**, largest feature difference 0.02%.
- Online replay of our short recordings: falls detected in 4 recordings, **0/13 false alarms**. Many recordings stop < 6 s after the impact or start < 2.5 s before it, so the online AI cannot judge them; on a continuously running device that history always exists.
- Speed: one decision (features + tree) takes **0.56 ms** on the ESP32 (measured with `micros()`); sampling stays at ~101 Hz, longest sample interval 19 ms over 90 s.
- Boot self-test: a synthetic fall is classified at start-up (`# AI self-test: PASS`), proving the model loaded correctly.
- Tests: 6 C++ scenarios (fall, impact while staying upright, walking, sample gap, merged peaks, candidate separation); CI runs them with the 13 rule-detector scenarios and builds the firmware for both boards on every push.
- Trade-off: decision only after 6 s (needs the post-impact stillness/tilt); acceptable for an alert that then waits for an "Are you OK?" response.

## 8. Power
- Power banks switch off at low current → Wi-Fi modem sleep disabled (steady ~100 mA, also steadier streaming).
- Firmware reports `BROWNOUT` resets when the supply is insufficient.
- 500 mAh LiPo (~400 mAh usable): Wi-Fi streaming ~4–5 h; BLE ~13–25 h; radio only for alerts ~1.5–3 days.
- Never connect a LiPo directly to the dev board (no charger). Future: XIAO ESP32C3 built-in charger (44 µA deep sleep), slide switch, 2 × 100 kΩ battery divider, low-battery alert.

## 9. Hardware and enclosure
- STEMMA QT cable: keyed plug and fixed colours — chosen after wiring mistakes burned parts.
- Wiring rules: unplug before wiring, 3V3 only, one sensor at a time, heat check.
- Rigid mounting: a loose IMU creates fake impacts; board clamped by lid pegs on shelves/posts.
- Cases: belt tunnel or band slots, PETG, no supports; waist + thigh cases (`hardware/enclosure/`), XIAO waist unit 66 × 44 × 23.5 mm (`hardware/enclosure/xiao/`).
- Future form: clip-on pin or short pendant with a help button; any neck cord needs a **breakaway clasp**.

## 10. Privacy, security and ethics
- Health data is special-category data under UK GDPR.
- Local only: detection on device, recordings gitignored, no cloud.
- Credentials only in `secrets.h` (gitignored); a real password that leaked into `secrets.example.h` was caught and reverted before committing.
- Security assessment (`docs/security.md`) following *Practical IoT Hacking*: threat model, then attacks on our own device:
  - Port scan: only 8765 open. Flash dump over USB: Wi-Fi password in plain text in ~90 s (flash encryption/secure boot off).
  - Eavesdropping: any LAN device could read the stream → fixed with `STREAM_TOKEN` (0 bytes without it).
  - Slot-squatting DoS: real recorder got 0 bytes → fixed (unauthenticated clients are replaced; 29,922 bytes received under attack).
  - Web: key moved from URL to an HttpOnly SameSite=Strict cookie; CSP, X-Frame-Options DENY, no-referrer, no version banner.
  - Residual (production fixes): flash encryption + Secure Boot v2, disable JTAG, TLS or BLE pairing, separate IoT network.
- Limitation: stream authenticated but not encrypted.
- Ethics: self-testing only; testing others needs consent and ethics approval.
- Regulation (MHRA): claiming to detect a condition makes it a medical device; wording used: "personal fall and collapse alert prototype".
- Camera idea dropped; if used, only "person down: yes/no" would leave the device.

## 11. Limitations and future work
- Limitations: one participant; practice falls onto a mattress (SisFall: thresholds tuned on young people lost 10–30 points of sensitivity on elderly); few falls with realistic stillness; slow collapses without impact and falls followed by movement can be missed; device drops can look like falls.
- Future work: thigh IMU (posture); wrist unit with tremor (4–14 Hz in 3 s windows), heart rate (MAX30102), GSR and skin temperature as a "watch closely" level; let the AI verdict trigger the alarm after more testing; "Are you OK?" vibration + cancel button, then a phone alert (e.g. self-hosted ntfy) after ~15 s; XIAO-based pin; testing with more people under ethics approval.

## Figures (`docs/figures/`)
1. `1_rules_vs_ai.png` — rules vs three models on our recordings (falls caught; false alarms).
2. `2_feature_importance.png` — what the random forest relies on.
3. `3_sisfall_confusion.png` — SisFall confusion matrix, unseen people (99.2% / 99.3%).
4. `4_tilt_change.png` — tilt change: SisFall falls vs ADLs vs our falls (caught/missed).

## Sources
- SisFall (Sucerquia 2017): https://pmc.ncbi.nlm.nih.gov/articles/PMC5298771 — data mirror: https://github.com/Fall-Prevention-Team/sisfallData
- Bagalà 2012: https://pmc.ncbi.nlm.nih.gov/articles/PMC3353905
- Palmerini 2020 (FARSEEING): https://pmc.ncbi.nlm.nih.gov/articles/PMC7697900
- Aziz 2017: https://pmc.ncbi.nlm.nih.gov/articles/PMC5498034
- Ahn 2014: https://pmc.ncbi.nlm.nih.gov/articles/PMC4101685
- Long-term fall sensor study: https://pubmed.ncbi.nlm.nih.gov/25138139/
- Jahromi 2023 (tremor): https://diabetes.jmir.org/2023/1/e40990
- Obiuwevwi 2026 (GSR + heart rate): https://arxiv.org/abs/2602.10407
- DESE71003 example reports: tennis stroke classifier (Pritchard); HUNCH (Reynolds)
- Repositories reviewed: https://github.com/Mistique707/FallDetectionApp, https://github.com/jeb5/Fall-Detection-ESP32-TFLite-BLE, https://github.com/chas-challenge-code-6/hardware-esp32, https://github.com/MicrochipTech/ml-Fall-Detection-SAMD21-IMU
- XIAO ESP32C3: https://wiki.seeedstudio.com/XIAO_ESP32C3_Getting_Started/ — Adafruit 4517: https://www.adafruit.com/product/4517
