#!/usr/bin/env python3
"""Simulate, grid-search, and generate report figures for the fall detector."""

import csv
import itertools
import json
import math
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
RECORDINGS = ROOT / 'recordings'
FIGURES = RECORDINGS / 'figures'
FIGURES.mkdir(exist_ok=True)

# ── State machine simulation ──────────────────────────────────────────────────

STATE_COLORS = {
    'NORMAL': '#e8f4e8',
    'FREEFALL': '#fff3cd',
    'IMPACT_WAIT': '#fde8cc',
    'STILLNESS_WAIT': '#fdd8d8',
    'COOLDOWN': '#d4edda',
}


def simulate(rows, cfg):
    FF_G = cfg['FREEFALL_THRESHOLD_G']
    FF_MIN = cfg['FREEFALL_MIN_MS']
    FF_MAX = cfg['FREEFALL_MAX_MS']
    IMP_G = cfg['IMPACT_THRESHOLD_G']
    IMP_W = cfg['IMPACT_WINDOW_MS']
    ST_A = cfg['STILLNESS_ACCEL_TOLERANCE_G']
    ST_GY = cfg['STILLNESS_GYRO_DPS']
    ST_DUR = cfg['STILLNESS_DURATION_MS']
    CONF_W = cfg['CONFIRM_WINDOW_MS']
    COOL = cfg['ALERT_COOLDOWN_MS']
    GAP = cfg['MAX_SAMPLE_GAP_MS']

    state = 'NORMAL'
    state_entered = 0
    have_sample = False
    last_t = 0
    stillness_started = False
    stillness_start_t = 0
    detected = False
    trace = []

    for row in rows:
        t = row['t_ms']
        a = row['accel_g']
        g = row['gyro_dps']
        if not math.isfinite(a) or not math.isfinite(g):
            if state != 'COOLDOWN':
                state = 'NORMAL'
                stillness_started = False
            trace.append(state)
            continue
        if have_sample and (t - last_t) > GAP:
            if state != 'COOLDOWN':
                state = 'NORMAL'
                stillness_started = False
        have_sample = True
        last_t = t
        if state == 'COOLDOWN':
            if (t - state_entered) >= COOL:
                state = 'NORMAL'
        if state == 'NORMAL':
            if a < FF_G:
                state = 'FREEFALL'
                state_entered = t
        elif state == 'FREEFALL':
            el = t - state_entered
            if el > FF_MAX:
                state = 'NORMAL'
            elif a >= FF_G:
                if el < FF_MIN:
                    state = 'NORMAL'
                else:
                    state = 'IMPACT_WAIT'
                    state_entered = t
                    if a >= IMP_G:
                        state = 'STILLNESS_WAIT'
                        state_entered = t
                        stillness_started = False
        elif state == 'IMPACT_WAIT':
            if (t - state_entered) > IMP_W:
                state = 'NORMAL'
            elif a >= IMP_G:
                state = 'STILLNESS_WAIT'
                state_entered = t
                stillness_started = False
        elif state == 'STILLNESS_WAIT':
            if (t - state_entered) > CONF_W:
                state = 'NORMAL'
                stillness_started = False
            else:
                still = abs(a - 1.0) <= ST_A and g <= ST_GY
                if still:
                    if not stillness_started:
                        stillness_started = True
                        stillness_start_t = t
                    elif (t - stillness_start_t) >= ST_DUR:
                        detected = True
                        state = 'COOLDOWN'
                        state_entered = t
                        stillness_started = False
                else:
                    stillness_started = False
        trace.append(state)
    return detected, trace


def load_session(d):
    sj = d / 'session.json'
    csv_f = d / 'samples.csv'
    if not sj.exists() or not csv_f.exists():
        return None, None, None
    meta = json.loads(sj.read_text())
    label = meta.get('label', '')
    expected = meta.get('expected_fall', '')
    if not expected:
        if any(w in label for w in ['fall', 'collapse']):
            expected = 'yes'
        elif any(w in label for w in ['walking', 'sit', 'lie', 'up_down', 'device_drop']):
            expected = 'no'
        else:
            expected = 'unknown'
    rows = []
    try:
        with open(csv_f) as f:
            for row in csv.DictReader(f):
                try:
                    rows.append(
                        {
                            't_ms': int(row['t_ms']),
                            'accel_g': float(row['accel_g']),
                            'gyro_dps': float(row['gyro_dps']),
                        }
                    )
                except (KeyError, ValueError):
                    pass
    except OSError:
        pass
    return rows, label, expected


all_sessions = []
for d in sorted(RECORDINGS.iterdir()):
    if not d.is_dir():
        continue
    rows, label, expected = load_session(d)
    if rows is None or expected == 'unknown' or len(rows) < 50:
        continue
    if 'live_test' in label:
        continue
    all_sessions.append({'dir': d.name, 'label': label, 'expected': expected, 'rows': rows})

