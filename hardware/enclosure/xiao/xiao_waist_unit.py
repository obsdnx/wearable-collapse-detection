#!/usr/bin/env python3
"""Alternative waist case for the XIAO ESP32C3 build: base and lid as 3MF files.

Contents: 500 mAh LiPo (29 x 36 x 4.75 mm) in the bottom, and above it a
50 x 36 mm perfboard carrying the XIAO ESP32C3, the LSM6DSOX + LIS3MDL board
and the mini illuminated pushbutton (9.8 mm, 8 mm tall). The board rests on two
end shelves and four pegs on the lid clamp it, so the IMU cannot rattle.
A tunnel in the base takes a belt up to 40 x 4 mm. All sizes are in mm and
can be changed below; then rerun:

    python3 -m venv /tmp/cad && /tmp/cad/bin/pip install manifold3d numpy trimesh networkx lxml
    /tmp/cad/bin/python hardware/enclosure/xiao/xiao_waist_unit.py

Coordinates: X = case length (USB end at X=0, "UP" arrow points to +X),
Y = width, Z = height. Base and lid print without supports in the
orientation they are exported in.
"""
from pathlib import Path

import numpy as np
import trimesh
from manifold3d import CrossSection, Manifold

OUT = Path(__file__).resolve().parent

# ---- parts ----
BATTERY = (36.0, 29.0, 4.75)          # length (X), width (Y), thickness
BOARD = (50.0, 36.0, 1.6)             # perfboard cut to this size
COMPONENT_HEIGHT = 6.5                # tallest part above the board, except the button
BUTTON = {'x': 35.0, 'y': 18.0, 'diameter': 9.8, 'height': 8.0}  # position on the board
XIAO_Y_CENTER_ON_BOARD = 27.1         # XIAO across Y 18.2..36, USB-C facing X=0
USB_SLOT_WIDTH = 12.0                 # notch from board top up to the lid

# ---- case ----
WALL = 2.0
FLOOR_SKIN = 1.2
BELT = (42.0, 4.5)                    # tunnel width (X), height
SHELF_DEPTH = 8.5                     # end shelves the board rests on
SIDE_GAP = 2.0                        # wire gap each side of the board (battery lead)
CLEARANCE = 1.25                      # above the battery
LID = 2.0
LIP = (1.2, 1.5)                      # lid lip thickness, height
FIT = 0.3                             # gap between lid lip and walls
BOSS_D, PILOT_D, SCREW_D = 5.0, 1.7, 2.4   # M2 self-tapping screws, 8-10 mm
PEG_D = 4.0
SEG = 64

inner_len = BOARD[0] + 2 * (SHELF_DEPTH - 2.5)     # board overlaps each shelf by 2.5
inner_wid = BOARD[1] + 2 * SIDE_GAP
floor_top = FLOOR_SKIN + BELT[1] + FLOOR_SKIN
shelf_top = BATTERY[2] + CLEARANCE
board_top = shelf_top + BOARD[2]
lid_inner = board_top + BUTTON['height'] - 1.0     # button sits 1 mm below the lid surface
outer = (inner_len + 2 * WALL, inner_wid + 2 * WALL, floor_top + lid_inner)
board_x0 = WALL + SHELF_DEPTH - 2.5
board_y0 = WALL + SIDE_GAP
assert BATTERY[0] <= inner_len - 2 * SHELF_DEPTH and BATTERY[1] <= inner_wid, 'battery does not fit'
assert lid_inner - board_top >= COMPONENT_HEIGHT, 'components too tall for the lid'


def box(size, at=(0, 0, 0)):
    return Manifold.cube(list(size)).translate(list(at))


def cyl(d, h, at):
    return Manifold.cylinder(h, d / 2, quality=SEG).translate(list(at))


def boss_centres():
    off = WALL + BOSS_D / 2 + 0.5
    return [(x, y) for x in (off, outer[0] - off) for y in (off, outer[1] - off)]


