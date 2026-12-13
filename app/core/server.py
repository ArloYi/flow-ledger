#!/usr/bin/env python3
"""Local macOS and Windows network meter. Python standard library only."""
from pathlib import Path
from process_support import acquire_lock, parent_alive

ROOT = Path(__file__).resolve().parent

# Reject a second recorder before loading the HTTP server or opening SQLite.
if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open', action='store_true')
    parser.add_argument('--parent-pid', type=int)
    parser.add_argument('--data-dir', type=Path)
    args = parser.parse_args()
    data = args.data_dir or ROOT / '.data'
    data.mkdir(parents=True, exist_ok=True)
    try:
        collector_lock = acquire_lock(data / 'collector.lock')
    except BlockingIOError:
        raise SystemExit('同一个数据文件夹已有采集程序运行，已阻止重复记账。')

import sys
import os
import csv
from collections import defaultdict
import io
import json
import re
import sqlite3
import subprocess
import threading
import time
from collections import deque
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer
from urllib.parse import urlparse, parse_qs
from networks import probe_attached, attribution
from speedcheck import SpeedCheck
from device import DeviceMonitor
from ledger import build_ledger, ledger_csv, valid_day, validate_network, csv_safe, has_legacy_usage


class LocalHTTPServer(ThreadingHTTPServer):
    def server_bind(self):
        # Local UI does not need reverse DNS; it can stall on disconnected hosts.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]



def read_interfaces(output):
    result = {}
    for line in output.splitlines():
        parts = line.split()
        if len(parts) < 10 or not re.fullmatch(r'en\d+\*?', parts[0]) or not parts[2].startswith('<Link#'):
            continue
        # The address column is absent on some interfaces; the last seven are stable.
        tail = parts[-7:]
        result[parts[0].rstrip('*')] = (int(tail[2]), int(tail[5]))
    if not result:
        raise ValueError('没有找到可统计的 Wi-Fi / 有线网卡')
    return result


def difference(previous, current):
    down = up = 0
    for name, values in current.items():
        old = previous.get(name)
        if old is not None:
            down += max(0, values[0] - old[0])
            up += max(0, values[1] - old[1])
    return down, up