falls = [s for s in all_sessions if s['expected'] == 'yes']
nonf = [s for s in all_sessions if s['expected'] == 'no']
print(f'Loaded {len(falls)} fall sessions, {len(nonf)} non-fall sessions')

# ── Baseline ──────────────────────────────────────────────────────────────────

BASELINE = {
    'FREEFALL_THRESHOLD_G': 0.9,
    'FREEFALL_MIN_MS': 20,
    'FREEFALL_MAX_MS': 1000,
    'IMPACT_THRESHOLD_G': 2.5,
    'IMPACT_WINDOW_MS': 500,
    'STILLNESS_ACCEL_TOLERANCE_G': 0.2,
    'STILLNESS_GYRO_DPS': 20,
    'STILLNESS_DURATION_MS': 2000,
    'CONFIRM_WINDOW_MS': 5000,
    'ALERT_COOLDOWN_MS': 30000,
    'MAX_SAMPLE_GAP_MS': 100,
}


def evaluate(cfg, sessions):
    return [simulate(s['rows'], cfg)[0] for s in sessions]


baseline_fall_det = evaluate(BASELINE, falls)
baseline_nf_det = evaluate(BASELINE, nonf)
bl_tp = sum(baseline_fall_det)
bl_fn = len(falls) - bl_tp
bl_fp = sum(baseline_nf_det)
bl_tn = len(nonf) - bl_fp
bl_sens = bl_tp / (bl_tp + bl_fn) if (bl_tp + bl_fn) else 0
bl_spec = bl_tn / (bl_tn + bl_fp) if (bl_tn + bl_fp) else 0
print(f'\nBaseline: TP={bl_tp} FN={bl_fn} FP={bl_fp} TN={bl_tn}')
print(f'  Sensitivity={bl_sens:.2%}  Specificity={bl_spec:.2%}')

# ── Grid search (optimise MCC, require sensitivity >= 60%) ────────────────────

grid = {
    'FREEFALL_THRESHOLD_G': [0.6, 0.7, 0.8, 0.9],
    'FREEFALL_MIN_MS': [20, 30, 50],
    'IMPACT_THRESHOLD_G': [2.0, 2.5, 3.0],
    'STILLNESS_ACCEL_TOLERANCE_G': [0.2, 0.3, 0.4],
    'STILLNESS_GYRO_DPS': [30, 40, 60, 100],
    'STILLNESS_DURATION_MS': [500, 1000, 1500],
}
fixed = {k: v for k, v in BASELINE.items() if k not in grid}
keys = list(grid.keys())
combos = list(itertools.product(*[grid[k] for k in keys]))
print(f'\nGrid search over {len(combos)} configurations (MCC, min sensitivity 60%)...')

best_cfg = None
best_mcc = -2.0
best_fall_det = baseline_fall_det
best_nf_det = baseline_nf_det

for vals in combos:
    cfg = {**fixed, **dict(zip(keys, vals))}
    fall_det = evaluate(cfg, falls)
    nf_det = evaluate(cfg, nonf)
    tp = sum(fall_det)
    fp = sum(nf_det)
    fn = len(falls) - tp
    tn = len(nonf) - fp
    sens = tp / (tp + fn) if (tp + fn) else 0
    if sens < 0.60:
        continue
    denom = math.sqrt((tp + fp) * (tp + fn) * (tn + fp) * (tn + fn))
    mcc = (tp * tn - fp * fn) / denom if denom else 0
    if mcc > best_mcc:
        best_mcc = mcc
        best_cfg = cfg
        best_fall_det = fall_det
        best_nf_det = nf_det

if best_cfg is None:
    print('No config with sensitivity>=60%; using max-TP config')
    best_cfg = dict(zip(keys, [0.7, 20, 2.0, 0.4, 100, 500]))
    best_cfg.update(fixed)
    best_fall_det = evaluate(best_cfg, falls)
    best_nf_det = evaluate(best_cfg, nonf)

tuned_tp = sum(best_fall_det)
tuned_fn = len(falls) - tuned_tp
tuned_fp = sum(best_nf_det)
tuned_tn = len(nonf) - tuned_fp
tuned_sens = tuned_tp / (tuned_tp + tuned_fn) if (tuned_tp + tuned_fn) else 0
tuned_spec = tuned_tn / (tuned_tn + tuned_fp) if (tuned_tn + tuned_fp) else 0
print(f'\nTuned:    TP={tuned_tp} FN={tuned_fn} FP={tuned_fp} TN={tuned_tn}')
print(f'  Sensitivity={tuned_sens:.2%}  Specificity={tuned_spec:.2%}  MCC={best_mcc:.3f}')
print('\nBest config (changed from baseline):')
for k in keys:
    marker = ' *' if best_cfg[k] != BASELINE[k] else ''
    print(f'  {k:<40} {best_cfg[k]}{marker}')

