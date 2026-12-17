#!/usr/bin/env python3
"""Draw the system architecture figure (docs/figures/0_architecture.png).

Solid boxes: working and tested. Dashed: built, hardware not yet validated.
Run: .context/ml-venv/bin/python tools/architecture_figure.py
"""

import argparse
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.patches import FancyBboxPatch  # noqa: E402

BLUE, GREEN, ORANGE, GREY, RED = '#2b78d4', '#1aaa75', '#e8663a', '#7a7a72', '#c0392b'


def box(ax, x, y, w, h, title, body, color, dashed=False):
    ax.add_patch(
        FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle='round,pad=0.02,rounding_size=0.12',
            fill=False,
            lw=2.2,
            ec=color,
            ls='--' if dashed else '-',
        )
    )
    ax.text(x + w / 2, y + h - 0.2, title, ha='center', va='top', fontsize=10.5, weight='bold')
    ax.text(
        x + w / 2,
        y + h - 0.52,
        body,
        ha='center',
        va='top',
        fontsize=8.3,
        color='#444',
        linespacing=1.35,
    )


def arrow(ax, x1, y1, x2, y2, label='', dashed=False, above=True):
    ax.annotate(
        '',
        xy=(x2, y2),
        xytext=(x1, y1),
        arrowprops=dict(
            arrowstyle='-|>', lw=1.6, color='#444', ls='--' if dashed else '-', shrinkA=0, shrinkB=0
        ),
    )
    if label:
        ax.text(
            (x1 + x2) / 2,
            (y1 + y2) / 2 + (0.12 if above else -0.12),
            label,
            ha='center',
            va='bottom' if above else 'top',
            fontsize=7.8,
            color='#444',
        )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', type=Path, default=Path('docs/figures/0_architecture.png'))
    args = p.parse_args()

    fig, ax = plt.subplots(figsize=(10.5, 3.9))
    ax.set_xlim(0, 15.6)
    ax.set_ylim(0, 5.45)
    ax.axis('off')

    # Row 1: collapse detection (working).
    y, h = 3.85, 1.55
    box(ax, 0.1, y, 2.3, h, 'IMU', 'LSM6DSOX\n±8 g, ±2000 °/s\n104 Hz', BLUE)
    box(
        ax,
        3.0,
        y,
        3.3,
        h,
        'ESP32 at the waist',
        'rules: low-g → impact → still\nAI: SisFall-trained tree\n0.56 ms; works offline',
        BLUE,
    )
    box(ax, 6.9, y, 2.3, h, 'Home Wi-Fi', '2.4 GHz router\nTCP, token-\nauthenticated', GREEN)
    box(
        ax,
        9.8,
        y,
        2.9,
        h,
        'Mac (local only)',
        'recording page\nAI check on stream\n"Are you OK?" + alarm',
        ORANGE,
    )
    box(ax, 13.2, y, 2.3, h, 'Telegram', 'asks the wearer;\nthen loved ones\n(time only)', RED)
    mid = y + h / 2
    arrow(ax, 2.4, mid, 3.0, mid, 'I²C')
    arrow(ax, 6.3, mid, 6.9, mid, ':8765')
    arrow(ax, 9.2, mid, 9.8, mid, 'CSV')
    arrow(ax, 12.7, mid, 13.2, mid, 'HTTPS')

    # Row 2: heart rate (built, sensor wiring not yet validated).
    y, h = 2.0, 1.3
    box(ax, 0.1, y, 2.3, h, 'MAX30102', 'pulse sensor\nred + infrared, 50 Hz', BLUE, dashed=True)
    box(
        ax,
        3.0,
        y,
        3.3,
        h,
        'XIAO ESP32C3',
        'register driver\nself-reset detection',
        BLUE,
        dashed=True,
    )
    box(
        ax,
        9.8,
        y,
        2.3,
        h,
        'Heart-rate page',
        'band-pass 0.5–3.5 Hz\nbeat detection',
        ORANGE,
        dashed=True,
    )
    mid = y + h / 2
    arrow(ax, 2.4, mid, 3.0, mid, 'I²C', dashed=True)
    arrow(ax, 6.3, mid, 9.8, mid, 'Wi-Fi :8766 (token) or USB', dashed=True)
    ax.text(
        13.85, y + h / 2 + 0.25, 'solid: working, tested', ha='center', fontsize=8, color='#444'
    )
    ax.text(
        13.85,
        y + h / 2 - 0.25,
        'dashed: built, sensor\nwiring not yet validated',
        ha='center',
        va='top',
        fontsize=8,
        color='#444',
    )

    # Row 3: offline data and analysis on the Mac.
    y, h = 0.1, 1.3
    box(
        ax,
        0.1,
        y,
        4.0,
        h,
        'SisFall (training)',
        '38 people, 1,798 falls,\n2,707 activities → tree on ESP32',
        GREY,
    )
    box(
        ax,
        4.6,
        y,
        4.6,
        h,
        'D1NAMO (second source)',
        '9 people with type 1 diabetes\nCGM glucose + heart rate, 451 h',
        GREY,
    )
    box(
        ax,
        9.8,
        y,
        5.7,
        h,
        'Offline analysis (Mac only)',
        'replay, model evaluation, sensor fusion\nglucose–heart-rate fusion, figures',
        ORANGE,
    )
    arrow(ax, 9.2, y + h / 2, 9.8, y + h / 2)
    arrow(ax, 10.95, 2.0, 10.95, 1.4, dashed=True)
    arrow(ax, 12.45, 3.85, 12.45, 1.4)
    fig.tight_layout(pad=0.2)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(args.out, dpi=220)
    print(f'Saved {args.out}')


if __name__ == '__main__':
    main()
