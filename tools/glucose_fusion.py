#!/usr/bin/env python3
"""Glucose + heart rate + movement fusion on the open D1NAMO dataset (type 1 diabetes subset).

D1NAMO (Dubosson et al., Informatics in Medicine Unlocked, 2018; CC BY-SA 4.0): 9 people
with type 1 diabetes wore a Zephyr BioHarness 3 chest strap (1 Hz summary: heart rate,
activity, posture) and a CGM (glucose every 5 min) for about four days in daily life.

For every CGM reading the 5 minutes of wearable data before it are summarised, then:
  1. data volume per person (hours of wearable data, CGM readings, low readings);
  2. heart rate versus glucose, at rest only so that exercise does not explain it;
  3. what the wearer was doing while glucose was low (lying, still, night);
  4. a figure of one person's glucose, heart rate and activity over time.
Low glucose: < 3.9 mmol/L (level 1 hypoglycaemia); < 3.0 mmol/L is level 2.

Download (about 1.3 GB, two files) from https://zenodo.org/records/5651217:
  diabetes_subset_pictures-glucose-food-insulin.zip, diabetes_subset_sensor_data.zip
into .context/datasets/d1namo and unzip glucose.csv and *_Summary.csv only:
  unzip -o diabetes_subset_pictures-glucose-food-insulin.zip '*/glucose.csv'
  unzip -o diabetes_subset_sensor_data.zip '*_Summary.csv'
Run: .context/ml-venv/bin/python tools/glucose_fusion.py
"""

import argparse
import csv
import json
import pickle
import sys
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy import stats

LOW = 3.9  # mmol/L, level 1 hypoglycaemia
WINDOW_S = 300  # wearable data summarised over the 5 min before each CGM reading
MIN_VALID_S = 150  # need at least half the window with a trustworthy heart rate
HR_CONF_MIN = 80  # BioHarness HR confidence (0-100 %)
REST_G = 0.05  # mean activity (vector magnitude, g) below this counts as resting
LYING_DEG = 60  # posture angle from vertical beyond this counts as lying


def epoch(text, fmt):
    return datetime.strptime(text, fmt).timestamp()


def load_patient(root, pid):
    gpath = root / 'diabetes_subset_pictures-glucose-food-insulin' / pid / 'glucose.csv'
    gt, gv = [], []
    with gpath.open() as f:
        for r in csv.DictReader(f):
            if r['type'] == 'cgm' and r['glucose']:
                gt.append(epoch(f'{r["date"]} {r["time"][:8]}', '%Y-%m-%d %H:%M:%S'))
                gv.append(float(r['glucose']))
    cols = {'t': [], 'hr': [], 'conf': [], 'posture': [], 'activity': []}
    for path in sorted(
        (root / 'diabetes_subset_sensor_data' / pid / 'sensor_data').glob('*/*_Summary.csv')
    ):
        with path.open() as f:
            reader = csv.reader(f)
            head = next(reader)
            ix = {k: head.index(k) for k in ('Time', 'HR', 'HRConfidence', 'Posture', 'Activity')}
            for row in reader:
                try:
                    cols['t'].append(epoch(row[ix['Time']][:19], '%d/%m/%Y %H:%M:%S'))
                    cols['hr'].append(float(row[ix['HR']]))
                    cols['conf'].append(float(row[ix['HRConfidence']]))
                    cols['posture'].append(float(row[ix['Posture']]))
                    cols['activity'].append(float(row[ix['Activity']]))
                except (ValueError, IndexError):
                    continue
    s = {k: np.array(v) for k, v in cols.items()}
    order = np.argsort(s['t'])
    s = {k: v[order] for k, v in s.items()}
    return {'id': pid, 'gt': np.array(gt), 'gv': np.array(gv), **s}


def load_all(root, cache):
    if cache.exists():
        with cache.open('rb') as f:
            return pickle.load(f)
    pids = sorted(p.name for p in (root / 'diabetes_subset_sensor_data').iterdir() if p.is_dir())
    data = [load_patient(root, pid) for pid in pids]
    with cache.open('wb') as f:
        pickle.dump(data, f)
    return data


def windows(p):
    """One row per CGM reading taken while the strap was worn; hr is NaN unless trustworthy."""
    rows = []
    valid = (p['conf'] >= HR_CONF_MIN) & (p['hr'] >= 30) & (p['hr'] <= 220)
    for t, g in zip(p['gt'], p['gv']):
        a, b = np.searchsorted(p['t'], [t - WINDOW_S, t])
        if b - a < MIN_VALID_S:  # strap not worn
            continue
        ok = valid[a:b]
        hour = datetime.fromtimestamp(t).hour
        rows.append(
            {
                't': t,
                'glucose': g,
                'hr': p['hr'][a:b][ok].mean() if ok.sum() >= MIN_VALID_S else np.nan,
                'activity': p['activity'][a:b].mean(),
                'lying': (np.abs(p['posture'][a:b]) > LYING_DEG).mean(),
                'night': hour < 6,
            }
        )
    return rows