class Meter:
    def __init__(self, db_path, probe=None, parent_pid=None):
        self.device = DeviceMonitor(Path(db_path).parent, parent_pid)
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(db_path), check_same_thread=False)
        self.db.execute('CREATE TABLE IF NOT EXISTS daily (day TEXT PRIMARY KEY, down INTEGER NOT NULL, up INTEGER NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS minutes (stamp INTEGER PRIMARY KEY, day TEXT NOT NULL, label TEXT NOT NULL, down INTEGER NOT NULL, up INTEGER NOT NULL, samples INTEGER NOT NULL, seconds REAL NOT NULL, gap INTEGER NOT NULL)')
        self.db.execute('CREATE INDEX IF NOT EXISTS minute_day ON minutes(day)')
        self.db.execute("CREATE TABLE IF NOT EXISTS networks (id TEXT PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL DEFAULT 'unknown')")
        self.db.execute('CREATE TABLE IF NOT EXISTS network_usage (stamp INTEGER, day TEXT, network_id TEXT, down INTEGER, up INTEGER, PRIMARY KEY(stamp,network_id))')
        self.db.execute('CREATE INDEX IF NOT EXISTS usage_day ON network_usage(day)')
        for key, name in [('unknown', '未分类'), ('switch', '切换期间')]:
            self.db.execute('INSERT OR IGNORE INTO networks(id,name) VALUES (?,?)', (key, name))
        self.db.execute('CREATE TABLE IF NOT EXISTS speed_tests (id INTEGER PRIMARY KEY, network_id TEXT, result TEXT)')
        self.db.commit()
        self.previous = None
        self.last_time = None
        self.last_wall = None
        latest = self.db.execute('SELECT stamp,day FROM minutes ORDER BY stamp DESC LIMIT 1').fetchone()
        self.last_bucket, self._bucket_day = latest or (None, None)
        self._high_stamp = self.last_bucket
        self._legacy = None
        self._data_version = None
        self._export_epoch = 0
        self._export_lock = threading.Lock()
        self.points = deque(maxlen=90)
        self.interfaces = []
        self.error = None
        self.updated = None
        self.started = datetime.now().astimezone().isoformat()
        self.stop = threading.Event()
        self.probe = probe or probe_attached
        self.networks = {}
        self.previous_networks = {}
        self.network_generation = 0
        self.revision = 0
        self.speedcheck = SpeedCheck(self.speed_identity, self.save_speed)

    def sample(self):
        if sys.platform == 'win32':
            from windows_networks import collect
            current, network_map = collect()
        else:
            raw = subprocess.run(['/usr/sbin/netstat', '-ibn'], capture_output=True, text=True, timeout=5, check=True)
            current = read_interfaces(raw.stdout)
            network_map = self.probe(current)
        now = time.monotonic()
        wall = datetime.now().astimezone()
        with self.lock:
            elapsed = now - self.last_time if self.last_time is not None else 0
            stamp = int(wall.timestamp()) // 60 * 60
            day = wall.date().isoformat()
            # A time-zone change can move an existing minute across midnight.
            # Keep that minute on its original day in all three tables.
            if self.previous is not None:
                if stamp == self.last_bucket:
                    day = self._bucket_day
                elif self._high_stamp is not None and stamp <= self._high_stamp:
                    existing = self.db.execute('SELECT day FROM minutes WHERE stamp=?', (stamp,)).fetchone()
                    if existing:
                        day = existing[0]
            wall_jump = self.last_wall is not None and abs(wall.timestamp() - self.last_wall - elapsed) > 10
            interrupted = elapsed > 10 or wall_jump or self.error is not None
            missing = self.last_bucket is not None and abs(stamp - self.last_bucket) > 60
            by_network = defaultdict(lambda: [0, 0])
            for interface, counters in current.items():
                old = (self.previous or {}).get(interface)
                if old is None:
                    continue
                key = 'switch' if interrupted else attribution(self.previous_networks, network_map, interface)
                group = by_network[key]
                group[0] += max(0, counters[0] - old[0])
                group[1] += max(0, counters[1] - old[1])
            down = sum(pair[0] for pair in by_network.values())
            up = sum(pair[1] for pair in by_network.values())
            # Commit all three views together. No published baseline advances on failure.
            with self.db:
                self.db.execute(
                    'INSERT INTO daily VALUES (?, ?, ?) ON CONFLICT(day) DO UPDATE '
                    'SET down=down+excluded.down, up=up+excluded.up', (day, down, up))
                if self.previous is not None:
                    self.save_minute(wall, down, up, elapsed, interrupted or missing)
                    self.db.executemany(
                        'INSERT INTO network_usage VALUES (?,?,?,?,?) '
                        'ON CONFLICT(stamp,network_id) DO UPDATE SET '
                        'down=down+excluded.down, up=up+excluded.up',
                        [(stamp, day, key, *amounts) for key, amounts in by_network.items()])
                self.db.executemany(
                    'INSERT OR IGNORE INTO networks(id,name) VALUES (?,?)',
                    [(profile['id'], profile['name']) for profile in network_map.values()])
            if self.previous is not None:
                if self._high_stamp is not None and stamp < self._high_stamp:
                    self._export_epoch += 1
                else:
                    self._high_stamp = stamp
                self.last_bucket, self._bucket_day = stamp, day
            if self.networks != network_map or interrupted:
                self.network_generation += 1
            self.networks = self.previous_networks = network_map
            self.previous, self.last_time, self.last_wall = current, now, wall.timestamp()
            self.interfaces = sorted(current)
            self.updated = wall.isoformat()
            self.revision += 1
            self.error = None
            self.points.append({'time': wall.strftime('%H:%M:%S'), 'stamp': wall.timestamp(),
                                'down': down / elapsed if elapsed else 0,
                                'up': up / elapsed if elapsed else 0})

    def speed_identity(self):
        with self.lock:
            return self._speed_identity()

    def _speed_identity(self):
        ids = [p['id'] for p in self.networks.values()]
        fresh = self.last_time is not None and time.monotonic() - self.last_time < 10
        key = ids[0] if len(ids) == 1 and ids[0] != 'unknown' and not self.error and fresh else None
        return key, self.network_generation

    def save_speed(self, result, token):
        with self.lock:
            if self._speed_identity() != (result['network_id'], token):
                raise InterruptedError('网络已变化，本次不评级')
            with self.db:
                self.db.execute('INSERT INTO speed_tests(network_id,result) VALUES (?,?)',
                                (result['network_id'], json.dumps(result)))

    def save_minute(self, wall, down, up, elapsed, gap=False):
        # Deltas belong to the sampling end minute. Do not invent intervening
        # samples when the computer sleeps; mark the first resumed bucket.
        stamp = int(wall.timestamp()) // 60 * 60
        self.db.execute('''INSERT INTO minutes VALUES (?, ?, ?, ?, ?, 1, ?, ?)
            ON CONFLICT(stamp) DO UPDATE SET down=down+excluded.down,
            up=up+excluded.up, samples=samples+1, seconds=seconds+excluded.seconds,
            gap=MAX(gap, excluded.gap)''',
            (stamp, wall.date().isoformat(), wall.strftime('%H:%M'), down, up,
             elapsed if elapsed <= 10 and not gap else 0, int(gap or elapsed > 10)))

    def minute_rows(self, day=None, all_rows=False):
        query = 'SELECT stamp, day, label, down, up, samples, seconds, gap FROM minutes'
        if day:
            cursor = self.db.execute(query + ' WHERE day=? ORDER BY stamp DESC', (day,))
        elif all_rows:
            cursor = self.db.execute(query + ' ORDER BY stamp DESC')
        else:
            end = int(time.time()) // 60 * 60
            cursor = self.db.execute(query + ' WHERE stamp BETWEEN ? AND ? ORDER BY stamp DESC', (end - 59 * 60, end))
        keys = ['stamp', 'day', 'label', 'down', 'up', 'samples', 'seconds', 'gap']
        return [dict(zip(keys, row)) for row in cursor]

    def network_breakdown(self, day=None, stamp=None, total=None):
        where, args = ('u.stamp=?', (stamp,)) if stamp is not None else ('u.day=?', (day,))
        rows = [dict(zip(['id', 'name', 'kind', 'down', 'up'], r)) for r in self.db.execute('SELECT n.id,n.name,n.kind,SUM(u.down),SUM(u.up) FROM network_usage u JOIN networks n ON n.id=u.network_id WHERE '+where+' GROUP BY n.id ORDER BY SUM(u.down+u.up) DESC', args)]
        if total:
            down = max(0, total['down']-sum(r['down'] for r in rows))
            up = max(0, total['up']-sum(r['up'] for r in rows))
            if down or up:
                rows.append({'id': 'legacy', 'name': '升级前的记录', 'kind': 'unknown', 'down': down, 'up': up})
        return rows

    def set_network(self, key, name, kind):
        if kind not in ('wifi', 'hotspot', 'other', 'unknown') or not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
            raise ValueError('网络名称或类型无效')
        with self.lock:
            if key in ('unknown', 'switch') or not self.db.execute('SELECT 1 FROM networks WHERE id=?', (key,)).fetchone():
                raise ValueError('无法识别此网络，暂时不能保存分类')
            with self.db:
                self.db.execute('UPDATE networks SET name=?,kind=? WHERE id=?', (name.strip(), kind, key))
            self._export_epoch += 1

    def ledger(self, month, network='all', month_scope=False):
        with self.lock:
            if month_scope:
                return build_ledger(self.db, month, network, month_scope=True)
            # A successful sample increases daily and attributed bytes equally.
            # Only legacy imports or a different writer can change the residual.
            version = self.db.execute('PRAGMA data_version').fetchone()[0]
            if self._legacy is None or version != self._data_version:
                self._legacy = has_legacy_usage(self.db)
                self._data_version = version
            return build_ledger(self.db, month, network, legacy=self._legacy)

    def _attach_networks(self, rows, day=None):
        if not rows:
            return rows
        if day is not None:
            where = 'u.stamp IN (SELECT stamp FROM minutes WHERE day=?)'
            args = (day,)
        else:
            where = 'u.stamp BETWEEN ? AND ?'
            args = (rows[-1]['stamp'], rows[0]['stamp'])
        groups = defaultdict(list)
        sql = (
            'SELECT u.stamp, n.id, n.name, n.kind, u.down, u.up '
            'FROM network_usage u JOIN networks n ON n.id=u.network_id WHERE ' + where +
            ' ORDER BY u.stamp DESC, u.down+u.up DESC, n.id')
        for stamp, key, name, kind, down, up in self.db.execute(sql, args):
            groups[stamp].append(dict(id=key, name=name, kind=kind, down=down, up=up))
        for row in rows:
            nets = groups[row['stamp']]
            down = max(0, row['down'] - sum(n['down'] for n in nets))
            up = max(0, row['up'] - sum(n['up'] for n in nets))
            if down or up:
                nets.append(dict(id='legacy', name='升级前的记录', kind='unknown', down=down, up=up))
            row['networks'] = nets
        return rows

    def history(self, day, network='all'):
        valid_day(day)
        with self.lock:
            validate_network(self.db, network)
            rows = self._attach_networks(self.minute_rows(day), day)
        selected = []
        for row in rows:
            if network != 'all':
                row['networks'] = [n for n in row['networks'] if n['id'] == network]
                if not row['networks']:
                    continue
                row['down'] = sum(n['down'] for n in row['networks'])
                row['up'] = sum(n['up'] for n in row['networks'])
            selected.append(row)
        return {'day': day, 'network': network, 'minutes': selected}

    def minute_chunks(self, batch_size=256):
        # Capture the mutable minute on the first page. Subsequent normal writes
        # only touch newer stamps. Abort if a rename or clock rewind invalidates it.
        before = None
        keys = ('stamp', 'day', 'label', 'down', 'up', 'samples', 'seconds', 'gap')
        labels = {'wifi': '普通 Wi-Fi', 'hotspot': '手机热点', 'other': '其他网络', 'unknown': '未分类'}
        while True:
            with self.lock:
                revision = (self._export_epoch, self.db.execute('PRAGMA data_version').fetchone()[0])
                if before is None:
                    initial = revision
                elif initial != revision:
                    raise InterruptedError('历史记录发生变化，请重新导出')
                query = 'SELECT stamp, day, label, down, up, samples, seconds, gap FROM minutes'
                args = (batch_size,)
                if before is not None:
                    query += ' WHERE stamp < ?'
                    args = (before, batch_size)
                rows = [dict(zip(keys, row)) for row in self.db.execute(
                    query + ' ORDER BY stamp DESC LIMIT ?', args)]
                self._attach_networks(rows)
            stream = io.StringIO()
            writer = csv.writer(stream)
            if before is None:
                stream.write('\ufeff')
                writer.writerow(['日期', '分钟（本机时区）', '网络名称', '网络类型', '下载 (bytes)', '上传 (bytes)', '合计 (bytes)'])
            for row in rows:
                for net in row['networks']:
                    writer.writerow([row['day'], row['label'], csv_safe(net['name']), labels[net['kind']],
                                     net['down'], net['up'], net['down'] + net['up']])
            if stream.tell():
                yield stream.getvalue().encode('utf-8')
            if len(rows) < batch_size:
                return
            before = rows[-1]['stamp']

    def minute_csv(self):
        return b''.join(self.minute_chunks())

    def tray(self):
        with self.lock:
            today = datetime.now().astimezone().date().isoformat()
            row = self.db.execute('SELECT down,up FROM daily WHERE day=?', (today,)).fetchone()
            return self._state(today, row)

    def _state(self, today, row):
        stale = self.last_time is not None and (
            time.monotonic() - self.last_time > 10 or
            (self.last_wall is not None and abs(time.time() - self.last_wall) > 10))
        return dict(today=today, days=[dict(day=today, down=row[0], up=row[1])] if row else [],
                    points=[self.points[-1]] if self.points and not stale else [],
                    updated=self.updated, error=self.error or ('采样已延迟，等待恢复。' if stale else None),
                    revision=self.revision)

    def overview(self):
        with self.lock:
            today = datetime.now().astimezone().date().isoformat()
            row = self.db.execute('SELECT down,up FROM daily WHERE day=?', (today,)).fetchone()
            result = self._state(today, row)
            if len(self.points) > 1 and result['points']:
                result['points'].insert(0, self.points[-2])
            result.update(self._profiles())
            result['minutes'] = self.minute_rows()
            result['today_samples'] = self.db.execute(
                'SELECT COALESCE(SUM(samples),0) FROM minutes WHERE day=?', (today,)).fetchone()[0]
            result['has_usage'] = bool(row and sum(row)) or bool(self.db.execute(
                'SELECT 1 FROM daily WHERE down>0 OR up>0 LIMIT 1').fetchone())
            return result

    def _profiles(self):
        profiles = [dict(zip(('id', 'name', 'kind'), row)) for row in self.db.execute(
            'SELECT id,name,kind FROM networks WHERE id NOT IN (?,?)', ('unknown', 'switch'))]
        ids = {p['id'] for p in self.networks.values()}
        active = [p for p in profiles if p['id'] in ids]
        if 'unknown' in ids:
            active.append({'id': 'unknown', 'name': '无法识别的网络', 'kind': 'unknown'})
        results = [json.loads(row[0]) for row in self.db.execute(
            'SELECT result FROM speed_tests WHERE id IN (SELECT MAX(id) FROM speed_tests GROUP BY network_id)')]
        return dict(network_profiles=profiles, active_networks=active, speed_results=results)

    def run(self):
        while not self.stop.is_set():
            try:
                self.sample()
            except Exception as exc:
                with self.lock:
                    if isinstance(exc, sqlite3.Error):
                        self.error = '本次记录写入失败，请检查可用空间。'
                    else:
                        self.error = '读取网卡失败，请检查本地采集程序。'
                    # Keep the last committed baseline. A recovered sample can
                    # still account for monotonic interface counters.
                    self.network_generation += 1
            self.stop.wait(2)

    def snapshot(self):
        with self.lock:
            rows = [{'day': d, 'down': r, 'up': t} for d, r, t in self.db.execute('SELECT day, down, up FROM daily ORDER BY day DESC')]
            today = datetime.now().astimezone().date().isoformat()
            today_samples = self.db.execute('SELECT COALESCE(SUM(samples),0) FROM minutes WHERE day=?', (today,)).fetchone()[0]
            first = self.db.execute('SELECT MIN(stamp) FROM minutes').fetchone()[0]
            for row in rows:
                row['networks'] = self.network_breakdown(day=row['day'], total=row)
            return dict(days=rows, today=today, today_samples=today_samples,
                        interfaces=self.interfaces, points=list(self.points), minutes=self.minute_rows(),
                        minute_started=first, started=self.started, error=self.error,
                        updated=self.updated, **self._profiles())


