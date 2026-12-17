#!/usr/bin/env python3
"""Generate printable STL files for the wearable: waist case + lid, thigh case + lid.

Measure your parts and edit the numbers in the PARAMETERS block, then run:
    python3 -m venv /tmp/cad && /tmp/cad/bin/pip install manifold3d numpy
    /tmp/cad/bin/python hardware/enclosure/make_enclosure.py

All sizes in mm. x = along the elastic band, y = across it, z = up (away from the body).
"""

import struct
from pathlib import Path

import numpy as np
from manifold3d import CrossSection, JoinType, Manifold

# ---------------------------------------------------------------- PARAMETERS
WALL = 2.0  # side wall thickness
FLOOR = 2.0  # base thickness (the side against your body)
CLR = 0.3  # gap around each board so it slides in
LID_CLR = 0.15  # gap between lid lip and case wall (friction fit)
R_OUT = 4.0  # outer corner radius (round corners are safer in a fall)
LID_T = 2.0  # lid plate thickness
LIP_D = 3.0  # how far the lid lip reaches into the case
LIP_T = 1.2  # lid lip wall thickness
ENGRAVE = 0.6  # depth of the axis arrows on the lid

BAND_W = 25.0  # elastic band / Velcro strap width
BAND_T = 2.5  # band thickness
FLANGE_L = 10.0  # how far each band flange sticks out past the case
FLANGE_T = 3.0  # flange thickness

# Waist case: perfboard holding the ESP32 (on female headers) and IMU 1.
PCB_L, PCB_W, PCB_T = 62.0, 50.0, 1.6  # cut the perfboard to this size
LEDGE_H = 4.0  # space under the perfboard for solder joints and wires
ESP_L, ESP_W = 55.0, 28.5  # ESP32-WROOM dev board outline
ESP_STACK = 13.3  # perfboard top -> top of ESP32 module (headers 8.5 + PCB 1.6 + module 3.2)
ESP_PCB_Z = 8.5 + 1.6  # perfboard top -> top of ESP32 PCB (USB connector sits here)
USB_W, USB_H = 13.0, 9.0  # USB plug opening
CABLE_D = 5.0  # hole for the IMU 2 cable
HEADROOM = 1.5  # space above the ESP32 module

# Thigh case: IMU 2 board on double-sided foam tape.
IMU2_L, IMU2_W = 20.0, 16.0
IMU2_H = 6.0  # board + solder joints + wires
# ---------------------------------------------------------------- END PARAMETERS

OUT = Path(__file__).resolve().parent / 'stl'


def rrect(x0, y0, x1, y1, r):
    """Rounded rectangle cross-section."""
    r = min(r, (x1 - x0) / 2 - 0.01, (y1 - y0) / 2 - 0.01)
    return (
        CrossSection.square((x1 - x0 - 2 * r, y1 - y0 - 2 * r))
        .translate((x0 + r, y0 + r))
        .offset(r, JoinType.Round, 2.0, 48)
    )


def box(x0, y0, z0, x1, y1, z1):
    return Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def slab(cs, z0, z1):
    return cs.extrude(z1 - z0).translate((0, 0, z0))


def stroke(x0, y0, x1, y1, w=1.2):
    """A straight line of width w, as a cross-section."""
    d = np.array([x1 - x0, y1 - y0], float)
    n = np.array([-d[1], d[0]]) / np.linalg.norm(d) * w / 2
    p = [
        (x0 + n[0], y0 + n[1]),
        (x1 + n[0], y1 + n[1]),
        (x1 - n[0], y1 - n[1]),
        (x0 - n[0], y0 - n[1]),
    ]
    return CrossSection([p])


def letter(ch, cx, cy, s=4.0):
    h = s / 2
    lines = {
        'X': [(-h * 0.7, -h, h * 0.7, h), (-h * 0.7, h, h * 0.7, -h)],
        'Y': [(-h * 0.7, h, 0, 0), (h * 0.7, h, 0, 0), (0, 0, 0, -h)],
        'Z': [(-h * 0.7, h, h * 0.7, h), (h * 0.7, h, -h * 0.7, -h), (-h * 0.7, -h, h * 0.7, -h)],
    }[ch]
    out = CrossSection()
    for x0, y0, x1, y1 in lines:
        out += stroke(cx + x0, cy + y0, cx + x1, cy + y1, 0.9)
    return out


