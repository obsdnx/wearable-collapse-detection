#!/usr/bin/env python3
"""Record the ESP32 CSV stream while its on-device fall detector keeps running."""
import argparse
import csv
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import re
import sys
import time

BASE_FIELDS = 't_ms,ax,ay,az,gx,gy,gz,accel_g,gyro_dps,state,fall'.split(',')
RAW_FIELDS = 'raw_ax,raw_ay,raw_az,raw_gx,raw_gy,raw_gz'.split(',')
FIELDS = BASE_FIELDS + RAW_FIELDS
STATES = {'NORMAL', 'FREEFALL', 'IMPACT_WAIT', 'STILLNESS_WAIT', 'COOLDOWN'}


def parse_sample(line):
    """Accept both the original 11-column sketch and the 17-column raw sketch."""
    fields = line.strip().split(',')
    if len(fields) not in (len(BASE_FIELDS), len(FIELDS)):
        raise ValueError('unexpected column count')
    row = dict(zip(FIELDS, fields))
    timestamp = int(row['t_ms'])
    if not 0 <= timestamp <= 0xFFFFFFFF:
        raise ValueError('invalid device timestamp')
    if row['state'] not in STATES or row['fall'] not in ('0', '1'):
        raise ValueError('invalid state or fall flag')
    for name in BASE_FIELDS[1:9]:
        if not math.isfinite(float(row[name])):
            raise ValueError('non-finite sensor value')
    for name in RAW_FIELDS:
        if name in row and not -32768 <= int(row[name]) <= 32767:
            raise ValueError('raw value outside int16 range')
    return row


class Timeline:
    """Identify timestamp resets, rollover and missing sample intervals."""
    def __init__(self):
        self.previous = None
        self.segment = 0

    def update(self, timestamp):
        gap = ''
        if self.previous is not None:
            delta = (timestamp - self.previous) & 0xFFFFFFFF
            if delta > 0x7FFFFFFF:
                self.segment += 1  # reset, rather than the 49-day millis rollover
            else:
                gap = delta
        self.previous = timestamp
        return self.segment, gap


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec='milliseconds')


