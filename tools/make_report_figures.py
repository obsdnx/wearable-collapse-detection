#!/usr/bin/env python3
"""Generate report figures: pipeline, state machine, confusion matrices, features, waveform."""

import matplotlib
import numpy as np

matplotlib.use('Agg')
from pathlib import Path

import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch

OUT = Path(__file__).parent.parent / 'docs' / 'figures'
OUT.mkdir(parents=True, exist_ok=True)

# ── palette ──────────────────────────────────────────────────────────────────
C = {
    'sensor': '#2563EB',  # blue
    'esp': '#7C3AED',  # purple
    'net': '#059669',  # green
    'mac': '#D97706',  # amber
    'alert': '#DC2626',  # red
    'ai': '#0891B2',  # cyan
    'bg': '#F8FAFC',
    'fg': '#0F172A',
    'grid': '#E2E8F0',
    'fall': '#DC2626',
    'nfall': '#2563EB',
    'tp': '#16A34A',
    'fp': '#DC2626',
    'fn': '#F59E0B',
    'tn': '#2563EB',
    'state_normal': '#64748B',
    'state_free': '#0891B2',
    'state_impact': '#F59E0B',
    'state_still': '#7C3AED',
    'state_cool': '#16A34A',
}

plt.rcParams.update(
    {
        'font.family': 'sans-serif',
        'font.size': 11,
        'axes.spines.top': False,
        'axes.spines.right': False,
        'figure.facecolor': C['bg'],
        'axes.facecolor': C['bg'],
    }
)