def figure(p, rows, path):
    import matplotlib

    matplotlib.use('Agg')
    import matplotlib.pyplot as plt

    t0 = p['gt'][0]

    def hours(t):
        return (np.asarray(t) - t0) / 3600

    fig, ax = plt.subplots(3, 1, figsize=(7, 4.6), sharex=True)
    ax[0].plot(hours(p['gt']), p['gv'], color='#1f4e79', lw=1)
    ax[0].axhline(LOW, color='#c00000', ls='--', lw=0.8)
    ax[0].fill_between(
        hours(p['gt']),
        0,
        1,
        where=p['gv'] < LOW,
        color='#c00000',
        alpha=0.15,
        transform=ax[0].get_xaxis_transform(),
    )
    ax[0].set_ylabel('Glucose\n(mmol/L)')
    r = np.array([[x['t'], x['hr'], x['activity']] for x in rows])
    ok = ~np.isnan(r[:, 1])
    ax[1].plot(hours(r[ok, 0]), r[ok, 1], '.', ms=2, color='#7f6000')
    ax[1].set_ylabel('Heart rate\n(bpm)')
    ax[2].plot(hours(r[:, 0]), r[:, 2], '.', ms=2, color='#375623')
    ax[2].set_ylabel('Activity\n(g)')
    ax[2].set_xlabel(f'Hours since first CGM reading (participant {p["id"]})')
    for a in ax:
        a.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(path, dpi=200)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument('--d1namo', type=Path, default=Path('.context/datasets/d1namo'))
    parser.add_argument('--out', type=Path, default=Path('recordings/glucose-fusion-results.json'))
    parser.add_argument('--figure', type=Path, default=Path('docs/figures/5_d1namo_glucose_hr.png'))
    parser.add_argument(
        '--figure-id', default='008', help='most trustworthy heart rate and most low readings'
    )
    args = parser.parse_args()

    data = load_all(args.d1namo, args.d1namo / 'd1namo_summary.pkl')
    per, pooled = [], []
    print(
        f'{"id":>4} {"wear h":>7} {"CGM":>5} {"low":>4} {"worn":>5} {"HR ok":>5} {"rest rho":>9} {"HR low/normal at rest":>22}'
    )
    for p in data:
        rows = windows(p)
        pooled += [{**r, 'id': p['id']} for r in rows]
        g = np.array([r['glucose'] for r in rows])
        hr = np.array([r['hr'] for r in rows])
        rest = np.array([r['activity'] < REST_G for r in rows], bool) & ~np.isnan(hr)
        rho = stats.spearmanr(g[rest], hr[rest])[0] if rest.sum() > 10 else float('nan')
        lo = hr[rest & (g < LOW)]
        no = hr[rest & (g >= LOW) & (g <= 10)]
        item = {
            'id': p['id'],
            'wear_hours': round(len(p['t']) / 3600, 1),
            'cgm': len(p['gv']),
            'cgm_low': int((p['gv'] < LOW).sum()),
            'worn': len(rows),
            'hr_ok': int((~np.isnan(hr)).sum()),
            'rest_spearman_glucose_hr': rho,
            'rest_hr_low': float(np.median(lo)) if len(lo) else None,
            'rest_hr_normal': float(np.median(no)) if len(no) else None,
            'rest_low_n': len(lo),
        }
        per.append(item)
        pair = (
            f'{item["rest_hr_low"]:.0f} / {item["rest_hr_normal"]:.0f} (n={len(lo)})'
            if len(lo) and len(no)
            else '-'
        )
        print(
            f'{p["id"]:>4} {item["wear_hours"]:7.1f} {item["cgm"]:5d} {item["cgm_low"]:4d} {len(rows):5d} {item["hr_ok"]:5d} '
            f'{rho:9.2f} {pair:>22}'
        )
        if p['id'] == args.figure_id:
            figure(p, rows, args.figure)

    g = np.array([r['glucose'] for r in pooled])
    act = np.array([r['activity'] for r in pooled])
    lying = np.array([r['lying'] for r in pooled])
    night = np.array([r['night'] for r in pooled])
    low = g < LOW
    rest = act < REST_G
    # Within-person HR difference at rest, low vs normal, for people with >= 5 low readings.
    diffs = [
        it['rest_hr_low'] - it['rest_hr_normal']
        for it in per
        if it['rest_hr_low'] is not None
        and it['rest_hr_normal'] is not None
        and it['rest_low_n'] >= 5
    ]
    summary = {
        'people': len(data),
        'wear_hours': round(sum(it['wear_hours'] for it in per), 1),
        'cgm_readings': int(sum(it['cgm'] for it in per)),
        'matched_readings': len(pooled),
        'hr_ok_readings': int(sum(it['hr_ok'] for it in per)),
        'low_matched': int(low.sum()),
        'low_lying_and_still_frac': float(((lying > 0.8) & rest)[low].mean())
        if low.any()
        else None,
        'normal_lying_and_still_frac': float(((lying > 0.8) & rest)[~low].mean()),
        'low_at_night_frac': float(night[low].mean()) if low.any() else None,
        'rest_hr_low_minus_normal_bpm_per_person': diffs,
        'rest_hr_low_minus_normal_median': float(np.median(diffs)) if diffs else None,
    }
    print(
        f'\n{summary["people"]} people, {summary["wear_hours"]} h of wearable data '
        f'({summary["wear_hours"] / 24:.1f} days), {summary["cgm_readings"]} CGM readings, '
        f'{summary["matched_readings"]} taken while the strap was worn ({summary["low_matched"]} low), '
        f'{summary["hr_ok_readings"]} of them with a trustworthy heart rate'
    )
    print(
        f'Lying and still during low glucose: {summary["low_lying_and_still_frac"] * 100:.0f}% '
        f'(normal glucose: {summary["normal_lying_and_still_frac"] * 100:.0f}%); '
        f'low readings at night (00-06): {summary["low_at_night_frac"] * 100:.0f}%'
    )
    print(
        f'Resting HR, low minus normal glucose, per person with >= 5 low readings: '
        f'{[round(d) for d in diffs]} bpm (median {summary["rest_hr_low_minus_normal_median"]:+.0f})'
    )
    args.out.write_text(
        json.dumps({'per_person': per, 'summary': summary}, indent=2, default=float) + '\n'
    )
    print(f'Saved {args.out} and {args.figure}')


if __name__ == '__main__':
    sys.exit(main())
