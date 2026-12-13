"""Fault injection, day boundaries, query counts and streaming compatibility."""
import csv
from datetime import datetime, timedelta, timezone
import http.client
import io
import sqlite3
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from server import LocalHTTPServer, Meter, handler_for


class AccountingTests(unittest.TestCase):
    def setUp(self):
        self.meter = Meter(':memory:', probe=lambda _: {'en0': {'id': 'desk', 'name': 'Desk'}})
        self.db = self.meter.db
        self.addCleanup(self.db.close)

    def sample(self, counter, wall=None, elapsed=None):
        output = f'en0 1500 <Link#2> 0 0 {counter} 0 0 {counter * 2} 0'
        with patch('server.sys.platform', 'darwin'), patch(
                'server.subprocess.run', return_value=SimpleNamespace(stdout=output)):
            if wall is None:
                self.meter.sample()
                return
            with patch('server.datetime') as clock, patch('server.time.monotonic', return_value=elapsed):
                clock.now.return_value.astimezone.return_value = wall
                self.meter.sample()

    def check_totals(self, expected):
        for table in ('daily', 'minutes', 'network_usage'):
            total = self.db.execute('SELECT SUM(down), SUM(up) FROM ' + table).fetchone()
            self.assertEqual(total, (expected, expected * 2), table)

    def test_an_aborted_write_never_advances_baseline_or_only_one_table(self):
        self.sample(1000)
        self.sample(1200)
        self.db.execute("""CREATE TRIGGER fail BEFORE INSERT ON network_usage
                        BEGIN SELECT RAISE(ABORT, 'disk full'); END""")
        with self.assertRaises(sqlite3.DatabaseError):
            self.sample(1300)
        self.assertFalse(self.db.in_transaction)
        self.check_totals(200)
        self.assertEqual(self.meter.previous['en0'][0], 1200)
        self.assertEqual(self.meter.revision, 2)
        self.db.execute('DROP TRIGGER fail')
        self.sample(1350)
        self.sample(1400)
        self.check_totals(400)
        self.assertEqual(self.meter.revision, 4)

    def test_worker_recovery_keeps_bytes_but_marks_uncertain_interval(self):
        self.sample(500)
        self.db.execute("""CREATE TRIGGER fail BEFORE INSERT ON minutes
                        BEGIN SELECT RAISE(ABORT, 'disk full'); END""")
        original = self.meter.sample
        with patch.object(self.meter, 'sample', side_effect=lambda: self._fail_once(original)):
            self.meter.run()
        self.assertTrue(self.meter.error)
        self.assertIsNone(self.meter.speed_identity()[0])
        self.db.execute('DROP TRIGGER fail')
        self.sample(610)
        self.check_totals(110)
        self.assertEqual(self.db.execute('SELECT network_id FROM network_usage').fetchone()[0], 'switch')
        self.assertEqual(self.db.execute('SELECT gap FROM minutes').fetchone()[0], 1)
        self.assertIsNone(self.meter.error)

    def _fail_once(self, original):
        self.meter.stop.set()
        with patch('server.sys.platform', 'darwin'), patch('server.subprocess.run',
                return_value=SimpleNamespace(stdout='en0 1500 <Link#2> 0 0 600 0 0 1200 0')):
            original()

    def test_midnight_jump_and_clock_rewind(self):
        first = datetime(2025, 12, 31, 23, 59, 56, tzinfo=timezone.utc)
        for i, delta in enumerate([0, 2, 4, 6, 240, 8]):
            self.sample(100 + i*10, first + timedelta(seconds=delta), i*2+1)
        self.check_totals(50)
        days = self.db.execute('SELECT day,down FROM daily ORDER BY day').fetchall()
        self.assertEqual(days, [('2025-12-31', 10), ('2026-01-01', 40)])
        self.assertEqual(self.meter._export_epoch, 1)
        self.assertEqual(self.db.execute('SELECT SUM(gap) FROM minutes').fetchone()[0], 2)
        self.assertEqual(self.db.execute(
            "SELECT SUM(down) FROM network_usage WHERE network_id='switch'").fetchone()[0], 20)

    def test_change_timezone_within_an_existing_minute_keeps_one_date(self):
        t = datetime(2025, 12, 31, 23, 59, 50, tzinfo=timezone.utc)
        self.sample(10, t, 1)
        self.sample(20, t + timedelta(seconds=2), 3)
        east = t.astimezone(timezone(timedelta(hours=2)))
        self.sample(30, east + timedelta(seconds=4), 5)
        self.sample(40, east + timedelta(seconds=12), 13)
        self.check_totals(30)
        for table in ('daily', 'minutes', 'network_usage'):
            rows = self.db.execute('SELECT day,SUM(down) FROM '+table+' GROUP BY day ORDER BY day')
            self.assertEqual(rows.fetchall(), [('2025-12-31', 20), ('2026-01-01', 10)])

    def seed(self, count=1440):
        day = '2024-02-29'
        self.db.execute("INSERT INTO networks VALUES ('desk','=Example','wifi')")
        self.db.execute('INSERT INTO daily VALUES (?,?,?)', (day, count*100, count*20))
        self.db.executemany('INSERT INTO minutes VALUES (?,?,?,?,?,?,?,?)',
            ((i*60, day, f'{i//60:02d}:{i%60:02d}', 100, 20, 29, 59.5, 0) for i in range(count)))
        self.db.executemany('INSERT INTO network_usage VALUES (?,?,?,?,?)',
            ((i*60, day, 'desk', 100, 20) for i in range(count)))
        self.db.commit()
        return day

    def test_full_day_uses_two_queries_and_tray_one(self):
        day = self.seed()
        queries = []
        self.db.set_trace_callback(queries.append)
        rows = self.meter.history(day)['minutes']
        self.assertEqual(len(queries), 2)
        self.assertEqual(len(rows), 1440)
        self.assertEqual(rows[0]['label'], '23:59')
        self.assertEqual(rows[-1]['label'], '00:00')
        queries.clear()
        tray = self.meter.tray()
        self.assertEqual(len(queries), 1)
        self.assertNotIn('network', queries[0])
        self.assertNotIn('minutes', tray)
        self.assertNotIn('network_profiles', tray)
        self.assertTrue(self.meter.overview()['has_usage'])

    def test_month_scope_never_needs_historical_scan_or_loses_legacy(self):
        self.seed(5)
        self.db.execute("INSERT INTO daily VALUES ('2023-09-05',42,314)")
        with patch('server.has_legacy_usage', side_effect=AssertionError('scanned previous years')):
            past = self.meter.ledger('2023-09', month_scope=True)
            now = self.meter.ledger('2024-02', month_scope=True)
            none = self.meter.ledger('2024-02', 'legacy', month_scope=True)
        self.assertEqual(past['totals']['total'], 356)
        self.assertEqual(now['totals']['total'], 600)
        self.assertEqual(none['totals']['total'], 0)
        for item in (past, none, self.meter.ledger('2024-02')):
            self.assertIn('legacy', [n['id'] for n in item['meta']['networks']])

    def test_export_is_chunk_size_independent_and_preserves_legacy(self):
        day = self.seed(23)
        self.db.execute("DELETE FROM network_usage WHERE stamp=60")
        self.db.execute("UPDATE network_usage SET down=21 WHERE stamp=120")
        self.db.commit()
        expected = self.meter.minute_csv()
        self.assertEqual(b''.join(self.meter.minute_chunks(3)), expected)
        self.assertEqual(expected.count(b'\xef\xbb\xbf'), 1)
        rows = list(csv.reader(io.StringIO(expected.decode('utf-8-sig'))))
        self.assertEqual(rows[1][2], "'=Example")
        self.assertEqual(sum(int(r[-1]) for r in rows[1:]), 2760)
        self.assertEqual([r['down'] for r in self.meter.history(day, 'legacy')['minutes']], [79, 100])

    def test_export_releases_ledger_lock_and_stops_on_rename(self):
        self.seed(9)
        stream = self.meter.minute_chunks(2)
        next(stream)
        self.assertFalse(self.meter.lock.locked())
        self.meter.set_network('desk', 'New label', 'hotspot')
        with self.assertRaises(InterruptedError):
            next(stream)

    def test_http_chunked_download_and_exclusion(self):
        self.seed(650)
        httpd = LocalHTTPServer(('127.0.0.1', 0), handler_for(self.meter))
        self.addCleanup(httpd.server_close)
        self.addCleanup(httpd.shutdown)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        client = http.client.HTTPConnection('127.0.0.1', httpd.server_port, timeout=5)
        self.addCleanup(client.close)
        with self.meter._export_lock:
            client.request('GET', '/export-minutes.csv')
            response = client.getresponse()
            self.assertEqual(response.status, 409)
            response.read()
        client.request('GET', '/export-minutes.csv')
        response = client.getresponse()
        self.assertTrue(response.chunked)
        self.assertEqual(response.read(), self.meter.minute_csv())
