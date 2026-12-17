#!/usr/bin/env python3
"""Train a fall / not-fall classifier on SisFall and test it on our own recordings.

Two stages, matching the firmware:
  Stage A (rule): every acceleration peak >= CANDIDATE_G is a candidate event.
  Stage B (model): features around the candidate decide fall or not.

Features use only orientation-independent quantities (|a|, |w| and the angle
between gravity before and after the event), because SisFall's sensor was mounted
differently from ours. SisFall (200 Hz, ADXL345 + ITG3200) is converted to g and
degrees/s and resampled to our 104 Hz before features are computed.

Usage:
  .context/ml-venv/bin/python tools/fall_model.py --sisfall .context/datasets/sisfall \
      --ours recordings --since 20261214T16
Needs requirements-ml.txt (scikit-learn wheels exist for Python 3.11-3.14).
"""

import argparse
import csv
import json
import pickle
import re
import sys
from pathlib import Path

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupKFold
from sklearn.tree import DecisionTreeClassifier, export_text

FS = 104.0
CANDIDATE_G = 1.8  # Stage A: peaks below this are never falls (checked on SisFall below)
SEPARATION_S = 5.0  # one candidate per 5 s
POST_REQUIRED_S = 3.0  # need this much data after the peak to judge stillness
ACC_LSB_G = 32 / 8192  # ADXL345: +-16 g, 13 bit
GYRO_LSB_DPS = 4000 / 65536  # ITG3200: +-2000 deg/s, 16 bit

FEATURES = [
    'peak_g',
    'min_pre_g',
    'low_ms',
    'jerk_gps',
    'gyro_peak_dps',
    'pre_std_g',
    'post_std_g',
    'post_gyro_dps',
    'post_still_frac',
    'tilt_change_deg',
]
IMPACT_ONLY = FEATURES[:6]  # what is known at the moment of impact
FILE_RE = re.compile(r'([DF])(\d\d)_(S[AE]\d\d)_R(\d\d)\.txt$')


# ---------------------------------------------------------------- loading
def resample(t_src, values, duration):
    grid = np.arange(0, duration, 1 / FS)
    return np.column_stack([np.interp(grid, t_src, values[:, k]) for k in range(values.shape[1])])


def load_sisfall_file(path):
    text = path.read_text().replace(';', '')
    rows = [line.split(',') for line in text.splitlines() if line.count(',') == 8]
    raw = np.array(rows, dtype=float)
    acc = raw[:, 0:3] * ACC_LSB_G
    gyro = raw[:, 3:6] * GYRO_LSB_DPS
    # 2-sample average before downsampling 200 -> 104 Hz (simple anti-aliasing).
    both = np.column_stack([acc, gyro])
    both = (both + np.vstack([both[:1], both[:-1]])) / 2
    t = np.arange(len(both)) / 200.0
    out = resample(t, both, t[-1])
    return out[:, :3], out[:, 3:]


def load_sisfall(folder, cache):
    if cache.exists():
        with cache.open('rb') as f:
            return pickle.load(f)
    items = []
    for path in sorted(folder.glob('S*/*.txt')):
        m = FILE_RE.search(path.name)
        if not m:
            continue
        acc, gyro = load_sisfall_file(path)
        items.append(
            {
                'name': path.name,
                'kind': m[1],
                'code': m[1] + m[2],
                'subject': m[3],
                'elderly': m[3].startswith('SE'),
                'acc': acc.astype(np.float32),
                'gyro': gyro.astype(np.float32),
            }
        )
    with cache.open('wb') as f:
        pickle.dump(items, f)
    return items


def load_ours(folder, since):
    items = []
    for meta_path in sorted(folder.glob('*/session.json')):
        if meta_path.parent.name < since:
            continue
        meta = json.loads(meta_path.read_text())
        with (meta_path.parent / 'samples.csv').open() as f:
            rows = list(csv.DictReader(f))
        if len(rows) < 2 * FS or meta.get('expected_fall') not in ('yes', 'no'):
            continue
        num = np.array([[float(r[k]) for k in ('ax', 'ay', 'az', 'gx', 'gy', 'gz')] for r in rows])
        items.append(
            {
                'name': meta_path.parent.name,
                'label': meta['label'],
                'kind': 'F' if meta['expected_fall'] == 'yes' else 'D',
                'multi': meta['expected_fall'] == 'yes' and meta.get('elapsed_s', 0) > 30,
                'acc': num[:, :3],
                'gyro': num[:, 3:],
                'rows': rows,
            }
        )
    return items