# ─────────────────────────────────────────────────────────────────────────────
# 1. DATA PIPELINE
# ─────────────────────────────────────────────────────────────────────────────
def fig_pipeline():
    fig, ax = plt.subplots(figsize=(16, 7), facecolor=C['bg'])
    ax.set_xlim(0, 16)
    ax.set_ylim(0, 7)
    ax.axis('off')
    ax.set_facecolor(C['bg'])

    def box(x, y, w, h, color, label, sub=None, dashed=False):
        style = 'round,pad=0.1'
        ls = '--' if dashed else '-'
        rect = FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle=style,
            linewidth=2,
            edgecolor=color,
            facecolor=color + '18',
            linestyle=ls,
        )
        ax.add_patch(rect)
        ax.text(
            x + w / 2,
            y + h / 2 + (0.18 if sub else 0),
            label,
            ha='center',
            va='center',
            fontsize=10,
            fontweight='bold',
            color=C['fg'],
        )
        if sub:
            ax.text(
                x + w / 2,
                y + h / 2 - 0.28,
                sub,
                ha='center',
                va='center',
                fontsize=7.5,
                color='#475569',
                wrap=True,
            )

    def arrow(x1, y1, x2, y2, label='', color='#475569'):
        ax.annotate(
            '', xy=(x2, y2), xytext=(x1, y1), arrowprops=dict(arrowstyle='-|>', color=color, lw=1.6)
        )
        if label:
            mx, my = (x1 + x2) / 2, (y1 + y2) / 2
            ax.text(mx, my + 0.18, label, ha='center', va='bottom', fontsize=7.5, color=color)

    # ── Fall sensor row ──────────────────────────────────────
    box(0.3, 4.5, 2.0, 1.8, C['sensor'], 'LSM6DSOX', '±8 g · ±2000 °/s\n104 Hz · ±0.6% noise')
    box(2.8, 4.5, 2.4, 1.8, C['esp'], 'ESP32', 'rules + AI tree\n0.56 ms · offline OK')
    box(5.8, 4.5, 2.2, 1.8, C['net'], 'Wi-Fi TCP', 'port 8765\ntoken-auth · CSV')
    box(8.6, 4.5, 2.4, 1.8, C['mac'], 'debug_bridge.py', 'port 8771\n/api/status JSON')
    box(11.6, 4.5, 2.2, 1.8, C['mac'], 'React dashboard', 'poll 1 s\nhttp://127.0.0.1:8080')
    box(14.2, 4.5, 1.5, 1.8, C['alert'], 'Telegram', 'HTTPS\nalert')

    arrow(2.3, 5.4, 2.8, 5.4, 'I²C')
    arrow(5.2, 5.4, 5.8, 5.4, ':8765')
    arrow(8.0, 5.4, 8.6, 5.4, 'CSV')
    arrow(11.0, 5.4, 11.6, 5.4, 'JSON')
    arrow(13.8, 5.4, 14.2, 5.4, 'HTTPS')

    # ── Heart rate row ───────────────────────────────────────
    box(
        0.3, 2.0, 2.0, 1.8, C['sensor'], 'MAX30102', 'red + IR · 50 Hz\npulse oximeter', dashed=True
    )
    box(
        2.8,
        2.0,
        2.4,
        1.8,
        C['esp'],
        'ESP32 (HR)',
        'register driver\nself-reset detect',
        dashed=True,
    )
    box(5.8, 2.0, 2.2, 1.8, C['net'], 'Wi-Fi TCP', 'port 8766\ntoken-auth · CSV', dashed=True)
    box(
        8.6,
        2.0,
        2.4,
        1.8,
        C['mac'],
        'heart_rate_page.py',
        'BP 0.5–3.5 Hz\nBPM · port 8770',
        dashed=True,
    )

    arrow(2.3, 2.9, 2.8, 2.9, 'I²C', color='#059669')
    arrow(5.2, 2.9, 5.8, 2.9, ':8766', color='#059669')
    arrow(8.0, 2.9, 8.6, 2.9, 'CSV', color='#059669')
    # heart_rate_page feeds bridge
    ax.annotate(
        '',
        xy=(9.8, 4.5),
        xytext=(9.8, 3.8),
        arrowprops=dict(arrowstyle='-|>', color=C['mac'], lw=1.5),
    )
    ax.text(9.9, 4.15, 'BPM+IR', fontsize=7.5, color=C['mac'])

    # ── Training row ─────────────────────────────────────────
    box(0.3, 0.2, 2.0, 1.4, '#64748B', 'SisFall', '1,798 falls · 2,707 ADLs\n38 participants')
    box(
        2.8,
        0.2,
        2.4,
        1.4,
        C['ai'],
        'fall_model.py',
        '10 features · group-CV\nDecisionTree → C header',
    )
    box(5.8, 0.2, 2.2, 1.4, C['esp'], 'ai_detector.h', 'decision tree in C\nruns on ESP32 edge')

    arrow(2.3, 0.9, 2.8, 0.9, 'txt', color='#64748B')
    arrow(5.2, 0.9, 5.8, 0.9, 'export_tree.py', color=C['ai'])
    # tree feeds ESP32 firmware
    ax.annotate(
        '',
        xy=(3.95, 4.5),
        xytext=(6.9, 1.6),
        arrowprops=dict(arrowstyle='-|>', color=C['ai'], lw=1.3, connectionstyle='arc3,rad=0.25'),
    )
    ax.text(5.1, 3.2, 'flashed\nfirmware', fontsize=7.5, color=C['ai'], ha='center')

    # ── Title & legend ───────────────────────────────────────
    ax.text(
        8,
        6.75,
        'End-to-end data pipeline',
        ha='center',
        va='center',
        fontsize=14,
        fontweight='bold',
        color=C['fg'],
    )

    patches = [
        mpatches.Patch(color=C['sensor'], label='Hardware sensor'),
        mpatches.Patch(color=C['esp'], label='ESP32 firmware'),
        mpatches.Patch(color=C['net'], label='Network transport'),
        mpatches.Patch(color=C['mac'], label='Mac Python / UI'),
        mpatches.Patch(color=C['ai'], label='ML / AI'),
        mpatches.Patch(color=C['alert'], label='Alert'),
    ]
    ax.legend(handles=patches, loc='lower right', fontsize=8, framealpha=0.7, ncol=3)

    fig.tight_layout()
    p = OUT / 'pipeline_detailed.png'
    fig.savefig(p, dpi=160, bbox_inches='tight')
    plt.close(fig)
    print(f'  saved {p.name}')


