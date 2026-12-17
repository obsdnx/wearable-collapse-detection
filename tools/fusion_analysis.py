#!/usr/bin/env python3
"""Sensor-fusion ablation, fainting subgroup and end-to-end evaluation on SisFall.

Questions answered (same Stage A candidates and GroupKFold-by-person as fall_model.py):
  1. Does fusing accelerometer and gyroscope beat either sensor alone?
  2. How well are fainting falls (F06, F07, F13-F15) detected, the closest SisFall
     match to a hypoglycaemic collapse?
  3. End to end per recording: a fall counts as caught only if Stage A found a candidate
     AND the classifier said fall; an activity counts as a false alarm if any of its
     candidates was called a fall. Candidate-level scores hide Stage A misses.

Run with the ML venv: .context/ml-venv/bin/python tools/fusion_analysis.py
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.model_selection import GroupKFold
from sklearn.tree import DecisionTreeClassifier

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fall_model as fm  # noqa: E402

FAINTING = {'F06', 'F07', 'F13', 'F14', 'F15'}
# Extra single-sensor stillness features so each sensor has its own post-fall measure.
EXTRA = ['post_still_acc_frac', 'post_still_gyro_frac']
ALL = fm.FEATURES + EXTRA
SETS = {
    'Accelerometer only': [
        'peak_g',
        'min_pre_g',
        'low_ms',
        'jerk_gps',
        'pre_std_g',
        'post_std_g',
        'post_still_acc_frac',
        'tilt_change_deg',
    ],
    'Gyroscope only': ['gyro_peak_dps', 'post_gyro_dps', 'post_still_gyro_frac'],
    'Fused (deployed features)': fm.FEATURES,
}
MODELS = {
    'Decision tree, depth 4': lambda: DecisionTreeClassifier(
        max_depth=4, class_weight='balanced', random_state=0
    ),
    'Random forest': lambda: RandomForestClassifier(
        n_estimators=200, min_samples_leaf=3, class_weight='balanced', random_state=0, n_jobs=-1
    ),
}


def extra_features(acc, gyro, i):
    post_a = fm.window(np.linalg.norm(acc, axis=1), i, 1.0, 6.0)
    post_w = fm.window(np.linalg.norm(gyro, axis=1), i, 1.0, 6.0)
    return [(np.abs(post_a - 1) < 0.15).mean(), (post_w < 20).mean()]


def events(items):
    """Like fm.events, plus the extra features and a per-recording index."""
    X, y, groups, rec = [], [], [], []
    for r, it in enumerate(items):
        mag = np.linalg.norm(it['acc'], axis=1)
        cands = fm.candidates(mag)
        if it['kind'] == 'F' and not it.get('multi') and cands:
            cands = [max(cands, key=lambda i: mag[i])]
        for i in cands:
            if len(mag) - i < fm.POST_REQUIRED_S * fm.FS or i < 1.0 * fm.FS:
                continue
            X.append(
                fm.features(it['acc'], it['gyro'], i) + extra_features(it['acc'], it['gyro'], i)
            )
            y.append(1 if it['kind'] == 'F' else 0)
            groups.append(it.get('subject', 'ours'))
            rec.append(r)
    return np.array(X), np.array(y), np.array(groups), np.array(rec)


def end_to_end(items, rec, pred, keep=lambda it: True):
    """Per recording: falls caught / fall recordings, activities with an alarm / activities."""
    alarmed = np.zeros(len(items), bool)
    alarmed[rec[pred == 1]] = True
    falls = [r for r, it in enumerate(items) if it['kind'] == 'F' and keep(it)]
    adls = [r for r, it in enumerate(items) if it['kind'] == 'D' and keep(it)]
    caught = int(alarmed[falls].sum())
    false = int(alarmed[adls].sum())
    return {
        'falls': len(falls),
        'caught': caught,
        'sensitivity': caught / len(falls) if falls else float('nan'),
        'activities': len(adls),
        'false_alarms': false,
        'specificity': 1 - false / len(adls) if adls else float('nan'),
    }


def pct(x):
    return f'{x * 100:5.1f}%'


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--sisfall', type=Path, default=Path('.context/datasets/sisfall'))
    parser.add_argument('--ours', type=Path, default=Path('recordings'))
    parser.add_argument('--since', default='20261214T16')
    parser.add_argument('--out', type=Path, default=Path('recordings/fusion-results.json'))
    args = parser.parse_args()

    sis = fm.load_sisfall(args.sisfall, args.sisfall.parent / 'sisfall_104hz.pkl')
    X, y, groups, rec = events(sis)
    ours = fm.load_ours(args.ours, args.since)
    Xo, yo, _, reco = events(ours)
    faint_rec = np.array([sis[r]['code'] in FAINTING for r in rec])
    print(
        f'SisFall: {len(sis)} recordings, {len(y)} candidates; own: {len(ours)} recordings, {len(yo)} candidates'
    )

    out = {}
    for model_name, make in MODELS.items():
        for set_name, cols in SETS.items():
            idx = [ALL.index(c) for c in cols]
            pred = np.zeros_like(y)
            for train, test in GroupKFold(n_splits=5).split(X, y, groups):
                pred[test] = make().fit(X[train][:, idx], y[train]).predict(X[test][:, idx])
            cand = fm.scores(y, pred)
            faint_cand = fm.scores(y[faint_rec], pred[faint_rec])
            e2e = end_to_end(sis, rec, pred)
            e2e_faint = end_to_end(
                sis, rec, pred, lambda it: it['code'] in FAINTING or it['kind'] == 'D'
            )
            e2e_other = end_to_end(sis, rec, pred, lambda it: it['code'] not in FAINTING)
            own_pred = make().fit(X[:, idx], y).predict(Xo[:, idx]) if len(yo) else np.array([])
            own = fm.scores(yo, own_pred) if len(yo) else None
            key = f'{model_name} | {set_name}'
            out[key] = {
                'features': cols,
                'candidate': cand,
                'fainting_candidate': faint_cand,
                'end_to_end': e2e,
                'end_to_end_fainting': e2e_faint,
                'end_to_end_other_falls': e2e_other,
                'own_candidate': own,
            }
            print(f'\n{key} ({len(cols)} features)')
            print(
                f'  candidates:      sens {pct(cand["sensitivity"])}  spec {pct(cand["specificity"])}'
            )
            print(
                f'  end to end:      sens {pct(e2e["sensitivity"])} ({e2e["caught"]}/{e2e["falls"]})  '
                f'spec {pct(e2e["specificity"])} ({e2e["false_alarms"]} alarms in {e2e["activities"]})'
            )
            print(
                f'  fainting falls:  {pct(e2e_faint["sensitivity"])} ({e2e_faint["caught"]}/{e2e_faint["falls"]})'
                f'  other falls: {pct(e2e_other["sensitivity"])} ({e2e_other["caught"]}/{e2e_other["falls"]})'
            )
            if own:
                print(
                    f'  own recordings:  {own["tp"]}/{own["tp"] + own["fn"]} falls, '
                    f'{own["fp"]} false alarms in {own["tn"] + own["fp"]} normal candidates'
                )

    # Stage A alone: how many fall recordings never produce a candidate, by type.
    no_cand = [
        it['code']
        for it in sis
        if it['kind'] == 'F' and np.linalg.norm(it['acc'], axis=1).max() < fm.CANDIDATE_G
    ]
    out['stage_a_missed_falls'] = {
        'total': len(no_cand),
        'fainting': sum(c in FAINTING for c in no_cand),
    }
    print(
        f'\nStage A (peak >= {fm.CANDIDATE_G} g) missed {len(no_cand)} fall recordings, '
        f'{out["stage_a_missed_falls"]["fainting"]} of them fainting'
    )
    args.out.write_text(json.dumps(out, indent=2, default=float) + '\n')
    print(f'Saved {args.out}')


if __name__ == '__main__':
    sys.exit(main())
