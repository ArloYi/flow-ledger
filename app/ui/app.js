'use strict';
const $ = id => document.getElementById(id);
const kinds = {
  wifi: '普通 Wi-Fi',
  hotspot: '手机热点',
  other: '其他网络',
  unknown: '未分类'
};
const statusNames = {
  recorded: '已记录',
  missing: '未记录',
  no_samples: '无有效记录',
  before_recording: '尚未开始记录',
  future: '尚未到来'
};
let state = null, ledger = null, view = 'overview', selectedDay = null, monthRequest = 0,
    detailRequest = 0, editId = null, netSignature = '', networkFilter = 'all';
const localDate = (d = new Date()) => [String(d.getFullYear()).padStart(4, '0'), String(d.getMonth() + 1).padStart(2, '0'),
                                       String(d.getDate()).padStart(2, '0')]
                                          .join('-');
$('month').value = localDate().slice(0, 7);
function fmt(n) {
  if (n === null || n === undefined) return '—';
  let i = 0;
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  while (n >= 1000 && i < 4) {
    n /= 1000;
    i++
  }
  return n.toLocaleString('zh-CN', {maximumFractionDigits: i ? 2 : 0}) + ' ' + units[i]
}
function big(id, n, rate = false) {
  const text = fmt(n), parts = text.split(' '), el = $(id);
  el.replaceChildren(document.createTextNode(parts[0]));
  if (parts[1]) {
    let small = document.createElement('small');
    small.textContent = parts[1] + (rate ? '/s' : '');
    el.append(small)
  }
}
function esc(s) {
  return String(s).replace(
      /[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', '\'': '&#39;'}[c]))
}
const errors = {};
function error(text, scope = 'history') {
  errors[scope] = text;
  const message = Object.values(errors).filter(Boolean).join(' ');
  $('error').hidden = !message;
  $('error').textContent = message
}
async function get(url) {
  const r = await fetch(url, {signal: AbortSignal.timeout(8000)});
  if (!r.ok) throw Error('读取失败');
  return r.json()
}
function show(name) {
  view = name;
  window.scrollTo(0, 0);
  for (const n of ['overview', 'history', 'networks', 'device']) $(n).hidden = n !== name;
  document.querySelectorAll('[data-view]')
      .forEach(b => b.setAttribute('aria-current', b.dataset.view === name ? 'page' : 'false'));
  if (name === 'history') loadMonth();
  else { monthRequest++; detailRequest++; error(''); }
  if (name === 'networks') renderNetworks();
  syncPage();
}
document.querySelectorAll('[data-view]').forEach(b => b.onclick = () => show(b.dataset.view));
$('to-history').onclick = () => show('history');
$('manage-current').onclick = $('welcome-networks').onclick = () => show('networks');
function lineChart(el, rows, labels) {
  const width = el.clientWidth || 800, height = el.clientHeight || 180;
  const left = width < 500 ? 61 : 72, right = width - 7, top = 12, bottom = height - 28;
  // Very small transfers still need a visible trend. Keep byte ticks integral.
  const peak = Math.max(0, ...rows.flatMap(r => r ? [r.down, r.up] : [0])) || 1000;
  const step = 10 ** Math.floor(Math.log10(peak));
  const ceiling = [1, 1.2, 1.6, 2, 2.4, 3, 4, 5, 6, 8, 10].find(n => n * step >= peak) * step;
  const max = Math.ceil(ceiling / 4) * 4;
  const x = i => left + (right - left) * i / Math.max(1, rows.length - 1);
  const y = v => bottom - v / max * (bottom - top);
  const count = height >= 170 ? 4 : 2;
  let html = '';
  for (let i = 0; i <= count; i++) {
    const v = max * (1 - i / count), yy = y(v);
    html += '<line class="grid" x1="' + left + '" y1="' + yy + '" x2="' + right + '" y2="' + yy +
            '"/><text x="0" y="' + (yy + 4) + '">' + esc(fmt(v)) + '</text>';
  }
  for (const key of ['down', 'up']) {
    const color = key === 'down' ? 'var(--green)' : 'var(--orange)';
    const gradient = el.id + '-' + key;
    html += '<defs><linearGradient id="' + gradient + '" x2="0" y2="1">' +
      '<stop stop-color="' + color + '" stop-opacity=".15"/><stop offset="1" stop-color="' + color +
      '" stop-opacity=".012"/></linearGradient></defs>';
    const groups = [];
    let group;
    rows.forEach((r, i) => {
      if (!r || !Number.isFinite(r[key])) { group = null; return; }
      if (!group || r.gap) { group = []; groups.push(group); }
      group.push([x(i), y(r[key])]);
    });
    for (const points of groups) {
      const last = points.at(-1);
      if (points.length > 1) {
        const line = 'M' + points.map(p => p.join(' ')).join('L');
        html += '<path d="' + line + 'L' + last[0] + ' ' + bottom + 'L' + points[0][0] + ' ' + bottom +
          'Z" fill="url(#' + gradient + ')"/><path class="series" d="' + line + '" stroke="' +
          color + '"' + (key === 'up' ? ' stroke-dasharray="5 5"' : '') + '/>';
      }
      const markers = rows.length <= 31 ? points : [last];
      for (const [cx, cy] of markers) {
        const radius = rows.length <= 31 && points.length > 1 ? 3 : 4;
        html += '<circle cx="' + cx + '" cy="' + cy + '" r="' + radius +
          '" fill="' + color + '" stroke="white" stroke-width="1.4"/>';
      }
    }
  }
  const intervals = width >= 620 ? 6 : width >= 400 ? 4 : 2;
  for (let i = 0; i <= intervals; i++) {
    const j = Math.round(i / intervals * (rows.length - 1));
    const anchor = i === 0 ? 'start' : i === intervals ? 'end' : 'middle';
    html += '<text x="' + x(j) + '" y="' + (height - 4) + '" text-anchor="' + anchor + '">' +
            esc(labels[j]) + '</text>';
  }
  el.innerHTML = '<svg aria-hidden="true" viewBox="0 0 ' + width + ' ' + height + '">' + html + '</svg>';
  enableInspection(el, rows, labels, left, right, width);
}