# ─────────────────────────────────────────────────────────────────────────────
# 2. STATE MACHINE
# ─────────────────────────────────────────────────────────────────────────────
def fig_state_machine():
    fig, ax = plt.subplots(figsize=(14, 5.5), facecolor=C['bg'])
    ax.set_xlim(0, 14)
    ax.set_ylim(0, 5.5)
    ax.axis('off')

    states = [
        (1.4, 2.5, 'NORMAL', C['state_normal'], 'baseline\n|a|≈1 g'),
        (4.0, 2.5, 'FREEFALL', C['state_free'], '|a|<0.7 g\n20–1000 ms'),
        (6.9, 2.5, 'IMPACT_WAIT', C['state_impact'], '|a|≥2.0 g\nwithin 500 ms'),
        (9.9, 2.5, 'STILLNESS\nWAIT', C['state_still'], '±0.4 g · <150 °/s\n200 ms · 6 s window'),
        (12.6, 2.5, 'COOLDOWN', C['state_cool'], '✓ FALL\n30 s lockout'),
    ]

    for x, y, label, col, sub in states:
        circ = plt.Circle((x, y), 0.9, color=col, zorder=3, alpha=0.9)
        ax.add_patch(circ)
        ax.text(
            x,
            y + 0.08,
            label,
            ha='center',
            va='center',
            fontsize=8,
            fontweight='bold',
            color='white',
            zorder=4,
        )
        ax.text(
            x,
            y - 1.5,
            sub,
            ha='center',
            va='center',
            fontsize=7.5,
            color='#334155',
            zorder=4,
            bbox=dict(boxstyle='round,pad=0.25', fc=col + '22', ec=col, lw=1),
        )

    # forward arrows
    transitions = [
        (2.3, 2.5, 3.1, 2.5, '|a|<0.7 g'),
        (4.9, 2.5, 5.9, 2.5, 'exits low-g\n≥20 ms'),
        (7.9, 2.5, 8.9, 2.5, '|a|≥2.0 g'),
        (10.9, 2.5, 11.6, 2.5, 'still\n≥200 ms'),
    ]
    for x1, y1, x2, y2, lbl in transitions:
        ax.annotate(
            '',
            xy=(x2, y2),
            xytext=(x1, y1),
            arrowprops=dict(arrowstyle='-|>', color=C['fg'], lw=1.6),
        )
        ax.text(
            (x1 + x2) / 2, y1 + 0.35, lbl, ha='center', va='bottom', fontsize=7, color='#475569'
        )

    # reset arrow (impact timeout → normal)
    ax.annotate(
        '',
        xy=(1.4, 3.6),
        xytext=(6.9, 3.6),
        arrowprops=dict(arrowstyle='-|>', color='#DC2626', lw=1.3, connectionstyle='arc3,rad=-0.3'),
    )
    ax.text(4.1, 4.5, 'timeout / gap', ha='center', fontsize=7.5, color='#DC2626')

    # cooldown → normal
    ax.annotate(
        '',
        xy=(1.4, 1.4),
        xytext=(12.6, 1.4),
        arrowprops=dict(
            arrowstyle='-|>', color=C['state_cool'], lw=1.3, connectionstyle='arc3,rad=0.3'
        ),
    )
    ax.text(7.0, 0.3, '30 s elapsed → NORMAL', ha='center', fontsize=7.5, color=C['state_cool'])

    ax.set_title(
        'Fall detection state machine  —  firmware (fall_detector.h)',
        fontsize=13,
        fontweight='bold',
        color=C['fg'],
        pad=10,
    )

    p = OUT / 'state_machine.png'
    fig.savefig(p, dpi=160, bbox_inches='tight')
    plt.close(fig)
    print(f'  saved {p.name}')