def handler_for(meter):
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.headers.get('Host') not in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}') or self.headers.get('Content-Type') != 'application/json':
                self.send_error(403)
                return
            if self.path not in ('/api/network', '/api/speed/start', '/api/speed/cancel'):
                self.send_error(404)
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                if not 0 < length <= 4096:
                    raise ValueError()
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError()
                if self.path == '/api/network':
                    meter.set_network(payload['id'], payload['name'], payload['kind'])
                elif self.path == '/api/speed/start':
                    if payload.get('consent') is not True:
                        raise ValueError('需要确认测速用量')
                    meter.speedcheck.start(payload['id'])
                else:
                    meter.speedcheck.cancel()
            except (ValueError, KeyError, TypeError):
                self.send_error(400)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(b'{"ok":true}')

        def do_GET(self):
            if self.headers.get('Host') not in (f'127.0.0.1:{self.server.server_port}', f'localhost:{self.server.server_port}'):
                self.send_error(403)
                return
            parsed = urlparse(self.path)
            path = parsed.path
            if path in ('/api/stats', '/api/overview', '/api/tray'):
                read = {'/api/stats': meter.snapshot, '/api/overview': meter.overview, '/api/tray': meter.tray}
                snapshot = read[path]()
                if path != '/api/tray':
                    snapshot['speed_check'] = meter.speedcheck.snapshot()
                body = json.dumps(snapshot, ensure_ascii=False).encode()
                mime = 'application/json; charset=utf-8'
            elif path == '/api/device':
                if (self.headers.get('X-Flow-Ledger') != 'device' or
                        self.headers.get('Sec-Fetch-Site', 'same-origin') not in ('same-origin', 'none')):
                    self.send_error(403)
                    return
                try:
                    body = json.dumps(meter.device.snapshot(), ensure_ascii=False, allow_nan=False).encode()
                except (OSError, ValueError, subprocess.SubprocessError):
                    self.send_error(503, 'Device sample unavailable')
                    return
                mime = 'application/json; charset=utf-8'
            elif path in ('/api/ledger', '/export-ledger.csv'):
                params = parse_qs(parsed.query)
                month = params.get('month', [datetime.now().astimezone().strftime('%Y-%m')])[0]
                network = params.get('network', ['all'])[0]
                try:
                    scope = path == '/export-ledger.csv' or params.get('scope') == ['month']
                    result = meter.ledger(month, network, month_scope=scope)
                except ValueError:
                    self.send_error(400)
                    return
                if path == '/export-ledger.csv':
                    body = ledger_csv(result)
                    mime = 'text/csv; charset=utf-8'
                else:
                    body = json.dumps(result, ensure_ascii=False).encode()
                    mime = 'application/json; charset=utf-8'
            elif path == '/api/history':
                day = parse_qs(parsed.query).get('day', [''])[0]
                try:
                    valid_day(day)
                    result = meter.history(day, parse_qs(parsed.query).get('network', ['all'])[0])
                except ValueError:
                    self.send_error(400)
                    return
                body = json.dumps(result, ensure_ascii=False).encode()
                mime = 'application/json; charset=utf-8'
            elif path == '/export-minutes.csv':
                self.stream_minutes()
                return
            elif path == '/export.csv':
                stream = io.StringIO()
                writer = csv.writer(stream)
                writer.writerow(['日期', '网络名称', '网络类型', '下载 (bytes)', '上传 (bytes)', '合计 (bytes)'])
                for row in meter.snapshot()['days']:
                    for net in row['networks']:
                        writer.writerow([row['day'],csv_safe(net['name']),{'wifi':'普通 Wi-Fi','hotspot':'手机热点','other':'其他网络','unknown':'未分类'}[net['kind']],net['down'],net['up'],net['down']+net['up']])
                body = stream.getvalue().encode('utf-8-sig')
                mime = 'text/csv; charset=utf-8'
            elif path in ('/', '/app.css', '/app.js', '/speed.js', '/device.css', '/device.js'):
                name = 'index.html' if path == '/' else path[1:]
                page = ROOT / name
                if not page.exists():
                    page = ROOT.parent / 'ui' / name
                body = page.read_bytes()
                mime = {'.html': 'text/html', '.css': 'text/css',
                        '.js': 'text/javascript'}[page.suffix] + '; charset=utf-8'
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', mime)
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "base-uri 'none'; object-src 'none'; frame-ancestors 'none'; form-action 'self'")
            self.send_header('X-Frame-Options', 'DENY')
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Length', str(len(body)))
            if path in ('/export.csv', '/export-minutes.csv', '/export-ledger.csv'):
                self.send_header('Content-Disposition', 'attachment; filename="network-usage.csv"')
            self.end_headers()
            self.wfile.write(body)

        def stream_minutes(self):
            if not meter._export_lock.acquire(blocking=False):
                self.send_error(409, 'Export already in progress')
                return
            try:
                self.protocol_version = 'HTTP/1.1'
                self.close_connection = True
                self.send_response(200)
                self.send_header('Cache-Control', 'no-store')
                self.send_header('Content-Type', 'text/csv; charset=utf-8')
                self.send_header('Content-Disposition', 'attachment; filename="network-minutes.csv"')
                self.send_header('Connection', 'close')
                self.send_header('Transfer-Encoding', 'chunked')
                self.end_headers()
                self.connection.settimeout(20)
                for chunk in meter.minute_chunks():
                    self.wfile.write(b'%x\r\n' % len(chunk) + chunk + b'\r\n')
                self.wfile.write(b'0\r\n\r\n')
            except (OSError, sqlite3.Error):
                # Truncated chunked responses fail the download instead of saving
                # what looks like a complete file.
                self.close_connection = True
            finally:
                meter._export_lock.release()

        def log_message(self, *_):
            pass
    return Handler