// The hit area spans each entire time slot. Empty slots stay explicitly empty.
function enableInspection(el, rows, labels, left, right, width) {
  const monthly = el.id === 'month-chart';
  const rule = document.createElement('i');
  const tip = document.createElement('span');
  rule.className = 'inspect-rule';
  tip.className = 'inspect-tip';
  rule.hidden = tip.hidden = true;
  el.append(rule, tip);
  el.tabIndex = 0;
  el.setAttribute('role', 'slider');
  el.setAttribute('aria-label', monthly ? '每日用量，按回车查看明细' : '每分钟用量，按左右键查看');
  el.setAttribute('aria-valuemin', '1');
  el.setAttribute('aria-valuemax', String(rows.length));
  const end = rows.length - 1;
  let index = monthly ? Math.max(0, rows.findLastIndex(r => r.status === 'recorded')) : end;
  function inspect(i, showTip = true) {
    index = Math.min(end, Math.max(0, i));
    const row = rows[index];
    const percent = (left + index * (right - left) / end) / width * 100;
    const label = monthly ? row.day : labels[index];
    const value = row && row.down !== null ?
      '下载 ' + fmt(row.down) + ' · 上传 ' + fmt(row.up) + (row.gap ? ' · 有间断' : '') :
      statusNames[row?.status] || '没有采样';
    el.setAttribute('aria-valuenow', String(index + 1));
    el.setAttribute('aria-valuetext', label + ' ' + value);
    if (!showTip) return;
    const title = document.createElement('b');
    title.textContent = label;
    tip.replaceChildren(title, value);
    rule.style.left = tip.style.left = percent + '%';
    tip.classList.toggle('flip', percent > 55);
    rule.hidden = tip.hidden = false;
    el.dataset.inspection = String(index);
  }
  function dismiss() {
    rule.hidden = tip.hidden = true;
    delete el.dataset.inspection;
  }
  function pointer(event) {
    const rect = el.getBoundingClientRect();
    const x = width * (event.clientX - rect.left) / rect.width;
    inspect(Math.round((x - left) / (right - left) * end));
  }
  function openDay() {
    if (!monthly || !ledger || rows[index].status === 'future') return;
    selectDay(rows[index].day);
    document.querySelector('#days tr.selected')?.scrollIntoView({block: 'nearest'});
    $('day-detail').scrollIntoView({block: 'nearest'});
  }
  el.onpointermove = pointer;
  el.onpointerleave = el.onblur = dismiss;
  el.onclick = event => {
    pointer(event);
    openDay();
  };
  el.onfocus = () => inspect(index);
  el.onkeydown = event => {
    const keys = {ArrowLeft: index - 1, ArrowRight: index + 1, ArrowUp: index + 1,
                  ArrowDown: index - 1, Home: 0, End: end};
    if (Object.hasOwn(keys, event.key)) inspect(keys[event.key]);
    else if (event.key === 'Escape') dismiss();
    else if (event.key === 'Enter') openDay();
    else return;
    event.preventDefault();
  };
  inspect(Number(el.dataset.inspection ?? index), el.dataset.inspection !== undefined);
}

