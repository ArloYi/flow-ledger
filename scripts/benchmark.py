"""Offline capacity test. Creates a disposable synthetic ledger, never opens a user's database."""
import argparse
from datetime import datetime, timedelta
import json
import math
from pathlib import Path
import statistics
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'app/core'))
from server import Meter


def populate(db, days):
    now = datetime.now().astimezone().replace(second=0, microsecond=0)
    today = now.replace(hour=0, minute=0)
    dates = []
    for age in range(days - 1, -1, -1):
        day = today - timedelta(days=age)
        start = day if age else max(day, now - timedelta(minutes=393))
        dates.append((day.date().isoformat(), int(start.timestamp())))
    with db:
        db.executemany('INSERT INTO networks VALUES(?,?,?)',
                       [('alpha', 'Office', 'wifi'), ('beta', 'Phone', 'hotspot')])
        db.execute('CREATE TEMP TABLE dates(day TEXT, start INTEGER)')
        db.executemany('INSERT INTO dates VALUES (?,?)', dates)
        db.execute('CREATE TEMP TABLE slots(i INTEGER)')
        db.executemany('INSERT INTO slots VALUES (?)', [(i,) for i in range(394)])
        db.execute("""INSERT INTO minutes
            SELECT start+i*60,day,strftime('%H:%M',start+i*60,'unixepoch','localtime'),
                   100000+i,30000+i,24,49.8,0 FROM dates CROSS JOIN slots""")
        db.execute('INSERT INTO daily SELECT day,SUM(down),SUM(up) FROM minutes GROUP BY day')
        db.execute("""INSERT INTO network_usage
            SELECT start+i*60,day,CASE WHEN i%17=0 THEN 'beta' ELSE 'alpha' END,100000+i,30000+i
            FROM dates CROSS JOIN slots UNION ALL
            SELECT start+i*60,day,'unknown',0,0 FROM dates CROSS JOIN slots WHERE i<261 ORDER BY 1""")
        db.execute('DROP TABLE slots')
        db.execute('DROP TABLE dates')
    return dates[-1][0]


def measure(fn, samples):
    times = []
    cpu = []
    for _ in range(samples):
        start = time.perf_counter_ns()
        process = time.process_time_ns()
        data = json.dumps(fn(), ensure_ascii=False).encode()
        cpu.append((time.process_time_ns() - process) / 1e6)
        times.append((time.perf_counter_ns() - start) / 1e6)
    return dict(bytes=len(data), p50_ms=round(statistics.median(times), 4),
                p95_ms=round(sorted(times)[math.ceil(samples * .95) - 1], 4),
                max_ms=round(max(times), 4), cpu_p50_ms=round(statistics.median(cpu), 4))


def export(meter, days):
    start = time.perf_counter()
    rows = size = 0
    first = None
    for chunk in meter.minute_chunks():
        if first is None:
            first = time.perf_counter() - start
        size += len(chunk)
        rows += chunk.count(b'\n')
    assert rows == days * 655 + 1
    return dict(rows=rows - 1, bytes=size, first_ms=round(first * 1000, 2),
                duration_s=round(time.perf_counter() - start, 3))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--days', type=int, choices=(36, 360, 3600), default=36)
    parser.add_argument('--samples', type=int, default=30)
    parser.add_argument('--rounds', type=int, default=1)
    parser.add_argument('--export', action='store_true')
    parser.add_argument('--legacy-poll', action='store_true', help='also measure full /api/stats')
    args = parser.parse_args()
    if args.samples < 1 or args.rounds < 1:
        parser.error('samples and rounds must be positive')
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'synthetic.sqlite3'
        meter = Meter(path, probe=lambda _: {})
        try:
            day = populate(meter.db, args.days)
            for i in range(90):
                meter.points.append(dict(time='09:00:00', stamp=1700000000+i*2, down=143700.4, up=23501.2))
            meter.updated = day + 'T12:00:00'
            calls = {
                'tray': meter.tray,
                'overview': lambda: dict(meter.overview(), speed_check=meter.speedcheck.snapshot()),
                'month': lambda: meter.ledger(day[:7], month_scope=True),
                'minutes': lambda: meter.history(day),
            }
            if args.legacy_poll:
                calls['legacy_poll'] = lambda: dict(meter.snapshot(), speed_check=meter.speedcheck.snapshot())
            print(json.dumps(dict(days=args.days, minutes=args.days * 394, networks=args.days * 655,
                                  file_bytes=path.stat().st_size, samples=args.samples,
                                  first_month=measure(calls['month'], 1))), flush=True)
            for i in range(args.rounds):
                result = {name: measure(fn, args.samples) for name, fn in calls.items()}
                if args.export:
                    result['export'] = export(meter, args.days)
                print(json.dumps(dict(round=i+1, **result)), flush=True)
        finally:
            meter.db.close()


if __name__ == '__main__':
    main()