def main(args, data):
    meter = Meter(data / 'usage.sqlite3', parent_pid=args.parent_pid)
    try:
        server = LocalHTTPServer(('127.0.0.1', args.port), handler_for(meter))
    except OSError:
        print(f'端口 {args.port} 已被占用。如果工具已运行，请打开 http://127.0.0.1:{args.port}；否则使用 --port 更换端口。')
        return
    args.port = server.server_port
    worker = threading.Thread(target=meter.run, daemon=True)
    worker.start()
    if args.parent_pid:
        def watch_parent():
            while not meter.stop.wait(1):
                if not parent_alive(args.parent_pid):
                    meter.speedcheck.cancel()
                    server.shutdown()
                    return
        threading.Thread(target=watch_parent, daemon=True).start()
    print(f'流量手账已启动：http://127.0.0.1:{args.port}，按 Ctrl+C 停止记录。', flush=True)
    if args.open:
        import webbrowser
        webbrowser.open(f'http://127.0.0.1:{args.port}')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        meter.stop.set()
        meter.speedcheck.cancel()
        if meter.speedcheck.worker:
            meter.speedcheck.worker.join(timeout=12)
        worker.join(timeout=7)
        server.server_close()
        meter.db.close()


if __name__ == '__main__':
    main(args, data)