def arrow(x0, y0, x1, y1, w=1.4, head=3.5):
    d = np.array([x1 - x0, y1 - y0], float)
    u = d / np.linalg.norm(d)
    n = np.array([-u[1], u[0]])
    bx, by = np.array([x1, y1]) - u * head
    tip = [
        (x1, y1),
        (bx + n[0] * head * 0.6, by + n[1] * head * 0.6),
        (bx - n[0] * head * 0.6, by - n[1] * head * 0.6),
    ]
    return stroke(x0, y0, bx, by, w) + CrossSection([tip])


def axes_marking(ox, oy, size):
    """X arrow toward the USB end (-x), Y arrow across, Z = circle with dot (out of the lid)."""
    s = size
    cs = arrow(ox, oy, ox - s, oy) + letter('X', ox - s - 3.5, oy)
    cs += arrow(ox, oy, ox, oy + s) + letter('Y', ox, oy + s + 3.5)
    ring = CrossSection.circle(2.6, 40) - CrossSection.circle(1.6, 40)
    cs += (ring + CrossSection.circle(0.7, 24)).translate((ox + 5.5, oy - 5.5))
    cs += letter('Z', ox + 11, oy - 5.5)
    return cs


def make_case(il, iw, ih, add_holes, posts):
    """Open box. Cavity spans x[0, il], y[0, iw], z[FLOOR, FLOOR + ih]."""
    r_in = max(R_OUT - WALL, 0.5)
    outer = rrect(-WALL, -WALL, il + WALL, iw + WALL, R_OUT)
    cavity_cs = rrect(0, 0, il, iw, r_in)
    body = slab(outer, 0, FLOOR + ih) - slab(cavity_cs, FLOOR, FLOOR + ih + 1)

    # Band flanges on both ends, flat on the print bed: band goes in one slot, under the case, out the other.
    slot_w, slot_t = BAND_W + 2, BAND_T + 1
    for sign in (-1, 1):
        x_edge = -WALL if sign < 0 else il + WALL
        x_far = x_edge + sign * FLANGE_L
        half_w = max(iw / 2 + WALL, slot_w / 2 + 3)  # flange is never narrower than the band
        fl = rrect(
            min(x_edge, x_far) - (R_OUT if sign > 0 else 0),
            iw / 2 - half_w,
            max(x_edge, x_far) + (R_OUT if sign < 0 else 0),
            iw / 2 + half_w,
            R_OUT,
        )
        flange = slab(fl, 0, FLANGE_T)
        sx = x_edge + sign * FLANGE_L / 2
        slot = rrect(
            sx - slot_t / 2,
            iw / 2 - slot_w / 2,
            sx + slot_t / 2,
            iw / 2 + slot_w / 2,
            slot_t / 2 - 0.01,
        )
        body += flange - slab(slot, -1, FLANGE_T + 1)
        body -= slab(slot, -1, FLANGE_T + 1)

    for x, y, s in posts:
        body += box(x, y, FLOOR - 0.01, x + s, y + s, FLOOR + LEDGE_H) ^ slab(cavity_cs, 0, 100)
    for hole in add_holes:
        body -= hole
    return body


def make_lid(il, iw, ih, pegs, lip_cut, marking):
    """Lid modelled in its worn position (plate on top of the walls, lip pointing down)."""
    r_in = max(R_OUT - WALL, 0.5)
    outer_top = rrect(-WALL + 0.8, -WALL + 0.8, il + WALL - 0.8, iw + WALL - 0.8, R_OUT - 0.8)
    outer = rrect(-WALL, -WALL, il + WALL, iw + WALL, R_OUT)
    top = FLOOR + ih
    plate = Manifold.batch_hull(
        [slab(outer, top, top + LID_T - 0.8), slab(outer_top, top + LID_T - 0.01, top + LID_T)]
    )
    fit = rrect(LID_CLR, LID_CLR, il - LID_CLR, iw - LID_CLR, max(r_in - LID_CLR, 0.5))
    lip = slab(fit, top - LIP_D, top + 0.01) - slab(
        fit.offset(-LIP_T, JoinType.Round), top - LIP_D - 1, top + 1
    )
    for cut in lip_cut:
        lip -= cut
    lid = plate + lip
    for x, y, s, z_bottom in pegs:
        lid += box(x, y, z_bottom, x + s, y + s, top + 0.01) ^ slab(fit, 0, 100)
    lid -= slab(marking, top + LID_T - ENGRAVE, top + LID_T + 1)
    return lid


