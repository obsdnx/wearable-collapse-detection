#!/usr/bin/env python3
"""Replay labelled recordings through the firmware detector and build an HTML report.

The detector is compiled from fall_detection/fall_detector.h, so results match
the ESP32 logic exactly. Each settings set below is a copy of config.h with a
few values replaced; nothing in the firmware folder is modified.
"""

import argparse
import csv
import html
import json
import re
import shutil
import subprocess
import sys
import tempfile
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / 'fall_detection'

SETTINGS = [
    ('current', 'Firmware: below 0.9 g for 20 ms', {}),
    ('mid', 'Below 0.7 g for 100 ms', {'FREEFALL_THRESHOLD_G': '0.7f', 'FREEFALL_MIN_MS': '100U'}),
    (
        'original',
        'Original: below 0.5 g for 80 ms',
        {'FREEFALL_THRESHOLD_G': '0.5f', 'FREEFALL_MIN_MS': '80U'},
    ),
]
STAGES = [
    'No low-g',
    'Low-g too short',
    'No impact after low-g',
    'Impact, but not still long enough',
    'Fall detected',
]


def build(overrides, workdir):
    config = (FIRMWARE / 'config.h').read_text()
    for name, value in overrides.items():
        config, count = re.subn(rf'(#define\s+{name}\s+)\S+', rf'\g<1>{value}', config)
        if count != 1:
            raise SystemExit(f'{name} not found in config.h')
    workdir.mkdir()
    (workdir / 'config.h').write_text(config)
    shutil.copy(FIRMWARE / 'fall_detector.h', workdir)
    binary = workdir / 'replay'
    subprocess.run(
        [
            'c++',
            '-std=c++17',
            '-O2',
            '-I',
            str(workdir),
            str(ROOT / 'tools/replay_detector.cpp'),
            '-o',
            str(binary),
        ],
        check=True,
    )
    return binary


def problem(meta, rows):
    """Reason a recording can't be used to judge the detector, or None."""
    if len(rows) < 50:
        return 'too short / no data received'
    accel = [float(r['accel_g']) for r in rows]
    if meta.get('expected_fall') == 'yes' and max(accel) < 1.7 and min(accel) > 0.6:
        return 'labelled as a fall, but no fall-like motion was recorded'
    return None


def load(folder):
    meta = json.loads((folder / 'session.json').read_text())
    with (folder / 'samples.csv').open() as f:
        rows = list(csv.DictReader(f))
    return meta, rows


def verdict(expected, falls):
    if expected == 'yes':
        return ('good', '✓ detected') if falls else ('critical', '✗ missed')
    if expected == 'no':
        return ('critical', '✗ false alarm') if falls else ('good', '✓ correctly ignored')
    return ('neutral', f'{falls} detected')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--recordings', type=Path, default=ROOT / 'recordings')
    parser.add_argument(
        '--since', default='', help='only folders whose name sorts at/after this, e.g. 20261127'
    )
    parser.add_argument('--output', type=Path, help='default: <recordings>/report.html')
    parser.add_argument('--no-browser', action='store_true')
    args = parser.parse_args()
    output = args.output or args.recordings / 'report.html'

    folders = sorted(
        p.parent for p in args.recordings.glob('*/session.json') if p.parent.name >= args.since
    )
    if not folders:
        raise SystemExit('No recordings found.')
    with tempfile.TemporaryDirectory() as tmp:
        binaries = {key: build(over, Path(tmp) / key) for key, _, over in SETTINGS}
        records = []
        for folder in folders:
            meta, rows = load(folder)
            bad = problem(meta, rows)
            feed = ''.join(
                f'{r["t_ms"]} {r["ax"]} {r["ay"]} {r["az"]} {r["gx"]} {r["gy"]} {r["gz"]}\n'
                for r in rows
            )
            results = {}
            for key, binary in binaries.items():
                out = subprocess.run(
                    [binary], input=feed, capture_output=True, text=True, check=True
                )
                stage, falls = map(int, out.stdout.split())
                results[key] = {'stage': stage, 'falls': falls}
            t0 = int(rows[0]['t_ms']) if rows else 0
            records.append(
                {
                    'name': folder.name,
                    'label': meta.get('label', ''),
                    'time': meta.get('started_utc', '')[11:19],
                    'expected': meta.get('expected_fall') or 'unknown',
                    'notes': meta.get('notes', ''),
                    'problem': bad,
                    'markers': [
                        m['device_t_ms']
                        for m in meta.get('markers', [])
                        if m.get('device_t_ms') is not None
                    ],
                    'results': results,
                    't': [round((int(r['t_ms']) - t0) / 1000, 3) for r in rows],
                    'a': [round(float(r['accel_g']), 3) for r in rows],
                    'g': [round(float(r['gyro_dps'])) for r in rows],
                    's': [r['state'] for r in rows],
                    't0': t0,
                }
            )

    print_summary(records)
    output.write_text(render(records))
    print(f'\nReport: {output}')
    if not args.no_browser:
        webbrowser.open(output.resolve().as_uri())


