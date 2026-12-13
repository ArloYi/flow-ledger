import csv
from datetime import date, datetime, timezone
import io
import json
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen

from ledger import build_ledger, ledger_csv
from server import Meter, LocalHTTPServer, handler_for


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.meter = Meter(':memory:', probe=lambda _: {})
        self.db = self.meter.db
        self.db.execute("INSERT INTO networks VALUES ('fixture-wifi','示例 Wi-Fi','wifi')")
        self.db.execute("INSERT INTO networks VALUES ('fixture-phone','=SUM(1,2)','hotspot')")
        self.today = date(2026, 12, 2)

    def tearDown(self):
        self.db.close()

    def day(self, day, down=0, up=0, samples=1, network='fixture-wifi', label='12:00'):
        self.db.execute('INSERT INTO daily VALUES (?,?,?) ON CONFLICT(day) DO UPDATE SET down=down+excluded.down,up=up+excluded.up', (day, down, up))
        stamp = int(datetime.fromisoformat(day+'T'+label).replace(tzinfo=timezone.utc).timestamp())
        if samples:
            self.db.execute('INSERT INTO minutes VALUES (?,?,?,?,?,?,?,0)', (stamp, day, label, down, up, samples, samples*2))
            self.db.execute('INSERT INTO network_usage VALUES (?,?,?,?,?)', (stamp, day, network, down, up))
        self.db.commit()
        return stamp

    def ledger(self, month, network='all'):
        return build_ledger(self.db, month, network, today=self.today)

    def test_month_index_keeps_old_and_empty_months(self):
        self.day('2026-07-11', 700, 30)
        self.day('2026-11-30', 900, 40)
        self.day('2026-12-02', 100, 10)
        result = self.ledger('2026-07')
        self.assertEqual(result['meta']['months'], ['2026-12','2026-11','2026-10','2026-09','2026-08','2026-07'])
        self.assertEqual(result['meta']['earliest_day'], '2026-07-11')
        self.assertEqual(result['meta']['latest_day'], '2026-12-02')
        self.assertEqual(result['totals']['total'], 730)
        self.assertEqual(self.ledger('2026-09')['totals']['missing_days'], 30)
        self.assertEqual(result['days'][0]['status'], 'before_recording')

    def test_measured_zero_differs_from_no_samples_and_missing(self):
        self.day('2026-11-01', samples=0)
        self.day('2026-11-02', samples=3)
        rows = self.ledger('2026-11')['days']
        self.assertEqual(rows[0]['status'], 'no_samples')
        self.assertIsNone(rows[0]['down'])
        self.assertEqual(rows[1]['status'], 'recorded')
        self.assertEqual(rows[1]['total'], 0)
        self.assertEqual(rows[1]['samples'], 3)
        self.assertEqual(rows[2]['status'], 'missing')
        self.assertIsNone(rows[2]['total'])

    def test_future_and_empty_database(self):
        empty = self.ledger('2026-12')
        self.assertIsNone(empty['meta']['earliest_day'])
        self.assertEqual(empty['meta']['months'], [])
        self.assertEqual(empty['days'][0]['status'], 'before_recording')
        self.assertEqual(empty['days'][2]['status'], 'future')
        self.assertEqual(empty['totals']['recorded_days'], 0)

    def test_legacy_totals_survive_without_inventing_minutes(self):
        self.day('2026-08-31', down=1900, up=120, samples=0)
        result = self.ledger('2026-08')
        row = result['days'][-1]
        self.assertEqual(row['status'], 'recorded')
        self.assertTrue(row['summary_only'])
        self.assertEqual(row['samples'], 0)
        self.assertEqual(row['networks'][0]['id'], 'legacy')
        self.assertEqual(result['totals']['total'], 2020)
        self.assertEqual(self.ledger('2026-08','legacy')['totals']['total'], 2020)
        self.assertEqual(self.meter.history('2026-08-31')['minutes'], [])

    def test_network_filter_applies_to_month_day_and_minute_totals(self):
        self.day('2026-11-30', 200, 30, label='23:58')
        self.day('2026-11-30', 800, 70, network='fixture-phone', label='23:59')
        self.day('2026-12-01', 900, 40, label='00:00')
        selected = self.ledger('2026-11', 'fixture-phone')
        self.assertEqual(selected['totals']['down'], 800)
        self.assertEqual(selected['totals']['up'], 70)
        self.assertEqual(selected['days'][-1]['total'], 870)
        self.assertEqual([n['id'] for n in selected['days'][-1]['networks']], ['fixture-phone'])
        minutes = self.meter.history('2026-11-30', 'fixture-phone')['minutes']
        self.assertEqual([(r['label'],r['down'],r['up']) for r in minutes], [('23:59',800,70)])
        absent = self.ledger('2026-12', 'fixture-phone')['days'][0]
        self.assertEqual(absent['status'], 'no_samples')
        self.assertIsNone(absent['down'])
        self.assertEqual(self.ledger('2026-12')['totals']['total'], 940)

    def test_csv_matches_visible_totals_keeps_zero_and_guards_formula(self):
        self.day('2026-11-01', 1300, 221, network='fixture-phone')
        self.day('2026-11-02', 0, 0, network='fixture-phone')
        self.day('2026-11-03', samples=0)
        result = self.ledger('2026-11', 'fixture-phone')
        rows = list(csv.DictReader(io.StringIO(ledger_csv(result).decode('utf-8-sig'))))
        self.assertEqual(len(rows),30)
        self.assertEqual(sum(int(r['合计 (bytes)'] or 0) for r in rows),result['totals']['total'])
        self.assertEqual(rows[0]['网络筛选'], "'=SUM(1,2)")
        self.assertEqual(rows[1]['合计 (bytes)'], '0')
        self.assertEqual(rows[2]['合计 (bytes)'], '')
        self.assertEqual(rows[3]['记录状态'], '未记录')

    def test_csv_legacy_routes_guard_user_names(self):
        self.day('2026-11-01', 10, 5, network='fixture-phone')
        self.assertIn("'=SUM(1,2)", self.meter.minute_csv().decode('utf-8-sig'))

    def test_read_only_queries_preserve_rows(self):
        self.day('2026-11-07', 23, 17)
        before = list(self.db.iterdump())
        self.ledger('2026-08')
        self.ledger('2026-11', 'fixture-phone')
        ledger_csv(self.ledger('2026-11'))
        self.assertEqual(before, list(self.db.iterdump()))

    def test_leap_year_and_year_boundary(self):
        self.day('2024-02-29', 1, 2)
        self.day('2025-12-31', 3, 4)
        self.day('2026-01-01', 5, 6)
        self.assertEqual(len(self.ledger('2024-02')['days']),29)
        self.assertEqual(len(self.ledger('2025-02')['days']),28)
        self.assertEqual(self.ledger('2025-12')['totals']['total'],7)
        self.assertEqual(self.ledger('2026-01')['totals']['total'],11)

    def test_invalid_filters_rejected(self):
        for value in ('2026-13','2026-00','26-11','2026-1','2026-11-01',"2026-11' OR 1=1",'0000-01'):
            with self.assertRaises(ValueError):self.ledger(value)
        with self.assertRaises(ValueError):self.ledger('2026-11','not-a-network')
        with self.assertRaises(ValueError):self.meter.history('2026-11-31')

    def test_today_samples_distinguishes_startup_baseline_from_measured_zero(self):
        today = datetime.now().astimezone().date().isoformat()
        self.day(today, samples=0)
        baseline = self.meter.snapshot()
        self.assertEqual(baseline['today_samples'], 0)
        self.assertEqual(baseline['days'][0]['down'], 0)
        self.day(today, samples=3)
        measured = self.meter.snapshot()
        self.assertEqual(measured['today_samples'], 3)
        self.assertEqual(measured['days'][0]['down'], 0)

    def test_http_month_history_and_export_contract(self):
        self.day('2026-11-07',130,50)
        http = LocalHTTPServer(('127.0.0.1',0), handler_for(self.meter))
        worker = threading.Thread(target=http.serve_forever,daemon=True);worker.start()
        base='http://127.0.0.1:'+str(http.server_port)
        try:
            with urlopen(base+'/api/ledger?month=2026-11&network=fixture-wifi') as response:
                data=json.load(response)
            self.assertEqual(data['totals']['total'],180)
            with urlopen(base+'/export-ledger.csv?month=2026-11&network=fixture-wifi') as response:
                self.assertIn('attachment',response.headers['Content-Disposition'])
                text=response.read().decode('utf-8-sig')
                self.assertIn('2026-11-07',text)
            with self.assertRaises(HTTPError) as caught:urlopen(base+'/api/ledger?month=2026-99')
            self.assertEqual(caught.exception.code,400)
            with self.assertRaises(HTTPError) as caught:urlopen(base+'/api/history?day=2026-11-07&network=absent')
            self.assertEqual(caught.exception.code,400)
        finally:
            http.shutdown();http.server_close();worker.join()


if __name__=='__main__':unittest.main()