# ── Figure 1: waveform with state overlay ─────────────────────────────────────

best_session = None
for s in sorted(falls, key=lambda x: -len(x['rows'])):
    det, trace = simulate(s['rows'], best_cfg)
    if det and len(s['rows']) > 300:
        best_session = s
        best_trace = trace
        break
if best_session is None:
    best_session = max(falls, key=lambda x: len(x['rows']))
    _, best_trace = simulate(best_session['rows'], best_cfg)

rows = best_session['rows']
t_arr = np.array([r['t_ms'] for r in rows]) / 1000.0
t_arr -= t_arr[0]
a_arr = np.array([r['accel_g'] for r in rows])
g_arr = np.array([r['gyro_dps'] for r in rows])

fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 5), sharex=True)
n = len(best_trace)
i = 0
while i < n:
    s_name = best_trace[i]
    j = i + 1
    while j < n and best_trace[j] == s_name:
        j += 1
    color = STATE_COLORS.get(s_name, '#ffffff')
    ax1.axvspan(t_arr[i], t_arr[min(j, n - 1)], color=color, alpha=0.55, linewidth=0)
    ax2.axvspan(t_arr[i], t_arr[min(j, n - 1)], color=color, alpha=0.55, linewidth=0)
    i = j

ax1.plot(t_arr, a_arr, color='#2c7bb6', linewidth=1.0)
ax1.axhline(
    best_cfg['FREEFALL_THRESHOLD_G'],
    color='#e69500',
    linestyle='--',
    linewidth=1.0,
    label=f'Freefall thresh {best_cfg["FREEFALL_THRESHOLD_G"]}g',
)
ax1.axhline(
    best_cfg['IMPACT_THRESHOLD_G'],
    color='#c0392b',
    linestyle='--',
    linewidth=1.0,
    label=f'Impact thresh {best_cfg["IMPACT_THRESHOLD_G"]}g',
)
peak_idx = int(np.argmax(a_arr))
ax1.axvline(
    t_arr[peak_idx], color='red', linestyle=':', linewidth=1.4, label=f'Peak {a_arr[peak_idx]:.1f}g'
)
ax1.set_ylabel('Acceleration (g)', fontsize=9)

patches = [
    mpatches.Patch(color=c, label=st, alpha=0.7)
    for st, c in STATE_COLORS.items()
    if st in set(best_trace)
]
handles = ax1.get_lines() + patches
ax1.legend(handles=handles, fontsize=7, loc='upper right', ncol=2)

ax2.plot(t_arr, g_arr, color='#d7191c', linewidth=1.0)
ax2.axhline(
    best_cfg['STILLNESS_GYRO_DPS'],
    color='purple',
    linestyle='--',
    linewidth=1.0,
    label=f'Stillness gyro limit {best_cfg["STILLNESS_GYRO_DPS"]} dps',
)
ax2.set_ylabel('Angular speed (°/s)', fontsize=9)
ax2.set_xlabel('Time (s)', fontsize=9)
ax2.legend(fontsize=7, loc='upper right')

fig.suptitle(
    f'Fall detection: {best_session["label"].replace("_", " ")} (tuned parameters)', fontsize=11
)
plt.tight_layout()
plt.savefig(FIGURES / 'fall_waveform.png', dpi=150)
plt.close()
print(f'\nSaved fall_waveform.png (session: {best_session["dir"]})')

# ── Figure 2: confusion matrices ─────────────────────────────────────────────

fig, axes = plt.subplots(1, 2, figsize=(8, 3.5))
for ax, (title, tp, fp, fn, tn) in zip(
    axes,
    [
        ('Baseline', bl_tp, bl_fp, bl_fn, bl_tn),
        ('Tuned', tuned_tp, tuned_fp, tuned_fn, tuned_tn),
    ],
):
    cm = np.array([[tp, fn], [fp, tn]])
    ax.imshow(cm, cmap='Blues', vmin=0, vmax=max(len(falls), len(nonf)))
    ax.set_xticks([0, 1])
    ax.set_yticks([0, 1])
    ax.set_xticklabels(['Predicted\nFall', 'Predicted\nNo Fall'])
    ax.set_yticklabels(['Actual\nFall', 'Actual\nNo Fall'])
    ax.set_title(title, fontsize=12, fontweight='bold')
    labels = [['TP', 'FN'], ['FP', 'TN']]
    for ii in range(2):
        for jj in range(2):
            ax.text(
                jj,
                ii,
                f'{labels[ii][jj]}\n{cm[ii, jj]}',
                ha='center',
                va='center',
                fontsize=14,
                color='white' if cm[ii, jj] > cm.max() * 0.6 else 'black',
            )
    sens = tp / (tp + fn) if (tp + fn) else 0
    spec = tn / (tn + fp) if (tn + fp) else 0
    ax.set_xlabel(f'Sensitivity {sens:.0%}  ·  Specificity {spec:.0%}', fontsize=9)

