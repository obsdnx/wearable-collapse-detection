# Wearable enclosure

Two cases that thread onto an elastic band (25 mm wide by default):

| File | What | Print |
|---|---|---|
| `stl/waist_case.stl` | ESP32 + IMU 1, worn on the waist | Flat side down, no supports |
| `stl/waist_lid.stl` | Lid with pegs that clamp the perfboard | As exported (top on the bed), no supports |
| `stl/thigh_case.stl` | IMU 2, worn on the thigh | Flat side down, no supports |
| `stl/thigh_lid.stl` | Lid for IMU 2 | As exported, no supports |

Suggested: PLA or PETG, 0.2 mm layers, 3 walls, 20 % infill.

## Before printing
1. Measure your ESP32 board, perfboard and IMU 2 board with calipers.
2. Edit the numbers in the `PARAMETERS` block of `make_enclosure.py`.
3. Regenerate:
   ```sh
   python3 -m venv /tmp/cad && /tmp/cad/bin/pip install manifold3d numpy
   /tmp/cad/bin/python hardware/enclosure/make_enclosure.py
   ```

## Assembly rules
- Cut the perfboard to 62 × 50 mm. Keep the 4 corners (6 × 6 mm) free of parts: posts sit under them and lid pegs press on them.
- ESP32 on the `-y` long edge, USB end touching the end wall with the USB opening. IMU 1 beside it.
- Mount each IMU flat, with the X/Y arrows on its board pointing the same way as the arrows on the lid.
- The band goes in one end slot, under the case, and out the other end slot.
- Lids are a friction fit. Add a strip of tape around the seam if one pops off.