def flip_for_print(m):
    """Turn the lid upside down so its flat top lies on the print bed."""
    m = m.rotate((180, 0, 0))
    b = m.bounding_box()
    return m.translate((0, 0, -b[2]))


def write_stl(m, path):
    mesh = m.to_mesh()
    v = np.asarray(mesh.vert_properties)[:, :3]
    t = np.asarray(mesh.tri_verts)
    with open(path, 'wb') as f:
        f.write(b'fall-detection enclosure'.ljust(80, b' '))
        f.write(struct.pack('<I', len(t)))
        for a, b, c in t:
            n = np.cross(v[b] - v[a], v[c] - v[a])
            n = n / (np.linalg.norm(n) or 1)
            f.write(struct.pack('<12fH', *n, *v[a], *v[b], *v[c], 0))
    lo, hi = np.min(v, 0), np.max(v, 0)
    print(
        f'{path.name}: {hi[0] - lo[0]:.1f} x {hi[1] - lo[1]:.1f} x {hi[2] - lo[2]:.1f} mm, '
        f'{len(t)} triangles, valid={m.status().name}'
    )


def waist():
    il, iw = PCB_L + 2 * CLR, PCB_W + 2 * CLR
    ih = LEDGE_H + PCB_T + ESP_STACK + HEADROOM
    pcb_top = FLOOR + LEDGE_H + PCB_T
    # ESP32 sits on the -y side with its USB end against the x = 0 wall; IMU 1 goes beside it (+y side).
    esp_x0, esp_y0 = CLR + 0.5, CLR + 0.5
    usb_cy = esp_y0 + ESP_W / 2
    usb_cz = pcb_top + ESP_PCB_Z + 1.6
    usb = box(
        -WALL - 1, usb_cy - USB_W / 2, usb_cz - USB_H / 2, 1, usb_cy + USB_W / 2, usb_cz + USB_H / 2
    )
    cable = (
        Manifold.cylinder(WALL + 2, CABLE_D / 2, -1.0, 32)
        .rotate((0, 90, 0))
        .translate((il - 1, iw - CLR - 10, pcb_top + 4))
    )
    post = 6.0
    posts = [(0, 0, post), (il - post, 0, post), (0, iw - post, post), (il - post, iw - post, post)]
    case = make_case(il, iw, ih, [usb, cable], posts)

    peg = 5.0
    clamp_z = pcb_top + 0.2
    pegs = [
        (il - peg, 0, peg, clamp_z),
        (0, iw - peg, peg, clamp_z),
        (il - peg, iw - peg, peg, clamp_z),
        # pad that holds the ESP32 down into its headers (lands on the module, antenna end)
        (esp_x0 + ESP_L - 12, esp_y0 + ESP_W / 2 - 4, 8, pcb_top + ESP_STACK + 0.5),
    ]
    lip_cut = [box(-1, -1, 0, 4, esp_y0 + ESP_W + 2, 100)]  # clear the USB connector
    marking = axes_marking(il * 0.62, iw * 0.42, 14)
    lid = make_lid(il, iw, ih, pegs, lip_cut, marking)
    return case, lid


def thigh():
    il, iw = IMU2_L + 2 * CLR, IMU2_W + 2 * CLR
    ih = IMU2_H
    cable = (
        Manifold.cylinder(WALL + 2, CABLE_D / 2, -1.0, 32)
        .rotate((0, 90, 0))
        .translate((il - 1, iw / 2, FLOOR + 2.5))
    )
    case = make_case(il, iw, ih, [cable], [])
    marking = axes_marking(il * 0.72, iw * 0.30, 7)
    lid = make_lid(il, iw, ih, [], [], marking)
    return case, lid


def main():
    OUT.mkdir(exist_ok=True)
    w_case, w_lid = waist()
    t_case, t_lid = thigh()
    write_stl(w_case, OUT / 'waist_case.stl')
    write_stl(flip_for_print(w_lid), OUT / 'waist_lid.stl')
    write_stl(t_case, OUT / 'thigh_case.stl')
    write_stl(flip_for_print(t_lid), OUT / 'thigh_lid.stl')
    # Assembled preview (lid in place) for checking fit.
    write_stl(w_case + w_lid, OUT / 'preview_waist_assembled.stl')


if __name__ == '__main__':
    main()
