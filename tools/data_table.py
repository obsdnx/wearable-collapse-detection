#!/usr/bin/env python3
"""Summarise every recording in one table and save it as a PDF (via Chrome)."""

import argparse
import csv
import html
import json
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'


def longest_run_ms(rows, test):
    best = cur = 0
    for r in rows:
        cur = cur + 1 if test(r) else 0
        best = max(best, cur)
    return best * 10  # ~104 Hz samples


def summarise(folder):
    meta = json.loads((folder / 'session.json').read_text())
    with (folder / 'samples.csv').open() as f:
        rows = list(csv.DictReader(f))
    accel = [float(r['accel_g']) for r in rows]
    s = {
        'when': meta.get('started_utc', '')[:19].replace('T', ' '),
        'label': meta.get('label', ''),
        'expected': meta.get('expected_fall') or '-',
        'secs': meta.get('elapsed_s', 0),
        'samples': len(rows),
        'peak': max(accel) if accel else None,
        'lowest': min(accel) if accel else None,
        'low_ms': longest_run_ms(rows, lambda r: float(r['accel_g']) < 0.7),
        'still_s': None,
        'detected': meta.get('fall_events', 0),
        'gaps': meta.get('gaps_over_100ms', 0),
        'reconnects': meta.get('reconnects', '-'),
        'notes': meta.get('notes', ''),
        'usable': 'yes',
    }
    if accel:
        peak_at = accel.index(max(accel))
        s['still_s'] = (
            longest_run_ms(
                rows[peak_at:],
                lambda r: abs(float(r['accel_g']) - 1) <= 0.2 and float(r['gyro_dps']) <= 20,
            )
            / 1000
        )
    if len(rows) < 50:
        s['usable'] = 'no: no data'
    elif s['expected'] == 'yes' and s['peak'] < 1.7 and s['lowest'] > 0.6:
        s['usable'] = 'no: no fall motion'
    elif s['expected'] == '-':
        s['usable'] = 'no: not labelled'
    return s


def fmt(value, spec):
    return '-' if value is None else format(value, spec)


def render(items, since):
    total = len(items)
    usable = [i for i in items if i['usable'] == 'yes']
    falls = sum(i['expected'] == 'yes' for i in usable)
    rows = []
    for i in items:
        cls = '' if i['usable'] == 'yes' else ' class="dim"'
        rows.append(
            f'<tr{cls}><td>{html.escape(i["when"])}</td><td>{html.escape(i["label"])}</td>'
            f'<td>{html.escape(i["expected"])}</td><td class="n">{fmt(i["secs"], ".0f")}</td>'
            f'<td class="n">{i["samples"]:,}</td><td class="n">{fmt(i["peak"], ".2f")}</td>'
            f'<td class="n">{fmt(i["lowest"], ".2f")}</td><td class="n">{i["low_ms"]}</td>'
            f'<td class="n">{fmt(i["still_s"], ".1f")}</td><td class="n">{i["detected"]}</td>'
            f'<td class="n">{i["gaps"]}</td><td class="n">{i["reconnects"]}</td>'
            f'<td>{html.escape(i["usable"])}</td><td>{html.escape(i["notes"])}</td></tr>'
        )
    scope = f' since {since}' if since else ''
    return f"""<!doctype html><html><head><meta charset="utf-8"><title>Collected fall data</title><style>
@page {{ size: A4 landscape; margin: 12mm; }}
body {{ font: 10px/1.35 -apple-system, system-ui, sans-serif; color: #0b0b0b; }}
h1 {{ font-size: 16px; margin: 0 0 2px; }} p {{ margin: 2px 0 8px; color: #52514e; }}
table {{ width: 100%; border-collapse: collapse; }}
th, td {{ padding: 3px 5px; border-bottom: 1px solid #e4e3df; text-align: left; vertical-align: top; }}
th {{ color: #52514e; font-weight: 600; border-bottom: 1.5px solid #52514e; }}
thead {{ display: table-header-group; }} tr {{ break-inside: avoid; }}
.n {{ text-align: right; font-variant-numeric: tabular-nums; }}
.dim td {{ color: #8f8e86; }}
dl {{ display: grid; grid-template-columns: max-content 1fr; gap: 1px 10px; margin-top: 12px; color: #52514e; }}
dt {{ font-weight: 600; color: #0b0b0b; }} dd {{ margin: 0; }}
</style></head><body>
<h1>Collected fall-detection data</h1>
<p>{total} recordings{scope} · {len(usable)} usable ({falls} falls, {len(usable) - falls} normal movements) ·
generated {datetime.now():%d %b %Y %H:%M} · times are UTC · grey rows are not usable for tuning</p>
<table><thead><tr><th>Started (UTC)</th><th>Motion</th><th>Fall?</th><th class="n">Secs</th><th class="n">Samples</th>
<th class="n">Peak g</th><th class="n">Lowest g</th><th class="n">Low-g ms</th><th class="n">Still after peak (s)</th>
<th class="n">Detected</th><th class="n">Gaps</th><th class="n">Recon.</th><th>Usable</th><th>Notes</th></tr></thead>
<tbody>{''.join(rows)}</tbody></table>
<dl>
<dt>Peak g</dt><dd>Strongest jolt (1 g = standing still). The detector needs at least 2.5 g for an impact.</dd>
<dt>Lowest g</dt><dd>Lightest moment. Falling makes the sensor feel lighter than 1 g.</dd>
<dt>Low-g ms</dt><dd>Longest continuous time below 0.7 g. The current detector needs 80 ms below 0.5 g.</dd>
<dt>Still after peak</dt><dd>Longest still period after the biggest jolt. The detector needs 2 s to confirm a fall.</dd>
<dt>Detected</dt><dd>Falls the ESP32 detected during the recording.</dd>
<dt>Gaps / Recon.</dt><dd>Missing-data gaps over 100 ms / times the Wi-Fi connection was re-established.</dd>
</dl></body></html>"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recordings', type=Path, default=ROOT / 'recordings')
    parser.add_argument(
        '--since', default='', help='only folders whose name sorts at/after this, e.g. 20261127'
    )
    parser.add_argument('--output', type=Path, help='default: <recordings>/data-summary.pdf')
    args = parser.parse_args()
    output = (args.output or args.recordings / 'data-summary.pdf').resolve()
    folders = sorted(
        p.parent for p in args.recordings.glob('*/session.json') if p.parent.name >= args.since
    )
    if not folders:
        raise SystemExit('No recordings found.')
    page = render([summarise(f) for f in folders], args.since)
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / 'table.html'
        source.write_text(page)
        subprocess.run(
            [
                CHROME,
                '--headless=new',
                '--disable-gpu',
                '--no-pdf-header-footer',
                f'--print-to-pdf={output}',
                source.as_uri(),
            ],
            check=True,
            capture_output=True,
        )
    print(f'{len(folders)} recordings -> {output}')


if __name__ == '__main__':
    sys.exit(main())
