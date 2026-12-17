import http.client
import json
import socket
import tempfile
import threading
import time
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

from tools.collect import Collector, TcpLink, make_handler
from tools.record_imu import stream_token

ROW = '{t},0.0000,0.0000,1.0000,0.00,0.00,0.00,1.000,0.00,{state},{fall},0,0,4098,0,0,0,{eid},{last},0,0'


def row(t, state='NORMAL', fall=0, eid=0, last=0):
    return ROW.format(t=t, state=state, fall=fall, eid=eid, last=last)


class CollectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.out = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_records_labelled_session_with_markers(self):
        c = Collector('127.0.0.1', 1, self.out)
        c.handle_line(row(0))  # before Record: not saved
        self.assertIsNone(c.start('fall_forward', 'left wrist', 'yes'))
        self.assertIsNotNone(c.start('again'))  # only one recording at a time
        c.handle_line(row(10))
        c.mark('fell now')
        c.handle_line(row(20, 'COOLDOWN', 1, 1, 20))
        c.handle_line('garbage')
        c.handle_line('# Wi-Fi recorder connected.')
        self.assertIsNone(c.stop())
        folder = next(self.out.iterdir())
        meta = json.loads((folder / 'session.json').read_text())
        self.assertEqual(
            (meta['label'], meta['expected_fall'], meta['notes']),
            ('fall_forward', 'yes', 'left wrist'),
        )
        self.assertEqual((meta['samples'], meta['fall_events'], meta['skipped_lines']), (2, 1, 1))
        self.assertEqual(meta['markers'][0]['device_t_ms'], 10)
        self.assertEqual(meta['markers'][0]['note'], 'fell now')
        lines = (folder / 'samples.csv').read_text().splitlines()
        self.assertEqual(len(lines), 3)
        self.assertIn('fall_forward', lines[1])
        self.assertEqual(c.history()[0]['label'], 'fall_forward')

    def test_rejects_missing_label_and_bad_choice(self):
        c = Collector('127.0.0.1', 1, self.out)
        self.assertIsNotNone(c.start('  '))
        self.assertIsNotNone(c.start('walk', expected='maybe'))
        self.assertIsNone(c.session)

    def test_duration_stops_recording(self):
        c = Collector('127.0.0.1', 1, self.out)
        c.start('walking', expected='no', duration=0.01)
        time.sleep(0.02)
        c.handle_line(row(10))
        self.assertIsNone(c.session)
        meta = json.loads(next(self.out.glob('*/session.json')).read_text())
        self.assertEqual(meta['stop_reason'], 'duration reached')

    def test_reconnects_and_keeps_one_recording(self):
        server = socket.socket()
        server.bind(('127.0.0.1', 0))
        server.listen()
        port = server.getsockname()[1]

        def fake_esp32():
            for start in (0, 1000):  # second connection continues after a drop
                conn, _ = server.accept()
                time.sleep(0.2)
                conn.sendall(''.join(row(start + i * 10) + '\n' for i in range(5)).encode())
                time.sleep(0.2)
                conn.close()

        threading.Thread(target=fake_esp32, daemon=True).start()

        c = Collector('127.0.0.1', port, self.out)
        c.start('walking', expected='no')
        threading.Thread(target=c.run, daemon=True).start()
        deadline = time.time() + 5
        while time.time() < deadline and c.status()['recording']['rows'] < 10:
            time.sleep(0.05)
        c.running = False
        c.stop()
        server.close()
        meta = json.loads(next(self.out.glob('*/session.json')).read_text())
        self.assertEqual(meta['samples'], 10)
        self.assertGreaterEqual(meta['reconnects'], 1)
        self.assertEqual(meta['gaps_over_100ms'], 1)


class SecurityTests(unittest.TestCase):
    def test_stream_token_read_from_secrets(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'secrets.h'
            path.write_text('#define WIFI_SSID "x"\n#define STREAM_TOKEN "abc123"\n')
            self.assertEqual(stream_token(path), 'abc123')
            self.assertEqual(stream_token(Path(tmp) / 'missing.h'), '')

    def test_link_sends_token_first(self):
        server = socket.socket()
        server.bind(('127.0.0.1', 0))
        server.listen()
        client = socket.create_connection(server.getsockname())
        conn, _ = server.accept()
        TcpLink(client, 'tok')
        self.assertEqual(conn.recv(16), b'tok\n')
        for sk in (client, conn, server):
            sk.close()

    def test_page_key_cookie_and_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            httpd = ThreadingHTTPServer(
                ('127.0.0.1', 0), make_handler(Collector('127.0.0.1', 1, tmp), 'secret')
            )
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            port = httpd.server_address[1]

            def get(path, cookie=None):
                c = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                c.request('GET', path, headers={'Cookie': cookie} if cookie else {})
                r = c.getresponse()
                r.read()
                return r

            self.assertEqual(get('/status').status, 403)
            self.assertEqual(get('/status', 'k=wrong').status, 403)
            first = get('/?k=secret')
            self.assertEqual((first.status, first.getheader('Location')), (303, '/'))
            self.assertIn('HttpOnly', first.getheader('Set-Cookie'))
            ok = get('/status', 'k=secret')
            self.assertEqual(ok.status, 200)
            self.assertEqual(ok.getheader('X-Frame-Options'), 'DENY')
            self.assertIn("frame-ancestors 'none'", ok.getheader('Content-Security-Policy'))
            self.assertNotIn('Python', ok.getheader('Server'))
            httpd.shutdown()
            httpd.server_close()


if __name__ == '__main__':
    unittest.main()