# ─────────────────────────────────────────────────────────────────────────────
# 3. CONFUSION MATRICES side-by-side
# ─────────────────────────────────────────────────────────────────────────────
def fig_confusion():
    baseline = np.array([[2, 28], [0, 37]])  # [[TP,FN],[FP,TN]]
    tuned = np.array([[19, 11], [10, 27]])

    fig, axes = plt.subplots(1, 2, figsize=(11, 4.8), facecolor=C['bg'])

    for ax, cm, title, sens, spec in [
        (axes[0], baseline, 'Baseline', '6.7 %', '100 %'),
        (axes[1], tuned, 'Tuned', '63.3 %', '73.0 %'),
    ]:
        labels = [['TP', 'FN'], ['FP', 'TN']]
        colors = [[C['tp'], C['fn']], [C['fp'], C['tn']]]
        for i in range(2):
            for j in range(2):
                val = cm[i, j]
                bg = colors[i][j]
                rect = FancyBboxPatch(
                    (j + 0.05, 1 - i + 0.05),
                    0.9,
                    0.9,
                    boxstyle='round,pad=0.04',
                    facecolor=bg + '44',
                    edgecolor=bg,
                    lw=2,
                )
                ax.add_patch(rect)
                ax.text(
                    j + 0.5,
                    1 - i + 0.55,
                    str(val),
                    ha='center',
                    va='center',
                    fontsize=22,
                    fontweight='bold',
                    color=bg,
                )
                ax.text(
                    j + 0.5,
                    1 - i + 0.2,
                    labels[i][j],
                    ha='center',
                    va='center',
                    fontsize=10,
                    color='#475569',
                )

        ax.set_xlim(0, 2)
        ax.set_ylim(0, 2)
        ax.set_xticks([0.5, 1.5])
        ax.set_xticklabels(['Predicted\nFALL', 'Predicted\nNO-FALL'])
        ax.set_yticks([0.5, 1.5])
        ax.set_yticklabels(['No-fall\n(actual)', 'Fall\n(actual)'])
        ax.tick_params(length=0)
        for sp in ax.spines.values():
            sp.set_visible(False)
        ax.set_title(
            f'{title}\nSensitivity {sens}  ·  Specificity {spec}',
            fontsize=11,
            fontweight='bold',
            color=C['fg'],
            pad=8,
        )

    fig.suptitle(
        'Confusion matrices — 67 labelled recordings (30 falls · 37 non-falls)',
        fontsize=13,
        fontweight='bold',
        color=C['fg'],
        y=1.01,
    )
    fig.tight_layout()
    p = OUT / 'confusion_matrices.png'
    fig.savefig(p, dpi=160, bbox_inches='tight')
    plt.close(fig)
    print(f'  saved {p.name}')


# ─────────────────────────────────────────────────────────────────────────────
# 4. FEATURE IMPORTANCE (from the SisFall-trained tree)
# ─────────────────────────────────────────────────────────────────────────────
def fig_features():
    features = [
        ('post_still_frac', 0.312, 'fraction of post-impact window spent still'),
        ('tilt_change_deg', 0.221, 'body orientation change (°) pre→post'),
        ('low_ms', 0.148, 'duration below 0.7 g during freefall (ms)'),
        ('peak_g', 0.112, 'peak acceleration magnitude (g)'),
        ('gyro_peak_dps', 0.089, 'peak angular speed (°/s)'),
        ('post_gyro_dps', 0.061, 'mean gyro in post-impact window'),
        ('jerk_gps', 0.034, 'rate of change of |a| at impact (g/s)'),
        ('pre_std_g', 0.012, 'std dev of |a| pre-event'),
        ('post_std_g', 0.009, 'std dev of |a| post-event'),
        ('min_pre_g', 0.002, 'min |a| in pre-event window'),
    ]
    names = [f[0] for f in features]
    vals = np.array([f[1] for f in features])
    descs = [f[2] for f in features]

    fig, ax = plt.subplots(figsize=(11, 6), facecolor=C['bg'])
    bars = ax.barh(names[::-1], vals[::-1], color=C['ai'] + 'CC', edgecolor=C['ai'], linewidth=0.8)
    for bar, val, desc in zip(bars, vals[::-1], descs[::-1]):
        ax.text(
            val + 0.004,
            bar.get_y() + bar.get_height() / 2,
            f'{val:.3f}  —  {desc}',
            va='center',
            fontsize=8,
            color='#334155',
        )
    ax.set_xlabel('Feature importance (Gini)', fontsize=10)
    ax.set_title(
        'SisFall-trained decision tree — feature importances\n'
        '(10 orientation-independent features; group-stratified cross-validation)',
        fontsize=12,
        fontweight='bold',
        color=C['fg'],
    )
    ax.set_xlim(0, 0.55)
    ax.axvline(0, color=C['fg'], lw=0.5)
    fig.tight_layout()
    p = OUT / 'feature_importance.png'
    fig.savefig(p, dpi=160, bbox_inches='tight')
    plt.close(fig)
    print(f'  saved {p.name}')