# ---------------------------------------------------------------- stage A + features
def candidates(acc_mag):
    """Indices of local peaks >= CANDIDATE_G, at least SEPARATION_S apart (largest first)."""
    order = np.argsort(acc_mag)[::-1]
    chosen = []
    gap = int(SEPARATION_S * FS)
    for i in order:
        if acc_mag[i] < CANDIDATE_G:
            break
        if all(abs(i - j) >= gap for j in chosen):
            chosen.append(int(i))
    return sorted(chosen)


def window(x, i, start_s, end_s):
    a = max(0, i + int(start_s * FS))
    b = min(len(x), i + int(end_s * FS))
    return x[a:b]


def features(acc, gyro, i):
    mag = np.linalg.norm(acc, axis=1)
    wmag = np.linalg.norm(gyro, axis=1)
    pre_low = window(mag, i, -1.5, 0)
    run = best = 0
    for v in pre_low:
        run = run + 1 if v < 0.8 else 0
        best = max(best, run)
    impact = window(mag, i, -0.5, 0.5)
    post_a = window(mag, i, 1.0, 6.0)
    post_w = window(wmag, i, 1.0, 6.0)
    still = (np.abs(post_a - 1) < 0.15) & (post_w < 20)
    before = window(acc, i, -2.5, -1.0).mean(axis=0)
    after = window(acc, i, 1.5, 6.0).mean(axis=0)
    cos = np.dot(before, after) / (np.linalg.norm(before) * np.linalg.norm(after) + 1e-9)
    return [
        mag[i],
        window(mag, i, -1.0, 0).min(),
        best / FS * 1000,
        np.abs(np.diff(impact)).max() * FS if len(impact) > 1 else 0,
        window(wmag, i, -0.5, 0.5).max(),
        window(mag, i, -2.5, -0.5).std() if i > 0.5 * FS else 0,
        post_a.std(),
        post_w.mean(),
        still.mean(),
        np.degrees(np.arccos(np.clip(cos, -1, 1))),
    ]


def events(items):
    """One row per candidate with enough data after it to judge stillness."""
    X, y, groups, info = [], [], [], []
    skipped = 0
    for it in items:
        mag = np.linalg.norm(it['acc'], axis=1)
        cands = candidates(mag)
        if it['kind'] == 'F' and not it.get('multi') and cands:
            cands = [max(cands, key=lambda i: mag[i])]  # the fall itself, not later bumps
        for i in cands:
            if len(mag) - i < POST_REQUIRED_S * FS or i < 1.0 * FS:
                skipped += 1
                continue
            X.append(features(it['acc'], it['gyro'], i))
            y.append(1 if it['kind'] == 'F' else 0)
            groups.append(it.get('subject', 'ours'))
            info.append(
                {
                    'name': it['name'],
                    'code': it.get('code', it.get('label')),
                    'elderly': it.get('elderly', False),
                    't': i / FS,
                }
            )
    return np.array(X), np.array(y), np.array(groups), info, skipped


# ---------------------------------------------------------------- evaluation
def scores(y, p):
    tp = int(((p == 1) & (y == 1)).sum())
    fn = int(((p == 0) & (y == 1)).sum())
    tn = int(((p == 0) & (y == 0)).sum())
    fp = int(((p == 1) & (y == 0)).sum())
    sens = tp / (tp + fn) if tp + fn else float('nan')
    spec = tn / (tn + fp) if tn + fp else float('nan')
    return {'sensitivity': sens, 'specificity': spec, 'tp': tp, 'fn': fn, 'tn': tn, 'fp': fp}


def models():
    return {
        'Random forest (all features)': (
            FEATURES,
            lambda: RandomForestClassifier(
                n_estimators=200, min_samples_leaf=3, class_weight='balanced', random_state=0
            ),
        ),
        'Decision tree, depth 4 (ESP32-sized)': (
            FEATURES,
            lambda: DecisionTreeClassifier(max_depth=4, class_weight='balanced', random_state=0),
        ),
        'Random forest (impact only, no stillness)': (
            IMPACT_ONLY,
            lambda: RandomForestClassifier(
                n_estimators=200, min_samples_leaf=3, class_weight='balanced', random_state=0
            ),
        ),
    }


