# 4. Recording and live testing

[← Home](Home.md)

## Start the page

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python tools/collect.py --phone --key <any-fixed-code>
```

It finds the ESP32 on the Mac's network (or `--host <ip>`, or `--serial <usb port>`),
sends the stream token from `secrets.h`, and opens the page. The link's code moves into a
protected cookie on first use. Keep the Terminal window open; Ctrl+C stops it.

## Live detection (no recording needed)

* Green **No fall detected** · yellow **Checking: …** while an impact is judged · red
  **FALL DETECTED (Rules / AI)** for 30 s, with a list of recent detections.
* The page runs the firmware's AI code on the live stream (verdict ~6 s after an impact);
  rule falls come from the event counter in every row, so a lost message cannot hide one.
* **Test alarm** triggers the "Are you OK?" flow without falling.

## Live test protocol

Strap the sensor flat and tight to the lower back or hip; wait 40 s between steps.

| Step | Expected |
| --- | --- |
| Walk 20 s | green |
| Sit down hard, sit still | green (maybe briefly yellow) |
| Fall onto a mattress, lie completely still 10 s | red: rules and/or AI |
| Fall in another direction, lie still | red |
| Drop the device on a cushion | probably red (known limitation; cancelled by "Are you OK?") |

## Recording labelled data

Choose a motion button (fall buttons set a 20 s auto-stop), answer *Is this a fall?*,
press **Record**, and let it stop by itself. Each recording is a folder in `recordings/`
(gitignored): `samples.csv`, `serial.log`, `session.json`. Gaps over 100 ms and reconnects
are counted. Analyse with `tools/replay.py` (HTML report) and `tools/data_table.py` (PDF).

Lessons from data collection: recordings stopped by hand miss the stillness that defines a
fall; falls closer than 30 s fall inside the cooldown; soft landings below 1.8 g are not
judged by the AI and below 2.5 g not by the rules.
