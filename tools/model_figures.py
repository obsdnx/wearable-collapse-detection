#!/usr/bin/env python3
"""Report figures for the fall model (run tools/fall_model.py first).

  .context/ml-venv/bin/python tools/model_figures.py
Writes PNGs to docs/figures/ (aggregate results only, no raw recordings).
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fall_model as fm  # noqa: E402
import replay  # noqa: E402

OUT = Path('docs/figures')
SURFACE, TEXT, TEXT2, MUTED, GRID = '#fcfcfb', '#0b0b0b', '#52514e', '#7a7974', '#e4e3df'
BLUE, ORANGE, AQUA = '#2a78d6', '#eb6834', '#1baf7a'
plt.rcParams.update(
    {
        'figure.facecolor': SURFACE,
        'axes.facecolor': SURFACE,
        'savefig.facecolor': SURFACE,
        'font.family': 'sans-serif',
        'font.size': 10,
        'text.color': TEXT,
        'axes.edgecolor': GRID,
        'axes.labelcolor': TEXT2,
        'xtick.color': MUTED,
        'ytick.color': TEXT2,
        'axes.spines.top': False,
        'axes.spines.right': False,
        'axes.grid': True,
        'grid.color': GRID,
        'grid.linewidth': 0.8,
        'axes.axisbelow': True,
    }
)
NAMES = {
    'Random forest (all features)': 'AI: random forest',
    'Decision tree, depth 4 (ESP32-sized)': 'AI: small tree (ESP32)',
    'Random forest (impact only, no stillness)': 'AI: impact only',
}
FEATURE_NAMES = {
    'tilt_change_deg': 'Tilt change (upright to lying)',
    'post_gyro_dps': 'Rotation after impact',
    'post_std_g': 'Movement after impact',
    'post_still_frac': 'Stillness after impact',
    'gyro_peak_dps': 'Rotation at impact',
    'peak_g': 'Impact strength',
    'pre_std_g': 'Movement before impact',
    'jerk_gps': 'Sharpness of impact',
    'min_pre_g': 'Lightest moment before',
    'low_ms': 'Time feeling light (free fall)',
}


def rule_falls(recordings):
    """Falls the firmware rules detect in these recordings (same code as the ESP32)."""
    with tempfile.TemporaryDirectory() as tmp:
        binary = replay.build({}, Path(tmp) / 'fw')
        total = 0
        for it in recordings:
            feed = ''.join(
                f'{r["t_ms"]} {r["ax"]} {r["ay"]} {r["az"]} {r["gx"]} {r["gy"]} {r["gz"]}\n'
                for r in it['rows']
            )
            out = subprocess.run([binary], input=feed, capture_output=True, text=True, check=True)
            total += int(out.stdout.split()[1])
        return total


def bar(ax, labels, values, total, title, color):
    y = np.arange(len(labels))[::-1]
    ax.barh(y, values, height=0.55, color=color)
    for yi, v in zip(y, values):
        ax.text(v + total * 0.015, yi, f'{v} of {total}', va='center', color=TEXT, fontsize=9)
    ax.set_yticks(y, labels)
    ax.set_xlim(0, total * 1.25)
    ax.grid(axis='y', visible=False)
    ax.set_title(title, loc='left', fontsize=11, color=TEXT, pad=8)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    res = json.loads(Path('recordings/ml-results.json').read_text())
    ours = fm.load_ours(Path('recordings'), '20261214T16')
    names_with_eval_falls = {
        e['name'] for e in next(iter(res['ours_test'].values()))['events'] if e['label']
    }
    rules_caught = rule_falls([it for it in ours if it['name'] in names_with_eval_falls])
    normal_recs = sum(1 for it in ours if it['kind'] == 'D')

    # 1. Rules vs AI on our own recordings.
    labels, caught, alarms = ['Firmware rules'], [rules_caught], [0]
    n_falls = None
    for key, short in NAMES.items():
        ev = res['ours_test'][key]['events']
        n_falls = sum(e['label'] for e in ev)
        labels.append(short)
        caught.append(sum(e['label'] and e['pred'] for e in ev))
        alarms.append(len({e['name'] for e in ev if not e['label'] and e['pred']}))
    fig, (a1, a2) = plt.subplots(1, 2, figsize=(9, 3.4), gridspec_kw={'wspace': 0.08})
    bar(a1, labels, caught, n_falls, 'My falls caught (higher is better)', BLUE)
    bar(
        a2,
        labels,
        alarms,
        normal_recs,
        'False alarms on normal recordings (lower is better)',
        ORANGE,
    )
    a2.set_yticklabels([])
    fig.suptitle(
        'Tested on my LSM6DSOX recordings (never used for training)',
        x=0.0,
        y=1.06,
        ha='left',
        fontsize=12,
        fontweight='bold',
    )
    fig.savefig(OUT / '1_rules_vs_ai.png', dpi=200, bbox_inches='tight')

    # 2. Feature importance.
    imp = res['feature_importance'][::-1]
    fig, ax = plt.subplots(figsize=(7, 3.8))
    ax.barh([FEATURE_NAMES[k] for k, _ in imp], [v * 100 for _, v in imp], height=0.55, color=BLUE)
    for i, (_, v) in enumerate(imp):
        ax.text(v * 100 + 0.8, i, f'{v * 100:.0f}%', va='center', fontsize=9)
    ax.grid(axis='y', visible=False)
    ax.set_xlabel('Share of the decision (random forest importance)')
    ax.set_title('What the model relies on', loc='left', fontsize=12, fontweight='bold')
    fig.savefig(OUT / '2_feature_importance.png', dpi=200, bbox_inches='tight')

    # 3. SisFall cross-validation confusion matrix (random forest).
    s = res['cross_validation']['Random forest (all features)']['all']
    grid = np.array([[s['tp'], s['fn']], [s['fp'], s['tn']]])
    fig, ax = plt.subplots(figsize=(4.6, 3.8))
    ax.imshow(np.array([[1, 0.08], [0.08, 1]]), cmap='Blues', vmin=0, vmax=1.6)
    for (i, j), v in np.ndenumerate(grid):
        row_total = grid[i].sum()
        ax.text(
            j,
            i,
            f'{v}\n{v / row_total * 100:.1f}%',
            ha='center',
            va='center',
            color='white' if i == j else TEXT,
            fontsize=11,
            fontweight='bold',
        )
    ax.set_xticks([0, 1], ['Predicted: fall', 'Predicted: not a fall'])
    ax.set_yticks([0, 1], ['Real fall', 'Normal activity'])
    ax.grid(False)
    for spine in ax.spines.values():
        spine.set_visible(False)
    ax.set_title(
        'SisFall, 38 people, tested on unseen people', loc='left', fontsize=11, fontweight='bold'
    )
    fig.savefig(OUT / '3_sisfall_confusion.png', dpi=200, bbox_inches='tight')

    # 4. Tilt change: why some of my falls are missed.
    sis = fm.load_sisfall(
        Path('.context/datasets/sisfall'), Path('.context/datasets/sisfall_104hz.pkl')
    )
    X, y, _, _, _ = fm.events(sis)
    Xo, yo, _, info_o, _ = fm.events(ours)
    tilt = fm.FEATURES.index('tilt_change_deg')
    preds = {
        (e['name'], round(e['t'], 1)): e['pred']
        for e in res['ours_test']['Random forest (all features)']['events']
    }
    rng = np.random.default_rng(0)
    fig, ax = plt.subplots(figsize=(7.5, 3.6))
    groups = [
        ('SisFall normal activity', X[y == 0, tilt], ORANGE, 0.25),
        ('SisFall falls', X[y == 1, tilt], BLUE, 0.25),
    ]
    for row, (_label, vals, color, alpha) in enumerate(groups):
        ax.scatter(
            vals,
            row + rng.uniform(-0.25, 0.25, len(vals)),
            s=6,
            color=color,
            alpha=alpha,
            linewidths=0,
        )
    mine = Xo[yo == 1, tilt]
    caught = np.array(
        [preds[(d['name'], round(d['t'], 1))] for d, is_fall in zip(info_o, yo) if is_fall]
    )
    jitter = 2 + rng.uniform(-0.2, 0.2, len(mine))
    ax.scatter(
        mine[caught == 1],
        jitter[caught == 1],
        s=46,
        color=AQUA,
        edgecolors=SURFACE,
        linewidths=1.5,
        label='caught',
    )
    ax.scatter(
        mine[caught == 0],
        jitter[caught == 0],
        s=46,
        facecolors='none',
        edgecolors=AQUA,
        linewidths=1.8,
        label='missed',
    )
    ax.axvline(41.4, color=MUTED, linestyle='--', linewidth=1)
    ax.text(42.5, -0.45, 'tree splits at 41°', color=MUTED, fontsize=8)
    ax.set_yticks([0, 1, 2], ['SisFall normal activity', 'SisFall falls', 'My falls'])
    ax.set_xlabel('Tilt change from before to after the impact (degrees)')
    ax.set_xlim(0, 180)
    ax.grid(axis='y', visible=False)
    ax.legend(loc='lower right', frameon=False, fontsize=9)
    ax.set_title(
        'Falls end lying down: most of my missed falls barely changed tilt',
        loc='left',
        fontsize=11,
        fontweight='bold',
    )
    fig.savefig(OUT / '4_tilt_change.png', dpi=200, bbox_inches='tight')
    print(f'rules caught {rules_caught}/{n_falls}; figures in {OUT}/')


if __name__ == '__main__':
    main()
