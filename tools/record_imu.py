#!/usr/bin/env python3
"""Record the ESP32 CSV stream while its on-device fall detector keeps running."""

import argparse
import csv
import json
import math
import re
import socket
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

BASE_FIELDS = 't_ms,ax,ay,az,gx,gy,gz,accel_g,gyro_dps,state,fall'.split(',')
RAW_FIELDS = 'raw_ax,raw_ay,raw_az,raw_gx,raw_gy,raw_gz'.split(',')
EVENT_FIELDS = 'event_id,last_fall_ms,still_ms,cooldown_ms'.split(',')
FIELDS = BASE_FIELDS + RAW_FIELDS + EVENT_FIELDS
STATES = {'NORMAL', 'FREEFALL', 'IMPACT_WAIT', 'STILLNESS_WAIT', 'COOLDOWN'}


SECRETS_H = Path(__file__).resolve().parents[1] / 'fall_detection/secrets.h'


def stream_token(path=SECRETS_H):
    """STREAM_TOKEN from the local (gitignored) secrets.h, or '' if not set."""
    try:
        match = re.search(r'#define\s+STREAM_TOKEN\s+"([^"]*)"', path.read_text())
    except OSError:
        return ''
    return match[1] if match else ''


class TcpConnection:
    """Match the serial reader interface without requiring pySerial for Wi-Fi."""

    in_waiting = 4096
    baudrate = None
    transport = 'tcp'

    def __init__(self, host, port, token=''):
        self.address = (host, port)
        self.port = f'tcp://{host}:{port}'
        self.token = token
        self.socket = None

    def open(self):
        self.socket = socket.create_connection(self.address, timeout=5)
        if self.token:
            self.socket.sendall(self.token.encode() + b'\n')  # firmware drops clients without it
        self.socket.settimeout(0.2)

    def read(self, size):
        try:
            data = self.socket.recv(size)
        except TimeoutError:
            return b''
        if not data:
            raise OSError('ESP32 closed the stream. Check Wi-Fi and restart the recorder.')
        return data

    def close(self):
        if self.socket is not None:
            self.socket.close()


def parse_sample(line):
    """Accept the original 11-column, raw 17-column and event-aware 21-column sketches."""
    fields = line.strip().split(',')
    if len(fields) not in (len(BASE_FIELDS), len(BASE_FIELDS + RAW_FIELDS), len(FIELDS)):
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
    for name in EVENT_FIELDS:
        if name in row and not 0 <= int(row[name]) <= 0xFFFFFFFF:
            raise ValueError('invalid event telemetry')
    return row


class EventTracker:
    """Separate new events from history on connection, and deduplicate repeated IDs."""

    def __init__(self):
        self.event_id = None
        self.segment = None

    def observe(self, row, segment):
        if 'event_id' not in row:
            return int(row['fall']), 0
        event_id = int(row['event_id'])
        fresh = self.segment != segment or self.event_id is None or event_id < self.event_id
        if fresh:
            # A currently asserted flag belongs to this recording. Other events
            # already happened; only the latest event timestamp is available.
            new = int(row['fall']) if event_id else 0
            prior = event_id - new
        else:
            new = event_id - self.event_id
            prior = 0
        self.event_id = event_id
        self.segment = segment
        return new, prior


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
    return datetime.now(UTC).isoformat(timespec='milliseconds')