async function loadMonth() {
  const token = ++monthRequest, month = $('month').value;
  detailRequest++;
  const valid = /^\d{4}-(0[1-9]|1[0-2])$/.test(month) && month.slice(0, 4) !== '0000';
  if (!valid) {
    $('month').value = ledger?.month || localDate().slice(0, 7);
    error('请选择有效月份，例如 2026-03。');
    return;
  }
  window.scrollTo(0, 0);
  $('month-label').textContent = '读取 ' + month + '…';
  $('days').replaceChildren();
  for (const id of ['month-total', 'month-down', 'month-up', 'day-count']) $(id).textContent = '—';
  delete $('month-chart').dataset.inspection;
  $('month-chart').replaceChildren();
  $('month-chart').hidden = true;
  $('month-sheet').hidden = true;
  $('daily-section').hidden = true;
  $('coverage-text').textContent = '';
  $('coverage-ticks').replaceChildren();
  $('month-empty').hidden = true;
  $('detail-title').textContent = '正在读取…';
  $('detail-status').textContent = '';
  $('detail-total').textContent = '—';
  $('detail-networks').replaceChildren();
  $('minutes-toggle').hidden = true;
  $('minute-content').hidden = true;
  ledger = null;
  $('export').setAttribute('aria-disabled', 'true');
  try {
    const data =
        await get('/api/ledger?' + new URLSearchParams({month, network: networkFilter, scope: 'month'}));
    if (token !== monthRequest) return;
    ledger = data;
    error('');
    renderLedger();
  } catch (e) {
    if (token === monthRequest) {
      error('没有读到这个月的记录，请重试。已保存的记录不会改变。');
      $('month-label').textContent = '读取失败';
    }
  }
}
function changeMonth(n) {
  const value = $('month').value;
  if (!value) return;
  const d = new Date(value + '-15T12:00:00');
  if (!Number.isFinite(d.getTime())) { loadMonth(); return; }
  d.setMonth(d.getMonth() + n);
  if (d.getFullYear() < 1 || d.getFullYear() > 9999) return;
  $('month').value = localDate(d).slice(0, 7);
  selectedDay = null;
  loadMonth()
}
$('prev-month').onclick = () => changeMonth(-1);
$('next-month').onclick = () => changeMonth(1);
$('this-month').onclick = () => {
  $('month').value = localDate().slice(0, 7);
  selectedDay = null;
  loadMonth()
};
$('month').onchange = () => {
  selectedDay = null;
  loadMonth()
};
$('jump-month').onchange = e => {
  if (e.target.value) {
    $('month').value = e.target.value;
    selectedDay = null;
    loadMonth()
  }
};
$('network-filter').onchange = e => {
  networkFilter = e.target.value;
  loadMonth()
};
$('export').onclick = e => {
  if (!ledger || $('export').getAttribute('aria-disabled') === 'true') e.preventDefault()
};
function drawMonth() {
  lineChart($('month-chart'), ledger.days, ledger.days.map(r => r.day.slice(8) + '日'));
}
function renderLedger() {
  const d = ledger, m = d.meta;
  $('month-label').textContent = d.month.replace('-', ' 年 ') + ' 月 · 已记录用量';
  const has = d.days.some(r => r.down !== null);
  big('month-total', has ? d.totals.total : null);
  big('month-down', has ? d.totals.down : null);
  big('month-up', has ? d.totals.up : null);
  $('history-range').textContent = m.earliest_day ?
      '已保存 ' + m.earliest_day + ' 至 ' + m.latest_day + ' · 不自动删除旧月份' :
      '还没有历史记录 · 运行后开始记账';
  $('export').href =
      '/export-ledger.csv?' + new URLSearchParams({month: d.month, network: networkFilter});
  $('export').setAttribute('aria-disabled', 'false');
  const reference = new Date(d.today + 'T12:00:00');
  const relative = ['本月', '上月', '上上月'];
  // Let a new user choose an earlier month even before recording started.
  const months = new Set(m.months);
  for (let i = 0; i < relative.length; i++) {
    const date = new Date(reference.getFullYear(), reference.getMonth() - i, 1);
    months.add(localDate(date).slice(0, 7));
  }
  const options = Array.from(months).sort().reverse().map(month => {
    const [year, number] = month.split('-').map(Number);
    const distance = 12 * (reference.getFullYear() - year) + reference.getMonth() + 1 - number;
    const title = relative[distance] || (month === m.earliest_day?.slice(0, 7) ? '最早记录' : '');
    return new Option((title ? title + ' · ' : '') + month.replace('-', ' 年 ') + ' 月', month);
  });
  $('jump-month').replaceChildren(new Option('月份导航', ''), ...options);
  $('network-filter')
      .replaceChildren(
          new Option('全部网络', 'all'),
          ...m.networks.map(n => new Option(n.name + ' · ' + (kinds[n.kind] || '未分类'), n.id)));
  $('network-filter').value = networkFilter;
  $('month-chart').hidden = !has;
  $('month-sheet').hidden = !has;
  if (has) drawMonth();
  $('daily-section').hidden = !has && d.days.every(r => r.status === 'before_recording' || r.status === 'future');
  $('coverage-text').textContent = '本月 ' + d.totals.recorded_days + ' 天有用量记录 · ' +
      d.totals.missing_days + ' 天未记录 · ' + d.totals.no_sample_days + ' 天无有效记录';
  $('coverage-ticks').innerHTML = d.days
                                      .map(
                                          r => `<i class="${
                                              r.status === 'recorded'   ? 'yes' :
                                                  r.status === 'future' ? 'future' :
                                                                          ''}"></i>`)
                                      .join('');
  $('day-count').textContent = '已记录 ' + d.totals.recorded_days + ' 天';
  $('month-empty').hidden = has;
  $('empty-reason').textContent = m.earliest_day ?
      (d.month < m.earliest_day.slice(0, 7) ?
           '记录从 ' + m.earliest_day + ' 开始，此前的用量无法补算。' :
           '当前月份或网络没有有效记录，可切换月份或选择全部网络。') :
      '采集开始后，历史会按月份保存在这里。';
  $('first-month').hidden = !m.earliest_day;
  $('first-month').onclick = () => {
    $('month').value = m.earliest_day.slice(0, 7);
    networkFilter = 'all';
    selectedDay = null;
    loadMonth()
  };
  $('days').replaceChildren();
  [...d.days].reverse().filter(r => r.status !== 'future').forEach(r => {
    const tr = document.createElement('tr');
    tr.dataset.day = r.day;
    const td = document.createElement('td'), b = document.createElement('button');
    b.textContent = r.day.slice(5).replace('-', '月') + '日';
    b.setAttribute('aria-label', '查看 ' + r.day + ' 明细');
    tr.onclick = () => selectDay(r.day);
    td.append(b);
    const s = document.createElement('small');
    s.textContent = r.status === 'recorded' ? (r.summary_only        ? '仅日汇总' :
                                                   r.gap             ? '含记录间断' :
                                                   r.seconds < 82800 ? '部分时段已记录' :
                                                                       '已记录') :
                                              statusNames[r.status];
    td.append(s);
    tr.append(td);
    for (const key of ['down', 'up', 'total']) {
      const cell = document.createElement('td');
      cell.textContent = fmt(r[key]);
      tr.append(cell)
    }
    $('days').append(tr)
  });
  $('day-scroll').scrollTop = 0;
  const next = d.days.find(r => r.day === selectedDay) ||
      [...d.days].reverse().find(r => r.status === 'recorded') ||
      d.days.find(r => r.status !== 'future');
  if (next)
    selectDay(next.day);
  else {
    $('detail-title').textContent = '尚未到来的月份';
    $('detail-total').textContent = '—';
    $('detail-status').textContent = '没有记录';
    $('detail-networks').replaceChildren();
    $('minutes-toggle').hidden = true;
    $('minute-content').hidden = true;
  }
}
function selectDay(day) {
  detailRequest++;
  selectedDay = day;
  const r = ledger.days.find(r => r.day === day);
  $('detail-title').textContent = day.replace('-', ' 年 ').replace('-', ' 月 ') + ' 日';
  $('detail-status').textContent = r.status === 'recorded' ?
      (r.summary_only ? '只有日汇总，未保存分钟明细' :
           r.gap      ? '包含休眠或采样间断' :
                        '仅统计工具运行期间') :
      statusNames[r.status];
  $('detail-total').textContent = fmt(r.total);
  document.querySelectorAll('#days tr')
      .forEach(tr => tr.classList.toggle('selected', tr.dataset.day === day));
  const holder = $('detail-networks');
  holder.replaceChildren();
  if (r.networks.length) {
    const list = document.createElement('ul');
    r.networks.forEach(n => {
      const li = document.createElement('li'), name = document.createElement('span'),
            sub = document.createElement('div');
      name.className = 'network-name';
      name.textContent = n.name + ' · ' + (kinds[n.kind] || '未分类');
      sub.className = 'split';
      sub.innerHTML = `<span class="down">↓ ${fmt(n.down)}</span><span class="up">↑ ${fmt(n.up)}</span>`;
      li.append(name, sub);
      list.append(li)
    });
    holder.append(list)
  } else {
    const p = document.createElement('p');
    p.className = 'caption';
    p.textContent =
        r.status === 'recorded' ? '没有可归属的网络明细。' : '这一天没有有效记录，不能当作零用量。';
    holder.append(p)
  }
  $('minutes-toggle').hidden = !(r.samples > 0 && r.status === 'recorded' && !r.summary_only);
  $('minutes-toggle').textContent = '展开分钟记录 ↓';
  $('minutes-toggle').setAttribute('aria-expanded', 'false');
  $('minute-content').hidden = true;
}
$('minutes-toggle').onclick = async () => {
  const open = $('minute-content').hidden;
  if (!open) {
    $('minute-content').hidden = true;
    $('minutes-toggle').textContent = '展开分钟记录 ↓';
    $('minutes-toggle').setAttribute('aria-expanded', 'false');
    return
  }
  const token = ++detailRequest, day = selectedDay, network = ledger.network;
  $('minute-content').hidden = false;
  $('minute-content').textContent = '读取分钟明细…';
  $('minutes-toggle').setAttribute('aria-expanded', 'true');
  $('minutes-toggle').textContent = '收起分钟记录 ↑';
  try {
    const d = await get('/api/history?' + new URLSearchParams({day, network}));
    if (token !== detailRequest) return;
    const rows = d.minutes;
    $('minute-content').innerHTML = `<p class="caption">${
        rows.length} 分钟有记录 · 未采满的分钟标为“部分”</p><div class="tablewrap minute-table"><table><thead><tr><th>时间</th><th>下载</th><th>上传</th></tr></thead><tbody>${
        rows.map(
                r => `<tr><td>${esc(r.label)}${
                    r.gap              ? ' · 间断' :
                        r.seconds < 50 ? ' · 部分' :
                                         ''}</td><td>${fmt(r.down)}</td><td>${fmt(r.up)}</td></tr>`)
            .join('')}</tbody></table></div>`;
  } catch {
    if (token === detailRequest) $('minute-content').textContent = '分钟明细读取失败，请收起后重试。'
  }
};
function renderNetworks() {
  if (!state) return;
  const active = state.active_networks || [];
  $('network-list').replaceChildren();
  if (!state.network_profiles?.length) {
    $('network-list').innerHTML =
        '<div class="empty"><strong>等待识别第一个网络</strong><p>无法识别时仍记录总用量，暂存为未分类。无需填写 IP 或路由器地址。</p></div>';
    return
  }
  const connected = new Set(active.map(n => n.id));
  const profiles = [...state.network_profiles].sort((a, b) =>
    Number(connected.has(b.id)) - Number(connected.has(a.id)));
  for (const n of profiles) {
    const row = document.createElement('div');
    row.className = 'network-row';
    const content = document.createElement('div'), title = document.createElement('h2'),
          note = document.createElement('small'), btn = document.createElement('button');
    title.textContent = n.name;
    note.textContent = kinds[n.kind] || '未分类';
    const icon = document.createElement('div');
    icon.className = 'kind-icon ' + n.kind;
    icon.setAttribute('aria-hidden', 'true');
    const glyph = n.kind === 'wifi' ? '[data-view="networks"] .icon' : '.network-strip .icon';
    icon.append(document.querySelector(glyph).cloneNode(true));
    if (n.kind === 'hotspot') {
      icon.innerHTML = '<svg class="icon" viewBox="0 0 24 24"><rect x="6" y="2" width="12" height="20" rx="3"/><path d="M10 18h4"/></svg>';
    }
    btn.className = 'soft';
    btn.textContent = '编辑';
    btn.setAttribute('aria-label', '编辑 ' + n.name);
    btn.onclick = () => {
      editId = n.id;
      $('edit-name').value = n.name;
      $('edit-kind').value = n.kind;
      $('network-message').textContent = '';
      $('network-dialog').showModal()
    };
    content.append(title, note);
    row.append(icon, content);
    if (connected.has(n.id)) {
      const tag = document.createElement('span');
      tag.className = 'online';
      tag.textContent = '当前连接';
      row.append(tag);
    }
    row.append(btn);
    $('network-list').append(row)
  }
}
$('network-cancel').onclick = () => $('network-dialog').close();
$('network-form').onsubmit = async e => {
  e.preventDefault();
  const b = e.submitter;
  b.disabled = true;
  try {
    const r = await fetch('/api/network', {
      method: 'POST',
      headers: {'Content-Type': 'application/json'},
      body: JSON.stringify({id: editId, name: $('edit-name').value, kind: $('edit-kind').value})
    });
    if (!r.ok) throw Error();
    state = await get('/api/overview');
    netSignature = '';
    render();
    $('network-dialog').close();
  } catch {
    $('network-message').textContent = '没有保存成功，请重试。'
  } finally {
    b.disabled = false
  }
};
function updateStatus(data, disconnected = false) {
  const label = disconnected ? '本地服务未连接' : data.demo ? '样例模式' :
    data.error ? '采集异常' : data.updated ? '正在记录' : '等待首次采样';
  const status = $('status');
  if (status.textContent !== label) status.textContent = label;
  status.dataset.mode = disconnected || data.error ? 'error' : data.updated && !data.demo ? 'live' : 'idle';
  const time = Date.parse(data.updated);
  $('updated').textContent = Number.isFinite(time) ?
    '最近采样 ' + new Date(time).toLocaleTimeString('zh-CN', {hour12: false}) : '';
}