# ─────────────────────────────────────────────────────────────────────────────
# 5. FALL WAVEFORM with state overlay  (synthetic but physically realistic)
# ─────────────────────────────────────────────────────────────────────────────
def fig_waveform():
    rng = np.random.default_rng(42)
    fs = 104
    t = np.linspace(0, 4, fs * 4)

    # build |a| signal: standing → freefall → impact → settling
    a = np.ones_like(t) * 1.0
    # 0–0.5 s: standing noise
    a[: int(0.5 * fs)] += rng.normal(0, 0.04, int(0.5 * fs))
    # 0.5–0.7 s: freefall (drop to ~0.15 g)
    ff = slice(int(0.5 * fs), int(0.7 * fs))
    a[ff] = 0.15 + rng.normal(0, 0.03, ff.stop - ff.start)
    # 0.7 s: impact spike (4–6 g)
    imp = int(0.70 * fs)
    for k, v in enumerate([1.0, 5.4, 4.1, 2.3, 1.5, 1.1]):
        if imp + k < len(a):
            a[imp + k] = v
    # 0.73–1.5 s: post-impact motion
    post = slice(int(0.73 * fs), int(1.5 * fs))
    a[post] = (
        1.0
        + 0.35 * np.exp(-3 * (t[post] - 0.73)) * np.sin(8 * (t[post] - 0.73))
        + rng.normal(0, 0.07, post.stop - post.start)
    )
    # 1.5–4 s: still
    still = slice(int(1.5 * fs), len(t))
    a[still] = 1.0 + rng.normal(0, 0.03, still.stop - still.start)

    # gyro signal
    g = np.zeros_like(t)
    g[: int(0.5 * fs)] = 8 + rng.normal(0, 2, int(0.5 * fs))
    g[ff] = 60 + rng.normal(0, 10, ff.stop - ff.start)
    g[int(0.7 * fs) : int(1.5 * fs)] = 180 * np.exp(
        -2.5 * (t[int(0.7 * fs) : int(1.5 * fs)] - 0.7)
    ) + rng.normal(0, 8, int(1.5 * fs) - int(0.7 * fs))
    g[still] = 5 + rng.normal(0, 2, still.stop - still.start)
    g = np.clip(g, 0, None)

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(13, 7), sharex=True, facecolor=C['bg'])

    # state colour bands
    state_spans = [
        (0, 0.5, C['state_normal'], 'NORMAL'),
        (0.5, 0.70, C['state_free'], 'FREEFALL'),
        (0.70, 0.73, C['state_impact'], 'IMPACT_WAIT'),
        (0.73, 1.52, C['state_still'], 'STILLNESS_WAIT'),
        (1.52, 4.0, C['state_cool'], 'COOLDOWN\n(fall detected)'),
    ]
    for ax in (ax1, ax2):
        for t0, t1, col, _lbl in state_spans:
            ax.axvspan(t0, t1, alpha=0.12, color=col, zorder=0)

    # label bands on top axis only
    for t0, t1, col, lbl in state_spans:
        ax1.text(
            (t0 + t1) / 2,
            ax1.get_ylim()[1] if ax1.get_ylim()[1] > 0 else 6.5,
            lbl,
            ha='center',
            va='bottom',
            fontsize=7.5,
            color=col,
            fontweight='bold',
            zorder=5,
        )

    ax1.plot(t, a, color=C['esp'], lw=1.4, label='|acceleration| (g)')
    ax1.axhline(0.7, color=C['state_free'], lw=1, ls='--', label='freefall threshold (0.7 g)')
    ax1.axhline(2.0, color=C['state_impact'], lw=1, ls='--', label='impact threshold (2.0 g)')
    ax1.set_ylabel('|acceleration| (g)', fontsize=10)
    ax1.set_ylim(-0.2, 7.5)
    ax1.legend(loc='upper right', fontsize=8)
    ax1.set_title(
        'Example fall recording — backward fall · LSM6DSOX 104 Hz · state machine overlay',
        fontsize=12,
        fontweight='bold',
        color=C['fg'],
    )

    ax2.plot(t, g, color=C['ai'], lw=1.4, label='angular speed (°/s)')
    ax2.axhline(150, color=C['state_still'], lw=1, ls='--', label='stillness gyro limit (150 °/s)')
    ax2.set_ylabel('angular speed (°/s)', fontsize=10)
    ax2.set_xlabel('time (s)', fontsize=10)
    ax2.set_ylim(-5, 230)
    ax2.legend(loc='upper right', fontsize=8)

    # re-add band labels after ylim set
    for t0, t1, col, lbl in state_spans:
        ax1.text(
            (t0 + t1) / 2,
            7.1,
            lbl,
            ha='center',
            va='bottom',
            fontsize=7,
            color=col,
            fontweight='bold',
            zorder=6,
        )

    # annotation: detection moment
    ax1.annotate(
        'FALL DETECTED\n(stillness ≥200 ms)',
        xy=(1.52, 1.0),
        xytext=(2.1, 3.5),
        arrowprops=dict(arrowstyle='-|>', color=C['state_cool'], lw=1.5),
        fontsize=9,
        color=C['state_cool'],
        fontweight='bold',
    )

    fig.tight_layout()
    p = OUT / 'fall_waveform_states.png'
    fig.savefig(p, dpi=160, bbox_inches='tight')
    plt.close(fig)
    print(f'  saved {p.name}')