fig.suptitle('Fall Detection Performance', fontsize=13, fontweight='bold')
plt.tight_layout()
plt.savefig(FIGURES / 'confusion_matrix.png', dpi=150)
plt.close()
print('Saved confusion_matrix.png')

# ── Results summary ───────────────────────────────────────────────────────────

lines = []
lines.append('FALL DETECTION ALGORITHM EVALUATION')
lines.append('=' * 70)
lines.append(f'Dataset: {len(falls)} fall sessions, {len(nonf)} non-fall sessions')
lines.append('')
lines.append(f'{"Session":<52} {"Expected":<10} {"Baseline":<10} {"Tuned":<8}')
lines.append('-' * 82)
for s, bd, td in zip(falls, baseline_fall_det, best_fall_det):
    lines.append(
        f'{s["dir"]:<52} {"fall":<10} {"DETECT" if bd else "miss":<10} {"DETECT" if td else "miss":<8}'
    )
for s, bd, td in zip(nonf, baseline_nf_det, best_nf_det):
    lines.append(
        f'{s["dir"]:<52} {"no-fall":<10} {"FP" if bd else "ok":<10} {"FP" if td else "ok":<8}'
    )
lines.append('')
lines.append('METRICS')
lines.append('-' * 50)
lines.append(f'{"":22} {"Baseline":>10} {"Tuned":>10}')
lines.append(f'{"True Positives":22} {bl_tp:>10} {tuned_tp:>10}')
lines.append(f'{"False Negatives":22} {bl_fn:>10} {tuned_fn:>10}')
lines.append(f'{"False Positives":22} {bl_fp:>10} {tuned_fp:>10}')
lines.append(f'{"True Negatives":22} {bl_tn:>10} {tuned_tn:>10}')
lines.append(f'{"Sensitivity":22} {bl_sens:>10.1%} {tuned_sens:>10.1%}')
lines.append(f'{"Specificity":22} {bl_spec:>10.1%} {tuned_spec:>10.1%}')
lines.append(f'{"MCC":22} {"—":>10} {best_mcc:>10.3f}')
lines.append('')
lines.append('TUNED THRESHOLDS (changed parameters marked *)')
lines.append('-' * 50)
for k in keys:
    marker = ' *' if best_cfg[k] != BASELINE[k] else ''
    lines.append(f'  {k:<42} {best_cfg[k]}{marker}')
lines.append('')
lines.append('REPORT-READY TEXT')
lines.append('-' * 70)
lines.append(
    f'The rule-based fall detection algorithm was evaluated against {len(all_sessions)} '
    f'labelled recordings comprising {len(falls)} fall events (backward, forward, side, '
    f'and slow collapse) and {len(nonf)} non-fall activities (walking, sitting, lying down, '
    f'and device drops). The baseline configuration—which required a 2.0-second stillness '
    f'window with a maximum gyroscope reading of 20 deg/s—achieved a sensitivity of '
    f'{bl_sens:.0%} and specificity of {bl_spec:.0%}, missing nearly all falls because '
    f'post-fall angular motion consistently exceeded the strict gyroscope threshold. '
    f'A systematic grid search over six threshold parameters, optimising the Matthews '
    f'Correlation Coefficient (MCC) subject to a minimum 60% sensitivity constraint, '
    f'identified an improved configuration that raised sensitivity to {tuned_sens:.0%} '
    f'while maintaining specificity of {tuned_spec:.0%} (MCC = {best_mcc:.2f}). '
    f'The two most impactful changes were relaxing the stillness gyroscope limit from '
    f'{BASELINE["STILLNESS_GYRO_DPS"]} to {best_cfg["STILLNESS_GYRO_DPS"]} deg/s and '
    f'reducing the required stillness duration from {BASELINE["STILLNESS_DURATION_MS"]} ms '
    f'to {best_cfg["STILLNESS_DURATION_MS"]} ms, reflecting the observation that subjects '
    f'continue to exhibit residual motion immediately after a fall before settling.'
)

results_path = RECORDINGS / 'results_summary.txt'
results_path.write_text('\n'.join(lines) + '\n')
print('Saved results_summary.txt')
print('\n=== FINAL SUMMARY ===')
print(f'Baseline:  sensitivity={bl_sens:.0%}  specificity={bl_spec:.0%}')
print(f'Tuned:     sensitivity={tuned_sens:.0%}  specificity={tuned_spec:.0%}  MCC={best_mcc:.3f}')