function drawTotal(today) {
  const down = today?.down || 0, up = today?.up || 0, total = down + up;
  big('today-total', today ? total : null);
  const split = $('today-split');
  if (today) {
    split.innerHTML = '<span class="down">下载 ' + fmt(down) + '</span><span class="up">上传 ' + fmt(up) + '</span>';
  } else split.textContent = '等待首次有效采样';
  const length = Math.PI * 90;
  for (const [id, value] of [['ratio-down', down], ['ratio-up', up]]) {
    const arc = total ? length * value / total : 0;
    const gap = Math.min(arc * .15, down && up ? 4 : 0);
    const circle = $(id);
    circle.setAttribute('stroke-dasharray', (arc - gap) + ' ' + (length - arc + gap));
    circle.setAttribute('stroke-dashoffset', (id === 'ratio-up' ? arc : 0) - gap / 2);
  }
}

function render() {
  const today = state.days.find(r => r.day === state.today),
        validToday = !!today && (today.down + today.up > 0 || state.today_samples > 0),
        last = state.points.length > 1 && !state.error ? state.points.at(-1) : null;
  $('demo').hidden = !state.demo;
  updateStatus(state);
  $('today-label').textContent = new Date(state.today + 'T12:00:00').toLocaleDateString('zh-CN',
    {year: 'numeric', month: 'long', day: 'numeric', weekday: 'long'});
  drawTotal(validToday ? today : null);
  $('welcome').hidden = validToday || state.has_usage;
  big('live-down', last?.down, true);
  big('live-up', last?.up, true);
  $('current-network').textContent =
      (state.active_networks || []).map(n => n.name + ' · ' + (kinds[n.kind] || '未分类')).join(' / ') ||
      '暂无可识别连接';
  if (view === 'overview') drawLiveChart();
  renderSpeed();
  const sig = JSON.stringify([state.network_profiles, state.active_networks]);
  if (sig !== netSignature) {
    netSignature = sig;
    renderNetworks()
  }
}