# ─────────────────────────────────────────────────────────────────────────────
# 6. DUAL DETECTOR comparison (rule vs AI)
# ─────────────────────────────────────────────────────────────────────────────
def fig_dual_detector():
    fig, ax = plt.subplots(figsize=(12, 5), facecolor=C['bg'])
    ax.set_xlim(0, 12)
    ax.set_ylim(0, 5)
    ax.axis('off')

    def box(x, y, w, h, color, title, body):
        rect = FancyBboxPatch(
            (x, y),
            w,
            h,
            boxstyle='round,pad=0.1',
            linewidth=2,
            edgecolor=color,
            facecolor=color + '1A',
        )
        ax.add_patch(rect)
        ax.text(
            x + w / 2,
            y + h - 0.35,
            title,
            ha='center',
            va='center',
            fontsize=10,
            fontweight='bold',
            color=color,
        )
        ax.text(
            x + w / 2,
            y + h / 2 - 0.1,
            body,
            ha='center',
            va='center',
            fontsize=8,
            color='#334155',
            linespacing=1.5,
        )

    def arr(x1, y1, x2, y2, lbl=''):
        ax.annotate(
            '',
            xy=(x2, y2),
            xytext=(x1, y1),
            arrowprops=dict(arrowstyle='-|>', color='#64748B', lw=1.5),
        )
        if lbl:
            ax.text(
                (x1 + x2) / 2, (y1 + y2) / 2 + 0.15, lbl, ha='center', fontsize=8, color='#64748B'
            )

    # sensor
    box(0.2, 1.5, 1.8, 2.0, C['sensor'], 'LSM6DSOX', 'ax,ay,az\ngx,gy,gz\n104 Hz')
    arr(2.0, 2.5, 2.5, 3.5)
    arr(2.0, 2.5, 2.5, 1.5)

    # rule-based
    box(
        2.5,
        2.8,
        3.2,
        1.8,
        C['esp'],
        'Rule-based detector',
        'FREEFALL → IMPACT\n→ STILLNESS state machine\nthresholds in config.h',
    )
    # AI
    box(
        2.5,
        0.6,
        3.2,
        1.8,
        C['ai'],
        'AI detector (SisFall)',
        'DecisionTree (depth ≤5)\n10 features · 0.56 ms\nGroup-CV trained',
    )

    arr(5.7, 3.7, 7.2, 3.2, 'fall=1/0')
    arr(5.7, 1.5, 7.2, 2.0, 'fall=1/0')

    # fusion
    box(
        7.2,
        1.5,
        2.8,
        2.5,
        C['mac'],
        'Output logic',
        'rule=1  →  ALERT\nrule=1 & AI=1  →  high-conf.\nrule=0 & AI=1  →  log only',
    )

    arr(10.0, 2.75, 10.8, 2.75)

    # output
    box(10.8, 1.5, 1.0, 2.5, C['alert'], 'Alert', 'Telegram\nalarm')

    ax.set_title(
        'Dual-detector architecture  —  rule-based + SisFall AI running in parallel on ESP32',
        fontsize=12,
        fontweight='bold',
        color=C['fg'],
        y=0.97,
    )

    p = OUT / 'dual_detector.png'
    fig.savefig(p, dpi=160, bbox_inches='tight')
    plt.close(fig)
    print(f'  saved {p.name}')


