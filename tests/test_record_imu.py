import contextlib
import csv
import io
import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from tools.record_imu import EventTracker, TcpConnection, Timeline, capture, parse_sample

BASE = '100,0.0000,0.0000,1.0000,0.00,0.00,0.00,1.000,0.00,NORMAL,0'
RAW = BASE + ',0,0,4098,0,0,0'


class FakeSerial:
    port = 'test-port'
    baudrate = 460800
    in_waiting = 4096

    def __init__(self, chunks, failure=KeyboardInterrupt):
        self.chunks = iter(chunks)
        self.failure = failure

    def read(self, size):
        try:
            return next(self.chunks)
        except StopIteration:
            raise self.failure() from None


class RecorderTests(unittest.TestCase):
    def test_event_tracker_recovers_missing_alert_without_duplicates(self):
        tracker = EventTracker()
        baseline = parse_sample(RAW + ',0,0,0,0')
        self.assertEqual(tracker.observe(baseline, 0), (0, 0))
        recovered = parse_sample(RAW.replace('NORMAL', 'COOLDOWN') + ',1,90,0,29990')
        self.assertEqual(tracker.observe(recovered, 0), (1, 0))
        self.assertEqual(tracker.observe(recovered, 0), (0, 0))
        later = dict(recovered, event_id='3')
        self.assertEqual(tracker.observe(later, 0), (2, 0))

    def test_event_history_on_connect_is_not_a_new_fall(self):
        tracker = EventTracker()
        history = parse_sample(RAW + ',2,90,0,29990')
        self.assertEqual(tracker.observe(history, 0), (0, 2))
        self.assertEqual(tracker.observe(history, 0), (0, 0))
        reset = parse_sample(RAW + ',0,0,0,0')
        self.assertEqual(tracker.observe(reset, 1), (0, 0))
        event = dict(history, event_id='1', fall='1')
        self.assertEqual(tracker.observe(event, 1), (1, 0))

    def test_capture_keeps_prior_and_new_counts_separate(self):
        history = RAW.replace('NORMAL', 'COOLDOWN') + ',1,90,0,29990'
        new = history.replace(',1,90,0,29990', ',2,100,0,30000')
        payload = ('\n'.join([history, history, new, new]) + '\n').encode()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as out:
            folder = Path(tmp)
            status = capture(FakeSerial([payload]), folder, 'test', 0, show_states=True)
            info = json.loads((folder / 'session.json').read_text())
            self.assertEqual(status, 0)
            self.assertEqual(info['fall_events'], 1)
            self.assertEqual(info['prior_fall_events'], 1)
            self.assertIn('before this recording', out.getvalue())
            self.assertIn('recovered from persistent event counter', out.getvalue())
            self.assertIn('COOLDOWN', out.getvalue())

    def test_tcp_stream_records_and_reports_disconnect(self):
        event = RAW.replace('NORMAL,0', 'COOLDOWN,1')
        payload = (event + '\n').encode()
        with socket.socket() as server:
            server.bind(('127.0.0.1', 0))
            server.listen(1)

            def transmit():
                peer, _ = server.accept()
                with peer:
                    peer.sendall(payload[:20])
                    peer.sendall(payload[20:])

            thread = threading.Thread(target=transmit, daemon=True)
            thread.start()
            connection = TcpConnection('127.0.0.1', server.getsockname()[1])
            try:
                connection.open()
                with (
                    tempfile.TemporaryDirectory() as tmp,
                    contextlib.redirect_stdout(io.StringIO()),
                    contextlib.redirect_stderr(io.StringIO()),
                ):
                    folder = Path(tmp)
                    self.assertEqual(capture(connection, folder, 'test', 2), 1)
                    info = json.loads((folder / 'session.json').read_text())
                    self.assertEqual(info['samples'], 1)
                    self.assertEqual(info['fall_events'], 1)
                    self.assertEqual(info['transport'], 'tcp')
                    self.assertIsNone(info['baud'])
                    self.assertIn('closed the stream', info['stop_reason'])
                    self.assertEqual((folder / 'serial.log').read_bytes(), payload)
            finally:
                connection.close()
                thread.join(timeout=2)

    def test_both_firmware_formats(self):
        self.assertNotIn('raw_ax', parse_sample(BASE))
        self.assertEqual(parse_sample(RAW)['raw_az'], '4098')

    def test_invalid_samples(self):
        invalid = [
            BASE + ',0',
            BASE.replace('1.0000', 'nan'),
            BASE.replace('NORMAL', 'BOGUS'),
            RAW.replace('4098', '32768'),
            BASE.replace('100,', '-1,', 1),
            BASE[:-1] + '2',
        ]
        for row in invalid:
            with self.subTest(row=row), self.assertRaises(ValueError):
                parse_sample(row)

    def test_reset_and_rollover(self):
        timeline = Timeline()
        self.assertEqual(timeline.update(0xFFFFFFFA), (0, ''))
        self.assertEqual(timeline.update(4), (0, 10))
        self.assertEqual(timeline.update(1000), (0, 996))
        self.assertEqual(timeline.update(100), (1, ''))
        self.assertEqual(timeline.update(110), (1, 10))

    def test_fragmented_stream_and_fall_saved(self):
        event = RAW.replace('100,', '110,', 1).replace('NORMAL,0', 'COOLDOWN,1')
        stream = ('# Ready\ninvalid boot text\n' + RAW + '\n' + event + '\n').encode()
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            folder = Path(tmp)
            status = capture(
                FakeSerial([stream[:31], stream[31:80], stream[80:]]), folder, 'walking', 0
            )
            with (folder / 'samples.csv').open() as f:
                rows = list(csv.DictReader(f))
            info = json.loads((folder / 'session.json').read_text())
            self.assertEqual(status, 0)
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[1]['gap_ms'], '10')
            self.assertEqual(rows[1]['fall'], '1')
            self.assertEqual(rows[1]['activity_label'], 'walking')
            self.assertEqual(info['fall_events'], 1)
            self.assertEqual(info['skipped_lines'], 1)
            self.assertTrue(info['raw_counts_received'])
            self.assertEqual((folder / 'serial.log').read_bytes(), stream)

    def test_disconnect_preserves_samples(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.redirect_stdout(io.StringIO()),
            contextlib.redirect_stderr(io.StringIO()),
        ):
            folder = Path(tmp)
            status = capture(FakeSerial([(BASE + '\n').encode()], OSError), folder, 'rest', 0)
            self.assertEqual(status, 1)
            info = json.loads((folder / 'session.json').read_text())
            self.assertEqual(info['samples'], 1)
            self.assertFalse(info['raw_counts_received'])
            with (folder / 'samples.csv').open() as f:
                self.assertEqual(next(csv.DictReader(f))['raw_ax'], '')


if __name__ == '__main__':
    unittest.main()