def base():
    shell = box(outer)
    cavity = box((inner_len, inner_wid, outer[2]), (WALL, WALL, floor_top))
    tunnel = box((BELT[0], outer[1] + 2, BELT[1]), ((outer[0] - BELT[0]) / 2, -1, FLOOR_SKIN))
    part = shell - cavity - tunnel
    for x0 in (WALL, outer[0] - WALL - SHELF_DEPTH):
        part += box((SHELF_DEPTH, inner_wid, shelf_top), (x0, WALL, floor_top))
    for x, y in boss_centres():
        part += cyl(BOSS_D, lid_inner, (x, y, floor_top))
        part -= cyl(PILOT_D, lid_inner, (x, y, outer[2] - 10))
    usb_y = board_y0 + XIAO_Y_CENTER_ON_BOARD
    part -= box((WALL + 2, USB_SLOT_WIDTH, lid_inner - board_top + 1),
                (-1, usb_y - USB_SLOT_WIDTH / 2, floor_top + board_top))
    return part


def lid():
    # Exported outer face down; geometry is built in that orientation (Z up = into the case).
    plate = box((outer[0], outer[1], LID))
    lip_outer = box((inner_len - 2 * FIT, inner_wid - 2 * FIT, LIP[1]), (WALL + FIT, WALL + FIT, LID))
    lip_inner = box((inner_len - 2 * FIT - 2 * LIP[0], inner_wid - 2 * FIT - 2 * LIP[0], LIP[1] + 2),
                    (WALL + FIT + LIP[0], WALL + FIT + LIP[0], LID - 1))
    lip = lip_outer - lip_inner
    lip -= box((SHELF_DEPTH + LIP[0] + FIT + 1, outer[1], LIP[1] + 2), (0, 0, LID - 1))  # USB end open
    part = plate + lip
    peg_len = lid_inner - board_top
    for x in (board_x0 + 1.25, board_x0 + BOARD[0] - 1.25):
        for y in (board_y0 + 3, board_y0 + BOARD[1] - 3):
            part += cyl(PEG_D, peg_len, (x, y, LID))
    for x, y in boss_centres():
        part -= cyl(SCREW_D, LID + LIP[1] + 2, (x, y, -1))
        part -= cyl(4.2, 1.0, (x, y, -0.01))                    # screw head recess
        part -= cyl(BOSS_D + 0.6, LIP[1] + 2, (x, y, LID))      # lip clears the bosses
    bx, by = board_x0 + BUTTON['x'], board_y0 + BUTTON['y']
    part -= cyl(BUTTON['diameter'] + 0.8, LID + 2, (bx, by, -1))
    # "UP" arrow, 0.6 mm deep in the outer face, pointing to +X.
    ax, ay = outer[0] * 0.25, outer[1] / 2
    arrow = CrossSection([[(ax - 8, ay - 2), (ax + 2, ay - 2), (ax + 2, ay - 5), (ax + 9, ay),
                           (ax + 2, ay + 5), (ax + 2, ay + 2), (ax - 8, ay + 2)]])
    part -= Manifold.extrude(arrow, 0.6).translate([0, 0, -0.01])
    return part


def export(part, name):
    mesh = part.to_mesh()
    tm = trimesh.Trimesh(vertices=np.asarray(mesh.vert_properties)[:, :3],
                         faces=np.asarray(mesh.tri_verts), process=True)
    assert tm.is_watertight, f'{name} is not watertight'
    tm.export(OUT / f'{name}.3mf')
    print(f'{name}.3mf  {tm.extents.round(1)} mm  volume {tm.volume / 1000:.1f} cm3')
    return tm


if __name__ == '__main__':
    print(f'outer case {outer[0]:.1f} x {outer[1]:.1f} x {outer[2] + LID:.1f} mm (with lid)')
    export(base(), 'xiao_waist_unit_base')
    export(lid(), 'xiao_waist_unit_lid')