def print_summary(records):
    usable = [r for r in records if not r['problem'] and r['expected'] in ('yes', 'no')]
    print(f'{len(records)} recordings, {len(usable)} usable for scoring')
    for key, title, _ in SETTINGS:
        falls = [r for r in usable if r['expected'] == 'yes']
        normal = [r for r in usable if r['expected'] == 'no']
        caught = sum(r['results'][key]['falls'] > 0 for r in falls)
        false_alarms = sum(r['results'][key]['falls'] > 0 for r in normal)
        print(
            f'  {title}: caught {caught}/{len(falls)} falls, {false_alarms}/{len(normal)} false alarms'
        )


def render(records):
    usable = [r for r in records if not r['problem'] and r['expected'] in ('yes', 'no')]
    score_rows = []
    for key, title, _ in SETTINGS:
        falls = [r for r in usable if r['expected'] == 'yes']
        normal = [r for r in usable if r['expected'] == 'no']
        caught = sum(r['results'][key]['falls'] > 0 for r in falls)
        alarms = sum(r['results'][key]['falls'] > 0 for r in normal)
        score_rows.append(
            f'<tr><td>{html.escape(title)}</td><td class="num">{caught} of {len(falls)}</td>'
            f'<td class="num">{alarms} of {len(normal)}</td></tr>'
        )
    table_rows = []
    for r in records:
        cells = []
        for key, _, _ in SETTINGS:
            res = r['results'][key]
            kind, text = (
                ('neutral', 'not scored') if r['problem'] else verdict(r['expected'], res['falls'])
            )
            cells.append(
                f'<td><span class="badge {kind}">{text}</span>'
                f'<div class="muted">{STAGES[res["stage"]]}</div></td>'
            )
        note = (
            f'<div class="warn">⚠ Not scored: {html.escape(r["problem"])}</div>'
            if r['problem']
            else ''
        )
        table_rows.append(
            f'<tr><td><a href="#{r["name"]}">{html.escape(r["label"])}</a>'
            f'<div class="muted">{r["time"]} UTC</div>{note}</td>'
            f'<td>{html.escape(r["expected"])}</td>{"".join(cells)}</tr>'
        )
    headers = ''.join(f'<th>{html.escape(title)}</th>' for _, title, _ in SETTINGS)
    data = json.dumps(records, separators=(',', ':'))
    stages = json.dumps(STAGES)
    settings = json.dumps([[k, t] for k, t, _ in SETTINGS])
    return (
        TEMPLATE.replace('%SCORES%', ''.join(score_rows))
        .replace('%HEADERS%', headers)
        .replace('%ROWS%', ''.join(table_rows))
        .replace('%DATA%', data.replace('</', '<\\/'))
        .replace('%STAGES%', stages)
        .replace('%SETTINGS%', settings)
    )