def cross_validate(X, y, groups, info):
    results = {}
    elderly = np.array([d['elderly'] for d in info])
    for name, (cols, make) in models().items():
        idx = [FEATURES.index(c) for c in cols]
        pred = np.zeros_like(y)
        for train, test in GroupKFold(n_splits=5).split(X, y, groups):
            clf = make().fit(X[train][:, idx], y[train])
            pred[test] = clf.predict(X[test][:, idx])
        results[name] = {'all': scores(y, pred), 'elderly_adl': scores(y[elderly], pred[elderly])}
    return results


def fmt(s):
    return (
        f'{s["sensitivity"] * 100:5.1f}% falls caught ({s["tp"]}/{s["tp"] + s["fn"]}), '
        f'{s["specificity"] * 100:5.1f}% normal correctly ignored ({s["tn"]}/{s["tn"] + s["fp"]})'
    )


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--sisfall', type=Path, default=Path('.context/datasets/sisfall'))
    parser.add_argument('--ours', type=Path, default=Path('recordings'))
    parser.add_argument(
        '--since', default='20261214T16', help='our recordings made with the LSM6DSOX'
    )
    parser.add_argument('--out', type=Path, default=Path('recordings/ml-results.json'))
    args = parser.parse_args()

    print('Loading SisFall (first run converts 4,500 files; cached afterwards)...', flush=True)
    sis = load_sisfall(args.sisfall, args.sisfall.parent / 'sisfall_104hz.pkl')
    falls = [it for it in sis if it['kind'] == 'F']
    peaks = np.array([np.linalg.norm(it['acc'], axis=1).max() for it in falls])
    stage_a = (peaks >= CANDIDATE_G).mean()
    print(
        f'{len(sis)} SisFall recordings ({len(falls)} falls); Stage A keeps '
        f'{stage_a * 100:.1f}% of falls (peak >= {CANDIDATE_G} g)'
    )

    X, y, groups, info, skipped = events(sis)
    print(
        f'{len(y)} candidate events ({int(y.sum())} falls, {int((y == 0).sum())} normal); '
        f'{skipped} skipped (too close to start/end)'
    )

    print('\nCross-validation on SisFall (5 folds, test people never seen in training):')
    cv = cross_validate(X, y, groups, info)
    for name, r in cv.items():
        print(
            f'  {name}\n    all people:   {fmt(r["all"])}\n    elderly ADLs: '
            f'{r["elderly_adl"]["specificity"] * 100:.1f}% normal correctly ignored '
            f'({r["elderly_adl"]["tn"]}/{r["elderly_adl"]["tn"] + r["elderly_adl"]["fp"]})'
        )

    ours = load_ours(args.ours, args.since)
    Xo, yo, _, info_o, skipped_o = events(ours)
    print(
        f'\nOur LSM6DSOX recordings: {len(ours)} recordings -> {len(yo)} candidate events '
        f'({int(yo.sum())} falls, {int((yo == 0).sum())} normal); {skipped_o} skipped '
        f'(recording ended < {POST_REQUIRED_S:.0f} s after the impact)'
    )
    test = {}
    final = {}
    for name, (cols, make) in models().items():
        idx = [FEATURES.index(c) for c in cols]
        clf = make().fit(X[:, idx], y)
        final[name] = clf
        if len(yo):
            p = clf.predict(Xo[:, idx])
            test[name] = {
                'scores': scores(yo, p),
                'events': [
                    {**d, 'label': int(t), 'pred': int(q)} for d, t, q in zip(info_o, yo, p)
                ],
            }
            print(f'  {name}: {fmt(test[name]["scores"])}')

    tree = final['Decision tree, depth 4 (ESP32-sized)']
    tree_text = export_text(tree, feature_names=FEATURES)
    rf = final['Random forest (all features)']
    importance = sorted(zip(FEATURES, rf.feature_importances_), key=lambda kv: -kv[1])
    print('\nMost useful features (random forest):')
    for k, v in importance:
        print(f'  {k:<16} {v:.3f}')
    print('\nDecision tree (small enough for the ESP32):\n' + tree_text)

    args.out.write_text(
        json.dumps(
            {
                'candidate_g': CANDIDATE_G,
                'stage_a_fall_recall': stage_a,
                'sisfall_events': {'falls': int(y.sum()), 'normal': int((y == 0).sum())},
                'cross_validation': cv,
                'ours_test': test,
                'feature_importance': importance,
                'tree': tree_text,
            },
            indent=2,
            default=float,
        )
    )
    with (args.out.parent / 'fall_models.pkl').open('wb') as f:
        pickle.dump({'features': FEATURES, 'models': final}, f)
    print(f'Results saved to {args.out}')


if __name__ == '__main__':
    sys.exit(main())