function drawLiveChart() {
  const mins = state.minutes || [];
  const end = Math.floor(Date.now() / 60000) * 60, map = new Map(mins.map(r => [r.stamp, r])),
        rows = Array.from({length: 60}, (_, i) => map.get(end - (59 - i) * 60) || null),
        labels = Array.from(
            {length: 60},
            (_, i) =>
                new Date((end - (59 - i) * 60) * 1000)
                    .toLocaleTimeString('zh-CN', {hour: '2-digit', minute: '2-digit', hour12: false}));
  lineChart($('live-chart'), rows, labels);
  const recorded = rows.filter(Boolean).length;
  $('live-note').textContent = recorded ?
    labels[0] + ' – ' + labels.at(-1) + (recorded < 60 ? ' · 空白时段未采样' : ' · 每分钟用量') :
    '采集开始后会显示曲线';
}

function renderSpeed() {
  const task = state.speed_check || {}, running = task.status === 'running';
  $('speed-cancel').hidden = !running;
  $('speed-open').disabled = running || !!state.error || state.active_networks?.length !== 1 ||
      state.active_networks?.[0]?.id === 'unknown';
  $('speed-open').hidden = running;
  const current = state.active_networks?.[0],
        result = state.speed_results?.find(r => r.network_id === current?.id);
  $('speed-heading').textContent = running ? '正在测速' : result ? '上次测速' : '网络测速';
  $('speed-open').textContent = result ? '重新测速' : '开始测速';
  $('speed-result').textContent =
      result ? '↓ ' + result.down.toFixed(1) + ' Mbps　↑ ' + result.up.toFixed(1) + ' Mbps' : '尚未测速';
  $('speed-date').textContent = result ? '测试于 ' + new Date(result.stamp).toLocaleString('zh-CN') +
          ' · Cloudflare · 下载速度决定等级' :
                                         '测速等级与当前流量分开显示，空闲不会降低等级。';
  if (running) {
    $('speed-result').textContent = (task.message || '测速中') + ' · ' + fmt(task.bytes || 0);
    $('speed-date').textContent = '本次测速结束后更新等级';
  } else if ($('speed-open').disabled && !result) {
    $('speed-date').textContent = '连接到一个可识别的网络后即可测速';
  }
  const relevant = !task.network_id || task.network_id === current?.id;
  const failed = task.status === 'error' && relevant;
  $('speed-date').classList.toggle('failed', failed);
  if (relevant && (failed || task.status === 'cancelled')) {
    const reason = {cancelled: '已取消测速', changed: '网络已切换，测速已停止',
      timeout: '测速超时，请稍后重试', connection: '测速连接中断，请稍后重试'};
    const fallback = failed ? '测速未完成，请稍后重试' : '已取消测速';
    $('speed-date').textContent = (reason[task.reason] || fallback) + (result ? '。已保留上次结果。' : '。');
  }
  const grade = running || !result ? -1 : result.down < 10 ? 0 : result.down < 50 ? 1 : result.down < 100 ? 2 : 3;
  document.querySelectorAll('#speed-scale span').forEach((item, i) => {
    item.classList.toggle('active', i === grade);
    item.classList.toggle('reached', i <= grade);
    item.setAttribute('aria-current', i === grade ? 'true' : 'false');
  });
}
let nextPoll, pendingPoll, pollRevision = 0;
async function poll(token) {
  if (document.hidden || window.ledgerWindowHidden || token !== pollRevision) return;
  const controller = pendingPoll = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 8000);
  try {
    const full = view === 'overview' || view === 'networks';
    const response = await fetch(full ? '/api/overview' : '/api/tray', {signal: controller.signal});
    if (!response.ok) throw Error();
    const data = await response.json();
    if (token !== pollRevision) return;
    if (full) {
      state = data;
      render();
    } else {
      updateStatus(data);
    }
    error(data.error || '', 'service');
  } catch {
    if (token !== pollRevision) return;
    updateStatus({}, true);
    error('本地服务没有回应。记录不会因此被清空，请重新打开工具。', 'service');
  } finally {
    clearTimeout(timeout);
    if (token === pollRevision) nextPoll = setTimeout(() => poll(token), 5000);
  }
}
function syncPage() {
  pollRevision++;
  clearTimeout(nextPoll);
  pendingPoll?.abort();
  computer.sync();
  poll(pollRevision);
}
const chartResize = new ResizeObserver(entries => {
  for (const {target, contentRect} of entries) {
    if (!contentRect.width || document.hidden || window.ledgerWindowHidden) continue;
    if (view === 'history' && ledger && target.id === 'month-chart') drawMonth();
    if (view === 'overview' && state && target.id === 'live-chart') drawLiveChart();
  }
});
chartResize.observe($('live-chart'));
chartResize.observe($('month-chart'));
document.addEventListener('visibilitychange', syncPage);
window.addEventListener('ledger-visibility', syncPage);
syncPage();
