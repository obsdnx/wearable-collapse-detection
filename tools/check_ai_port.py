#!/usr/bin/env python3
"""Check the on-device AI (C++) against the Python training code, then report how it
does on our recordings when run exactly as on the ESP32 (online, sample by sample).

  .context/ml-venv/bin/python tools/check_ai_port.py
"""

import pickle
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fall_model as fm  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
TREE = 'Decision tree, depth 4 (ESP32-sized)'


def build(tmp):
    binary = Path(tmp) / 'ai_replay'
    subprocess.run(
        [
            'c++',
            '-std=c++17',
            '-O2',
            '-I',
            str(ROOT / 'fall_detection'),
            str(ROOT / 'tools/ai_replay.cpp'),
            '-o',
            str(binary),
        ],
        check=True,
    )
    return binary


def run(binary, t_ms, acc, gyro):
    feed = ''.join(
        f'{t} {a[0]:.5f} {a[1]:.5f} {a[2]:.5f} {g[0]:.3f} {g[1]:.3f} {g[2]:.3f}\n'
        for t, a, g in zip(t_ms, acc, gyro)
    )
    out = subprocess.run([binary], input=feed, capture_output=True, text=True, check=True).stdout
    return [
        (int(p[0]), int(p[1]), np.array(p[2:], dtype=float))
        for p in map(str.split, out.splitlines())
    ]


def main():
    tree = pickle.loads((ROOT / 'recordings/fall_models.pkl').read_bytes())['models'][TREE]
    ours = fm.load_ours(ROOT / 'recordings', '20261214T16')
    with tempfile.TemporaryDirectory() as tmp:
        binary = build(tmp)
        worst, agree, total = np.zeros(len(fm.FEATURES)), 0, 0
        detected_falls = alarms = n_fall_recs = n_normal_recs = 0
        print(f'{"recording":<38} {"truth":<5} on-device AI verdicts (peak time s: verdict)')
        for it in ours:
            t_ms = [int(r['t_ms']) for r in it['rows']]
            results = run(binary, t_ms, it['acc'], it['gyro'])
            verdicts = []
            for peak_ms, fall, f_cpp in results:
                i = t_ms.index(peak_ms)
                f_py = np.array(fm.features(it['acc'], it['gyro'], i))
                worst = np.maximum(worst, np.abs(f_cpp - f_py) / (np.abs(f_py) + 1e-3))
                agree += int(tree.predict(f_py.reshape(1, -1))[0] == fall)
                total += 1
                verdicts.append(f'{(peak_ms - t_ms[0]) / 1000:.1f}: {"FALL" if fall else "no"}')
            is_fall = it['kind'] == 'F'
            any_fall = any(r[1] for r in results)
            n_fall_recs += is_fall
            n_normal_recs += not is_fall
            detected_falls += is_fall and any_fall
            alarms += (not is_fall) and any_fall
            print(
                f'{it["name"][9:46]:<38} {"yes" if is_fall else "no":<5} {", ".join(verdicts) or "(no candidate)"}'
            )
    print(
        f'\nC++ vs Python: {agree}/{total} verdicts identical; largest relative feature difference '
        f'{worst.max() * 100:.3f}% ({fm.FEATURES[int(worst.argmax())]})'
    )
    print(
        f'Online on-device AI: fall recordings with a detection {detected_falls}/{n_fall_recs}; '
        f'normal recordings with a false alarm {alarms}/{n_normal_recs}'
    )


if __name__ == '__main__':
    main()
