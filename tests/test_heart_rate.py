"""Heart-rate page: beat detection on synthetic pulses and recording files.

.venv/bin/python -m unittest tests.test_heart_rate
"""

import json
import math
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import heart_rate_page as hp  # noqa: E402


def pulse(bpm, seconds, dc=120000, amp=800, noise=60, seed=0):
    """Infrared reading: DC level, breathing drift, a dip per heartbeat, noise."""
    rng = random.Random(seed)
    out = []
    for n in range(int(seconds * hp.FS)):
        t = n / hp.FS
        since = (t * bpm / 60) % 1 * 60 / bpm  # seconds since this beat started
        beat = math.exp(-(((since - 0.15) / 0.12) ** 2))  # systolic dip, about 0.25 s wide
        drift = 1500 * math.sin(2 * math.pi * 0.25 * t)  # breathing, 15 per minute
        out.append(int(dc + drift - amp * beat + rng.gauss(0, noise)))
    return out


class BeatDetection(unittest.TestCase):
    def measure(self, samples):
        hr = hp.HeartRate()
        for ir in samples:
            hr.update(ir)
        return hr

    def test_rates_across_the_range(self):
        for bpm in (50, 72, 100, 140):
            with self.subTest(bpm=bpm):
                self.assertAlmostEqual(self.measure(pulse(bpm, 20, seed=bpm)).bpm, bpm, delta=3)

    def test_no_finger_gives_no_rate(self):
        hr = self.measure([2000] * 500)
        self.assertFalse(hr.finger)
        self.assertIsNone(hr.bpm)

    def test_removing_the_finger_resets(self):
        hr = self.measure(pulse(72, 15) + [2000] * 10)
        self.assertIsNone(hr.bpm)
        self.assertEqual(len(hr.intervals), 0)

    def test_needs_a_few_beats_first(self):
        self.assertIsNone(self.measure(pulse(72, 2)).bpm)


class Recording(unittest.TestCase):
    def test_saves_samples_and_summary(self):
        with tempfile.TemporaryDirectory() as d:
            st = hp.Station('/dev/null', Path(d))
            self.assertIsNotNone(st.start('', ''))  # label required
            self.assertIsNone(st.start('resting seated', 'test'))
            st.handle_line('# Sensor reset itself (1 so far): power dip')
            for n, ir in enumerate(pulse(72, 20)):
                st.handle_line(f'{n * 20},{ir // 2},{ir}')
            self.assertIsNone(st.stop())
            folder = next(Path(d).glob('hr_*'))
            meta = json.loads((folder / 'session.json').read_text())
            self.assertEqual(meta['samples'], 1000)
            self.assertEqual(meta['sensor_resets'], 1)  # the reset message arrived while recording
            rows = (folder / 'samples.csv').read_text().splitlines()
            self.assertEqual(rows[0], 'host_time_utc,t_ms,red,ir,finger,bpm')
            self.assertAlmostEqual(meta['median_bpm'], 72, delta=3)


if __name__ == '__main__':
    unittest.main()