def capture(connection, folder, label, duration):
    timeline = Timeline()
    rows = events = rejected = gaps = 0
    buffer = b''
    started = last_report = last_valid = time.monotonic()
    metadata = {
        'started_utc': utc_now(), 'port': connection.port,
        'baud': connection.baudrate, 'label': label,
        'requested_duration_s': duration,
        'raw_counts_received': False,
        'label_meaning': 'User-supplied activity label, not a detector prediction',
    }
    # This is the local configuration, not a claim about what is flashed.
    config = Path(__file__).resolve().parents[1] / 'fall_detection/config.h'
    metadata['local_config_snapshot'] = config.read_text() if config.exists() else None
    reason = 'duration reached'
    failed = False
    print(f'Recording to {folder.resolve()}\nCtrl+C stops and saves. Detection runs on the ESP32.', flush=True)
    with (folder / 'samples.csv').open('x', newline='') as csv_file, \
         (folder / 'serial.log').open('xb') as log_file:
        writer = csv.DictWriter(csv_file, fieldnames=[
            'host_time_utc', 'segment', 'gap_ms', 'activity_label', *FIELDS])
        writer.writeheader()
        csv_file.flush()
        try:
            while not duration or time.monotonic() - started < duration:
                chunk = connection.read(min(connection.in_waiting or 1, 4096))
                if chunk:
                    log_file.write(chunk)  # preserve exact bytes, including errors and boot text
                    buffer += chunk
                while b'\n' in buffer:
                    raw_line, buffer = buffer.split(b'\n', 1)
                    line = raw_line.decode('utf-8', errors='replace').strip()
                    if line.startswith('#'):
                        print(line, flush=True)
                        continue
                    if not line or line.startswith('t_ms,'):
                        continue
                    try:
                        row = parse_sample(line)
                    except ValueError:
                        rejected += 1
                        continue
                    segment, gap = timeline.update(int(row['t_ms']))
                    gaps += int(gap != '' and gap > 100)
                    writer.writerow(dict(host_time_utc=utc_now(), segment=segment,
                                         gap_ms=gap, activity_label=label, **row))
                    rows += 1
                    last_valid = time.monotonic()
                    if rows == 1:
                        mode = 'integer raw counts + scaled readings' if 'raw_ax' in row else 'scaled readings (upload updated sketch for integer raw counts)'
                        print(f'Receiving {mode}.', flush=True)
                    metadata['raw_counts_received'] |= 'raw_ax' in row
                    if row['fall'] == '1':
                        events += 1
                        print(f'*** POSSIBLE FALL at device time {row["t_ms"]} ms ***', flush=True)
                        csv_file.flush()
                if len(buffer) > 65536:
                    buffer = b''
                    rejected += 1
                now = time.monotonic()
                if now - last_report >= 1:
                    csv_file.flush()
                    log_file.flush()
                    print(f'{rows} samples | {events} fall events | {rejected} skipped lines | {gaps} gaps >100 ms', flush=True)
                    last_report = now
                if now - last_valid > 10:
                    raise RuntimeError('No valid samples for 10 seconds. Close Serial Monitor, check 460800 baud, and press EN/RST if needed.')
        except KeyboardInterrupt:
            reason = 'stopped by user'
        except (OSError, RuntimeError) as exc:
            reason = str(exc)
            failed = True
            print(f'Recording stopped: {reason}', file=sys.stderr)
        finally:
            metadata.update(ended_utc=utc_now(), samples=rows, fall_events=events,
                            skipped_lines=rejected, gaps_over_100ms=gaps,
                            elapsed_s=round(time.monotonic() - started, 3),
                            stop_reason=reason)
            (folder / 'session.json').write_text(json.dumps(metadata, indent=2) + '\n')
    print(f'Saved {rows} samples and {events} detected events to {folder / "samples.csv"}', flush=True)
    return 1 if failed or rows == 0 else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', help='e.g. /dev/cu.usbserial-110; auto-selects a sole USB port')
    parser.add_argument('--baud', type=int, default=460800, help='sketch Serial speed, not upload speed')
    parser.add_argument('--label', default='unlabelled', help='activity for this recording, e.g. walking')
    parser.add_argument('--duration', type=float, default=0, help='seconds; default records until Ctrl+C')
    parser.add_argument('--output-dir', type=Path, default=Path('recordings'))
    parser.add_argument('--list-ports', action='store_true')
    args = parser.parse_args()
    if not math.isfinite(args.duration) or args.duration < 0 or args.baud <= 0:
        parser.error('duration must be finite and >= 0, baud must be positive')
    try:
        import serial
        from serial.tools import list_ports
    except ImportError:
        parser.exit(1, 'Install dependencies first: .venv/bin/python -m pip install -r requirements.txt\n')
    ports = list(list_ports.comports())
    if args.list_ports:
        for port in ports:
            print(f'{port.device}: {port.description}')
        return 0
    if not args.port:
        candidates = [p.device for p in ports if p.vid is not None]
        if len(candidates) != 1:
            parser.error('Specify --port; use --list-ports to see connected devices.')
        args.port = candidates[0]
    safe_label = re.sub(r'[^a-zA-Z0-9_-]+', '_', args.label)[:60] or 'unlabelled'
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S_%fZ')
    folder = args.output_dir / f'{stamp}_{safe_label}'
    # Set both lines before opening to avoid deliberately resetting the ESP32.
    # Some USB drivers can still toggle them briefly when opening the port.
    connection = serial.Serial(baudrate=args.baud, timeout=0.2, exclusive=True)
    connection.dtr = False
    connection.rts = False
    connection.port = args.port
    try:
        connection.open()
        folder.mkdir(parents=True, exist_ok=False)
        return capture(connection, folder, args.label, args.duration)
    except (OSError, serial.SerialException) as exc:
        print(f'Cannot record: {exc}\nClose Arduino Serial Monitor/Plotter and check the USB port.', file=sys.stderr)
        return 1
    finally:
        connection.close()


if __name__ == '__main__':
    sys.exit(main())
