"""Calendar history queries. Read-only: never invent missing usage or samples."""
import calendar
import csv
from datetime import date, datetime
import io
import re

STATUS_LABELS = {
    'recorded': '已记录', 'no_samples': '无有效采样', 'missing': '未记录',
    'before_recording': '开始记录之前', 'future': '尚未到来',
}


def valid_month(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}', value):
        raise ValueError('月份格式应为 YYYY-MM')
    year, month = map(int, value.split('-'))
    date(year, month, 1)
    return year, month


def valid_day(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise ValueError('日期格式应为 YYYY-MM-DD')
    return date.fromisoformat(value)


def validate_network(db, network):
    if not isinstance(network, str) or len(network) > 200:
        raise ValueError('网络筛选无效')
    if network not in ('all', 'legacy') and not db.execute(
            'SELECT 1 FROM networks WHERE id=?', (network,)).fetchone():
        raise ValueError('网络不存在')


def csv_safe(value):
    """Prevent spreadsheet formulas in editable network labels."""
    text = str(value)
    if text.startswith(('\t', '\r', '\n')) or text.lstrip().startswith(('=', '+', '-', '@')):
        return "'" + text
    return text


def _networks(db, start, end):
    grouped = {}
    for day, key, name, kind, down, up in db.execute('''
            SELECT u.day,u.network_id,COALESCE(n.name,'未分类'),
                   COALESCE(n.kind,'unknown'),u.down,u.up
            FROM (SELECT day,network_id,SUM(down) AS down,SUM(up) AS up
                  FROM network_usage WHERE day>=? AND day<=? GROUP BY day,network_id) u
            LEFT JOIN networks n ON n.id=u.network_id
            ORDER BY u.day,u.down+u.up DESC,u.network_id''', (start, end)):
        grouped.setdefault(day, []).append(dict(id=key, name=name, kind=kind, down=down, up=up))
    return grouped


def has_legacy_usage(db):
    return db.execute('''SELECT 1 FROM daily d LEFT JOIN
        (SELECT day,SUM(down) down,SUM(up) up FROM network_usage GROUP BY day) n
        ON n.day=d.day WHERE d.down>COALESCE(n.down,0) OR d.up>COALESCE(n.up,0) LIMIT 1''').fetchone() is not None


def history_meta(db, today, legacy=None):
    earliest, latest, count = db.execute(
        'SELECT (SELECT MIN(day) FROM daily), (SELECT MAX(day) FROM daily), '
        '(SELECT COUNT(*) FROM daily)').fetchone()
    months = []
    if earliest:
        first = valid_day(earliest)
        last = max(today, valid_day(latest))
        current = last.year * 12 + last.month - 1
        stop = first.year * 12 + first.month - 1
        while current >= stop:
            year, index = divmod(current, 12)
            months.append(f'{year:04d}-{index+1:02d}')
            current -= 1
    profiles = [dict(zip(('id', 'name', 'kind'), row)) for row in db.execute(
        'SELECT id,name,kind FROM networks ORDER BY name,id')]
    if legacy is None:
        legacy = has_legacy_usage(db)
    if legacy:
        profiles.append(dict(id='legacy', name='升级前的记录', kind='unknown'))
    return dict(earliest_day=earliest, latest_day=latest, months=months,
                networks=profiles, recorded_days=count)


def build_ledger(db, month, network='all', today=None, legacy=None, month_scope=False):
    """Return one whole calendar month with explicit observation states.

    ``samples`` and ``seconds`` describe device sampling coverage, not a
    network's connection duration. An absent network record is not measured 0.
    """
    today = today or datetime.now().astimezone().date()
    year, number = valid_month(month)
    validate_network(db, network)
    last = calendar.monthrange(year, number)[1]
    start, end = f'{month}-01', f'{month}-{last:02d}'
    daily = {row[0]: row[1:] for row in db.execute(
        'SELECT day,down,up FROM daily WHERE day>=? AND day<=?', (start, end))}
    coverage = {row[0]: row[1:] for row in db.execute('''SELECT day,SUM(samples),COUNT(*),
        SUM(seconds),MAX(gap) FROM minutes WHERE day>=? AND day<=? GROUP BY day''', (start, end))}
    grouped = _networks(db, start, end)
    # The app only needs this month's residuals. Preserve the selected filter
    # while navigating empty months, and the old global API for other clients.
    if month_scope:
        legacy = network == 'legacy' or any(
            down > sum(n['down'] for n in grouped.get(day, ())) or
            up > sum(n['up'] for n in grouped.get(day, ()))
            for day, (down, up) in daily.items())
    meta = history_meta(db, today, legacy)
    rows = []
    totals = dict(down=0, up=0, total=0, recorded_days=0, missing_days=0, no_sample_days=0)
    for number_day in range(1, last + 1):
        day = f'{month}-{number_day:02d}'
        samples, minutes, seconds, gap = coverage.get(day, (0, 0, 0, 0))
        nets = list(grouped.get(day, []))
        raw = daily.get(day)
        if raw:
            residual = (max(0, raw[0] - sum(n['down'] for n in nets)),
                        max(0, raw[1] - sum(n['up'] for n in nets)))
            if any(residual):
                nets.append(dict(id='legacy', name='升级前的记录', kind='unknown',
                                 down=residual[0], up=residual[1]))
        selected = nets if network == 'all' else [n for n in nets if n['id'] == network]
        if network == 'all':
            down, up = raw if raw else (None, None)
            observed = raw is not None and (samples > 0 or any(raw))
        else:
            down = sum(n['down'] for n in selected) if selected else None
            up = sum(n['up'] for n in selected) if selected else None
            observed = bool(selected) and (samples > 0 or bool(down or up))
        if day > today.isoformat():
            status = 'future'
        elif not meta['earliest_day'] or day < meta['earliest_day']:
            status = 'before_recording'
        elif raw is None:
            status = 'missing'
        elif observed:
            status = 'recorded'
        else:
            status = 'no_samples'
        if status != 'recorded':
            down = up = None
        total = down + up if down is not None else None
        row = dict(day=day, status=status, down=down, up=up, total=total,
                   samples=samples, minutes=minutes, seconds=seconds, gap=gap,
                   networks=selected, summary_only=status == 'recorded' and samples == 0)
        rows.append(row)
        if status == 'recorded':
            totals['down'] += down
            totals['up'] += up
            totals['recorded_days'] += 1
        elif status == 'missing':
            totals['missing_days'] += 1
        elif status == 'no_samples':
            totals['no_sample_days'] += 1
    totals['total'] = totals['down'] + totals['up']
    return dict(month=month, network=network, today=today.isoformat(), meta=meta,
                totals=totals, days=rows, sample_scope='device')


def ledger_csv(ledger):
    stream = io.StringIO()
    writer = csv.writer(stream)
    writer.writerow(['日期', '记录状态', '网络筛选', '下载 (bytes)', '上传 (bytes)',
                     '合计 (bytes)', '设备采样次数', '有记录分钟数', '仅日汇总'])
    network = ledger['network']
    name = '全部网络' if network == 'all' else next(
        (p['name'] for p in ledger['meta']['networks'] if p['id'] == network), network)
    for row in ledger['days']:
        writer.writerow([row['day'], STATUS_LABELS[row['status']], csv_safe(name),
                         row['down'], row['up'], row['total'], row['samples'],
                         row['minutes'], '是' if row['summary_only'] else '否'])
    return stream.getvalue().encode('utf-8-sig')