def capture(connection, folder, label, duration, show_states=False):
    timeline = Timeline()
    event_tracker = EventTracker()
    rows = events = prior_events = rejected = gaps = 0
    previous_state = None
    latest_row = None
    buffer = b''
    started = last_report = last_valid = time.monotonic()
    metadata = {
        'started_utc': utc_now(),
        'port': connection.port,
        'transport': getattr(connection, 'transport', 'serial'),
        'baud': connection.baudrate,
        'label': label,
        'requested_duration_s': duration,
        'raw_counts_received': False,
        'label_meaning': 'User-supplied activity label, not a detector prediction',
    }
    # This is the local configuration, not a claim about what is flashed.
    config = Path(__file__).resolve().parents[1] / 'fall_detection/config.h'
    metadata['local_config_snapshot'] = config.read_text() if config.exists() else None
    reason = 'duration reached'
    failed = False
    print(
        f'Recording to {folder.resolve()}\nCtrl+C stops and saves. Detection runs on the ESP32.',
        flush=True,
    )
    with (
        (folder / 'samples.csv').open('x', newline='') as csv_file,
        (folder / 'serial.log').open('xb') as log_file,
    ):
        writer = csv.DictWriter(
            csv_file, fieldnames=['host_time_utc', 'segment', 'gap_ms', 'activity_label', *FIELDS]
        )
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
                    writer.writerow(
                        dict(
                            host_time_utc=utc_now(),
                            segment=segment,
                            gap_ms=gap,
                            activity_label=label,
                            **row,
                        )
                    )
                    rows += 1
                    latest_row = row
                    last_valid = time.monotonic()
                    if rows == 1:
                        mode = (
                            'integer raw counts + scaled readings'
                            if 'raw_ax' in row
                            else 'scaled readings (upload updated sketch for integer raw counts)'
                        )
                        print(f'Receiving {mode}.', flush=True)
                    metadata['raw_counts_received'] |= 'raw_ax' in row
                    new_events, prior = event_tracker.observe(row, segment)
                    prior_events += prior
                    events += new_events
                    if prior:
                        prior_time = (
                            '; earlier timestamps unavailable'
                            if new_events
                            else f'; latest at device time {row["last_fall_ms"]} ms'
                        )
                        print(
                            f'*** ESP32 reports {prior} earlier fall event(s){prior_time} '
                            '(before this recording; not a new fall) ***',
                            flush=True,
                        )
                    if new_events:
                        timestamp = row.get('last_fall_ms', row['t_ms'])
                        suffix = (
                            ' (recovered from persistent event counter)'
                            if row['fall'] == '0'
                            else ''
                        )
                        print(
                            f'*** {new_events} POSSIBLE FALL event(s); latest at device time {timestamp} ms{suffix} ***',
                            flush=True,
                        )
                        csv_file.flush()
                    state = row['state']
                    if state != previous_state:
                        if show_states or (previous_state is None and state == 'COOLDOWN'):
                            descriptions = {
                                'NORMAL': 'ready for a new sequence',
                                'FREEFALL': 'checking low-g duration',
                                'IMPACT_WAIT': 'low-g qualified; waiting for impact',
                                'STILLNESS_WAIT': 'impact detected; waiting for continuous stillness',
                                'COOLDOWN': 'a fall was confirmed; additional events temporarily ignored',
                            }
                            print(f'[{row["t_ms"]} ms] {state}: {descriptions[state]}', flush=True)
                            if state == 'COOLDOWN' and 'event_id' not in row:
                                print(
                                    'Old firmware: the alert may have occurred before this connection. Upload event-aware firmware to retain it.',
                                    flush=True,
                                )
                        previous_state = state
                if len(buffer) > 65536:
                    buffer = b''
                    rejected += 1
                now = time.monotonic()
                if now - last_report >= 1:
                    csv_file.flush()
                    log_file.flush()
                    detail = ''
                    if show_states and latest_row:
                        detail = f' | {latest_row["state"]} | {latest_row["accel_g"]} g | {latest_row["gyro_dps"]} deg/s'
                        if 'cooldown_ms' in latest_row:
                            if latest_row['state'] == 'COOLDOWN':
                                detail += (
                                    f' | cooldown {int(latest_row["cooldown_ms"]) / 1000:.1f}s'
                                )
                            elif latest_row['state'] == 'STILLNESS_WAIT':
                                detail += f' | still {int(latest_row["still_ms"]) / 1000:.2f}s'
                    print(
                        f'{rows} samples | {events} new fall events | {prior_events} earlier events | '
                        f'{rejected} skipped lines | {gaps} gaps >100 ms{detail}',
                        flush=True,
                    )
                    last_report = now
                if now - last_valid > 10:
                    if metadata['transport'] == 'tcp':
                        raise RuntimeError(
                            'No valid samples for 10 seconds. Check hotspot, ESP32 power and sensor wiring; then restart the recorder.'
                        )
                    raise RuntimeError(
                        'No valid samples for 10 seconds. Close Serial Monitor, check 460800 baud, and press EN/RST if needed.'
                    )
        except KeyboardInterrupt:
            reason = 'stopped by user'
        except (OSError, RuntimeError) as exc:
            reason = str(exc)
            failed = True
            print(f'Recording stopped: {reason}', file=sys.stderr)
        finally:
            metadata.update(
                ended_utc=utc_now(),
                samples=rows,
                fall_events=events,
                prior_fall_events=prior_events,
                skipped_lines=rejected,
                gaps_over_100ms=gaps,
                elapsed_s=round(time.monotonic() - started, 3),
                stop_reason=reason,
            )
            (folder / 'session.json').write_text(json.dumps(metadata, indent=2) + '\n')
    print(
        f'Saved {rows} samples and {events} detected events to {folder / "samples.csv"}', flush=True
    )
    return 1 if failed or rows == 0 else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--port', help='e.g. /dev/cu.usbserial-110; auto-selects a sole USB port')
    source.add_argument(
        '--host', help='ESP32 IP address shown in Serial Monitor after Wi-Fi connects'
    )
    parser.add_argument('--tcp-port', type=int, default=8765)
    parser.add_argument(
        '--token',
        default=None,
        help='stream token; default: STREAM_TOKEN in fall_detection/secrets.h',
    )
    parser.add_argument(
        '--baud', type=int, default=460800, help='sketch Serial speed, not upload speed'
    )
    parser.add_argument(
        '--label', default='unlabelled', help='activity for this recording, e.g. walking'
    )
    parser.add_argument(
        '--duration', type=float, default=0, help='seconds; default records until Ctrl+C'
    )
    parser.add_argument('--output-dir', type=Path, default=Path('recordings'))
    parser.add_argument('--list-ports', action='store_true')
    parser.add_argument(
        '--show-states', action='store_true', help='show detection stages and live motion/timers'
    )
    args = parser.parse_args()
    if not math.isfinite(args.duration) or args.duration < 0 or args.baud <= 0:
        parser.error('duration must be finite and >= 0, baud must be positive')
    if not 1 <= args.tcp_port <= 65535:
        parser.error('TCP port must be between 1 and 65535')
    if args.host and args.list_ports:
        parser.error('--list-ports is for USB serial, not --host')
    if args.host:
        connection = TcpConnection(
            args.host, args.tcp_port, stream_token() if args.token is None else args.token
        )
    else:
        try:
            import serial
            from serial.tools import list_ports
        except ImportError:
            parser.exit(
                1,
                'Install dependencies first: .venv/bin/python -m pip install -r requirements.txt\n',
            )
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
        # Set both lines before opening to avoid deliberately resetting the ESP32.
        # Some USB drivers can still toggle them briefly when opening the port.
        connection = serial.Serial(baudrate=args.baud, timeout=0.2, exclusive=True)
        connection.dtr = False
        connection.rts = False
        connection.port = args.port
    safe_label = re.sub(r'[^a-zA-Z0-9_-]+', '_', args.label)[:60] or 'unlabelled'
    stamp = datetime.now(UTC).strftime('%Y%m%dT%H%M%S_%fZ')
    folder = args.output_dir / f'{stamp}_{safe_label}'
    try:
        connection.open()
        folder.mkdir(parents=True, exist_ok=False)
        return capture(connection, folder, args.label, args.duration, args.show_states)
    except OSError as exc:
        hint = (
            'Connect the Mac and ESP32 to the same hotspot and check the ESP32 IP. Only one Wi-Fi recorder is supported.'
            if args.host
            else 'Close Arduino Serial Monitor/Plotter and check the USB port.'
        )
        if args.host and sys.platform == 'darwin' and exc.errno in (1, 13, 65):
            hint += (
                ' On macOS, also check System Settings > Privacy & Security > Local Network '
                'for the app running this terminal.'
            )
        print(f'Cannot record: {exc}\n{hint}', file=sys.stderr)
        return 1
    finally:
        connection.close()


if __name__ == '__main__':
    sys.exit(main())