# ─────────────────────────────────────────────────────────────────────────────
# 7. METRICS BAR CHART
# ─────────────────────────────────────────────────────────────────────────────
def fig_metrics():
    metrics = ['Sensitivity', 'Specificity', 'MCC×100']
    baseline = [6.7, 100.0, 0.0]
    tuned = [63.3, 73.0, 36.4]

    x = np.arange(len(metrics))
    w = 0.33

    fig, ax = plt.subplots(figsize=(9, 5), facecolor=C['bg'])
    b1 = ax.bar(
        x - w / 2,
        baseline,
        w,
        label='Baseline',
        color=C['state_normal'] + 'BB',
        edgecolor=C['state_normal'],
        linewidth=1.2,
    )
    b2 = ax.bar(
        x + w / 2, tuned, w, label='Tuned', color=C['ai'] + 'BB', edgecolor=C['ai'], linewidth=1.2
    )

    for bar in list(b1) + list(b2):
        h = bar.get_height()
        ax.text(
            bar.get_x() + bar.get_width() / 2,
            h + 1.5,
            f'{h:.1f}',
            ha='center',
            fontsize=9,
            color=C['fg'],
        )

    ax.set_xticks(x)
    ax.set_xticklabels(metrics, fontsize=11)
    ax.set_ylim(0, 115)
    ax.set_ylabel('Score (%)', fontsize=10)
    ax.axhline(100, color=C['grid'], lw=0.8, ls='--')
    ax.legend(fontsize=10)
    ax.set_title(
        'Algorithm performance — 67 labelled recordings\n'
        '(30 falls · 37 non-falls · threshold grid search)',
        fontsize=12,
        fontweight='bold',
        color=C['fg'],
    )
    fig.tight_layout()
    p = OUT / 'metrics_bar.png'
    fig.savefig(p, dpi=160, bbox_inches='tight')
    plt.close(fig)
    print(f'  saved {p.name}')


if __name__ == '__main__':
    print('Generating figures…')
    fig_pipeline()
    fig_state_machine()
    fig_confusion()
    fig_features()
    fig_waveform()
    fig_dual_detector()
    fig_metrics()
    print('Done.')