TEMPLATE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Fall detection replay report</title>
<style>
.viz-root{color-scheme:light;--surface-0:#f4f3f0;--surface-1:#fcfcfb;--text-primary:#0b0b0b;--text-secondary:#52514e;
 --text-muted:#7a7974;--grid:#e4e3df;--series-1:#2a78d6;--good:#0ca30c;--critical:#d03b3b;--warning:#fab219;--band:#2a78d61a}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;--surface-0:#111110;
 --surface-1:#1a1a19;--text-primary:#f0efec;--text-secondary:#c3c2b7;--text-muted:#8f8e86;--grid:#2e2e2b;--series-1:#3987e5;--band:#3987e526}}
body{margin:0}
.viz-root{font:15px/1.45 -apple-system,system-ui,sans-serif;background:var(--surface-0);color:var(--text-primary);padding:20px;min-height:100vh}
main{max-width:1000px;margin:0 auto}
h1{font-size:22px;margin:0 0 4px} h2{font-size:17px;margin:28px 0 8px}
.card{background:var(--surface-1);border-radius:10px;padding:14px 16px;margin:12px 0}
table{width:100%;border-collapse:collapse} th,td{text-align:left;padding:6px 8px;border-bottom:1px solid var(--grid);vertical-align:top}
th{color:var(--text-secondary);font-weight:600;font-size:13px} .num{font-variant-numeric:tabular-nums}
.muted{color:var(--text-muted);font-size:12px} .warn{color:var(--text-secondary);font-size:12px}
.badge{font-weight:600;font-size:13px} .badge.good{color:var(--good)} .badge.critical{color:var(--critical)}
a{color:var(--series-1)} p{color:var(--text-secondary);margin:4px 0}
.chart{position:relative} svg{display:block;width:100%;overflow:visible}
svg text{fill:var(--text-muted);font-size:11px} .tick{stroke:var(--grid)} .ref{stroke:var(--text-muted);stroke-dasharray:4 4}
.line{fill:none;stroke:var(--series-1);stroke-width:2;stroke-linejoin:round} .band{fill:var(--band)}
.mark{stroke:var(--text-secondary);stroke-width:1.5} .cross{stroke:var(--text-secondary);stroke-width:1}
.dot{fill:var(--series-1);stroke:var(--surface-1);stroke-width:2}
.tip{position:absolute;pointer-events:none;background:var(--surface-1);color:var(--text-primary);border:1px solid var(--grid);
 border-radius:6px;padding:6px 8px;font-size:12px;box-shadow:0 2px 8px #0003;white-space:nowrap;display:none}
</style></head>
<body><div class="viz-root"><main>
<h1>Fall detection replay report</h1>
<p>Each recording was replayed through the same detector code that runs on the ESP32, with different settings.
Nothing on the ESP32 was changed.</p>

<h2>Score</h2>
<div class="card"><table><tr><th>Settings</th><th>Falls caught</th><th>False alarms</th></tr>%SCORES%</table>
<p class="muted">Only recordings labelled "yes" or "no" and containing real motion are scored.</p></div>

<h2>Every recording</h2>
<div class="card"><table><tr><th>Recording</th><th>Fall?</th>%HEADERS%</tr>%ROWS%</table></div>

<h2>What the sensor saw</h2>
<p>Blue line: total acceleration. Dashed lines: detector limits. Shaded: the ESP32 detector was checking a possible fall.
Scale is fixed at 0–5 g so recordings can be compared; taller peaks are labelled.</p>
<div id="charts"></div>
</main></div>
<script>
const DATA = %DATA%, STAGES = %STAGES%, SETTINGS = %SETTINGS%;
const YMAX = 5, H = 200, M = {l: 34, r: 120, t: 12, b: 26};
const REFS = [[0.5, 'free-fall limit 0.5 g', 11], [0.7, 'looser limit 0.7 g', -3], [2.5, 'impact limit 2.5 g', 4]];
const NS = 'http://www.w3.org/2000/svg';
const el = (tag, attrs, parent) => { const e = document.createElementNS(NS, tag);
  for (const k in attrs) e.setAttribute(k, attrs[k]); if (parent) parent.appendChild(e); return e; };
const esc = s => String(s).replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

function draw(rec, box) {
  box.innerHTML = '';
  if (!rec.t.length) { box.innerHTML = '<p class="muted">No samples.</p>'; return; }
  const W = Math.max(box.clientWidth, 320), iw = W - M.l - M.r, ih = H - M.t - M.b;
  const tmax = Math.max(rec.t[rec.t.length - 1], 1);
  const x = t => M.l + t / tmax * iw, y = v => M.t + (1 - Math.min(v, YMAX) / YMAX) * ih;
  const svg = el('svg', {viewBox: `0 0 ${W} ${H}`, height: H, role: 'img',
    'aria-label': `${rec.label}: acceleration over ${tmax.toFixed(1)} seconds`}, box);
  for (let v = 0; v <= YMAX; v++) { el('line', {class: 'tick', x1: M.l, x2: M.l + iw, y1: y(v), y2: y(v)}, svg);
    el('text', {x: M.l - 6, y: y(v) + 4, 'text-anchor': 'end'}, svg).textContent = v + ' g'; }
  const step = tmax > 30 ? 10 : tmax > 10 ? 5 : 1;
  for (let t = 0; t <= tmax; t += step) el('text', {x: x(t), y: H - 6, 'text-anchor': 'middle'}, svg).textContent = t + ' s';
  // Shade spans where the on-device detector was past NORMAL.
  let start = null;
  rec.s.forEach((s, i) => { const busy = s !== 'NORMAL' && s !== 'COOLDOWN';
    if (busy && start === null) start = rec.t[i];
    if ((!busy || i === rec.s.length - 1) && start !== null) {
      el('rect', {class: 'band', x: x(start), y: M.t, width: Math.max(x(rec.t[i]) - x(start), 2), height: ih}, svg); start = null; } });
  for (const [v, name, dy] of REFS) { el('line', {class: 'ref', x1: M.l, x2: M.l + iw, y1: y(v), y2: y(v)}, svg);
    el('text', {x: M.l + iw + 6, y: y(v) + dy}, svg).textContent = name; }
  for (const mt of rec.markers) { const t = (mt - rec.t0) / 1000;
    el('line', {class: 'mark', x1: x(t), x2: x(t), y1: M.t, y2: M.t + ih}, svg);
    el('text', {x: x(t) + 3, y: M.t + 10}, svg).textContent = '⚑ mark'; }
  el('path', {class: 'line', d: rec.t.map((t, i) => (i ? 'L' : 'M') + x(t).toFixed(1) + ' ' + y(rec.a[i]).toFixed(1)).join('')}, svg);
  const pk = rec.a.reduce((b, v, i) => v > rec.a[b] ? i : b, 0);
  if (rec.a[pk] > YMAX) el('text', {x: x(rec.t[pk]) + 4, y: M.t + 10}, svg).textContent = `↑ peak ${rec.a[pk].toFixed(1)} g`;
  // Hover: crosshair + tooltip.
  const cross = el('line', {class: 'cross', y1: M.t, y2: M.t + ih, visibility: 'hidden'}, svg);
  const dot = el('circle', {class: 'dot', r: 4, visibility: 'hidden'}, svg);
  const tip = document.createElement('div'); tip.className = 'tip'; box.appendChild(tip);
  const hit = el('rect', {x: M.l, y: M.t, width: iw, height: ih, fill: 'transparent'}, svg);
  hit.addEventListener('pointermove', ev => {
    const r = svg.getBoundingClientRect(), t = (ev.clientX - r.left - M.l) / iw * tmax;
    let lo = 0, hi = rec.t.length - 1; while (lo < hi) { const mid = (lo + hi) >> 1; rec.t[mid] < t ? lo = mid + 1 : hi = mid; }
    const px = x(rec.t[lo]);
    cross.setAttribute('x1', px); cross.setAttribute('x2', px); cross.setAttribute('visibility', 'visible');
    dot.setAttribute('cx', px); dot.setAttribute('cy', y(rec.a[lo])); dot.setAttribute('visibility', 'visible');
    tip.innerHTML = `<b>${rec.t[lo].toFixed(2)} s</b><br>${rec.a[lo].toFixed(2)} g · ${rec.g[lo]} °/s<br>ESP32: ${esc(rec.s[lo])}`;
    tip.style.display = 'block';
    tip.style.left = Math.min(px + 12, W - 150) + 'px'; tip.style.top = '8px'; });
  hit.addEventListener('pointerleave', () => { tip.style.display = 'none';
    cross.setAttribute('visibility', 'hidden'); dot.setAttribute('visibility', 'hidden'); });
}

const charts = document.getElementById('charts'), boxes = [];
for (const rec of DATA) {
  const card = document.createElement('div'); card.className = 'card'; card.id = rec.name;
  const res = SETTINGS.map(([k, title]) => `${esc(title)}: <b>${esc(STAGES[rec.results[k].stage])}</b>`).join(' · ');
  card.innerHTML = `<b>${esc(rec.label)}</b> <span class="muted">${rec.time} UTC · fall? ${esc(rec.expected)}` +
    `${rec.notes ? ' · ' + esc(rec.notes) : ''}</span>` +
    (rec.problem ? `<div class="warn">⚠ Not scored: ${esc(rec.problem)}</div>` : '') +
    `<div class="muted">${res}</div><div class="chart"></div>`;
  charts.appendChild(card); boxes.push([rec, card.querySelector('.chart')]);
}
const drawAll = () => boxes.forEach(([r, b]) => draw(r, b));
drawAll(); let timer; addEventListener('resize', () => { clearTimeout(timer); timer = setTimeout(drawAll, 150); });
</script></body></html>"""


if __name__ == '__main__':
    sys.exit(main())
