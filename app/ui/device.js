'use strict';

// This controller only lives while the computer page is visible. A new visit
// starts a new time series. No telemetry is persisted to the browser.
const computer = (() => {
  const element = id => document.getElementById(id);
  const text = (id, value) => { element(id).textContent = value; };
  const valid = Number.isFinite;
  const rounded = value => Number(value.toFixed(1));
  const gb = value => rounded(value / 2 ** 30) + ' GB';
  const storage = value => value >= 1e12 ? rounded(value / 1e12) + ' TB' : rounded(value / 1e9) + ' GB';
  let running = false, timer, request, generation = 0, samples = [], attempts = 0;

  function value(id, reading, unit, fallback = '—') {
    const target = element(id);
    const available = valid(reading);
    target.classList.toggle('word', !available && fallback !== '—');
    target.replaceChildren(available ? String(reading) : fallback);
    if (available) {
      const suffix = document.createElement('small');
      suffix.textContent = unit;
      target.append(suffix);
    }
  }

  function bar(id, fraction) {
    const target = element(id);
    target.parentElement.classList.toggle('off', !valid(fraction));
    target.style.width = (valid(fraction) ? Math.max(0, Math.min(100, fraction * 100)) : 0) + '%';
  }

  function field(label, reading) {
    const item = document.createElement('span');
    const title = document.createElement('small');
    title.textContent = label;
    item.append(title, reading);
    return item;
  }

  function plot(sample) {
    const now = sample.sampled_at;
    if (samples.length && (now <= samples.at(-1).at || now - samples.at(-1).at > 10)) samples = [];
    if (valid(sample.cpu)) samples.push({at: now, value: sample.cpu});
    else samples = [];
    samples = samples.filter(point => point.at >= now - 60).slice(-61);
    const dots = samples.map(point => [600 - 10 * (now - point.at), 100 - point.value]);
    const line = dots.length ? 'M' + dots.map(p => p.join(' ')).join(' L') : '';
    element('trace-line').setAttribute('d', line);
    element('trace-area').setAttribute('d', dots.length > 1 ? line + ' L600 100 L' + dots[0][0] + ' 100 Z' : '');
    element('trace-dot').hidden = !dots.length;
    if (dots.length) element('trace-dot').style.top = dots.at(-1)[1] + '%';
    element('trace-note').hidden = !!dots.length;
    text('trace-note', attempts <= 1 ? '等待第二次采样' : '没有可用的 CPU 读数');
  }

  function render(s) {
    const mac = s.os?.startsWith('macOS');
    const config = [s.cpu_name, s.cores && s.cores + (mac ? ' 核' : ' 个逻辑处理器'),
      s.memory_total && gb(s.memory_total) + ' 内存', s.os, s.model];
    text('hardware', config.filter(Boolean).join('  ·  ') || '本机配置暂不可用');
    const time = new Date(s.sampled_at * 1000).toLocaleTimeString('zh-CN', {hour12:false});
    text('sample-time', '更新于 ' + time);
    value('device-cpu', s.cpu, '%', attempts <= 1 ? '采样中' : '—');
    element('device-cpu').classList.toggle('waiting', !valid(s.cpu));
    const hours = Math.floor(s.uptime / 3600);
    const uptime = hours >= 24 ? Math.floor(hours / 24) + ' 天 ' + hours % 24 + ' 小时' :
      (hours ? hours + ' 小时 ' : '') + Math.floor(s.uptime / 60) % 60 + ' 分钟';
    text('device-uptime', valid(s.uptime) ? (mac ? '累计运行 ' : '已运行 ') + uptime : '');
    plot(s);

    const memory = valid(s.memory_used) && s.memory_total ? s.memory_used / s.memory_total : NaN;
    value('device-memory', rounded(100 * memory), '%');
    bar('memory-fill', memory);
    text('memory-note', valid(memory) ? '已用 ' + gb(s.memory_used) + ' / ' + gb(s.memory_total) : '暂无内存读数');

    const temperature = valid(s.temperature);
    const die = s.temperature_source === 'die';
    text('temperature-title', temperature ? (die ? '芯片温度' : '系统温区') : '温度与散热');
    value('temperature', s.temperature, '°C');
    const levels = ['正常', '轻度升温', '过热', '严重过热'];
    text('thermal', valid(s.thermal) ? '系统热状态 · ' + levels[s.thermal] :
      temperature ? '温区最高读数' : '暂无温度读数');
    element('thermal').classList.toggle('warm', s.thermal >= 2);
    text('temperature-note', temperature ? (s.sensor_count ? s.sensor_count + ' 个' : '') +
      (die ? '芯片测点的最高值' : '系统温区 · 每 15 秒读取') : '设备未提供可用的传感器数据');

    const battery = valid(s.battery);
    text('battery-title', battery ? '电池电量' : '电源');
    value('device-power', s.battery, '%', s.ac ? '外接电源' : '—');
    bar('battery-fill', battery ? s.battery / 100 : NaN);
    const energy = [];
    if (valid(s.battery_watts) && s.battery_watts !== 0)
      energy.push((s.battery_watts > 0 ? '充入 ' : '放电 ') + Math.abs(s.battery_watts).toFixed(1) + ' W');
    else if (s.charging) energy.push('正在充电');
    else if (s.has_battery === false) energy.push('没有内置电池');
    else if (battery && s.ac) energy.push('电源已连接');
    else if (battery && s.ac === false) energy.push('使用电池');
    if (s.low_power) energy.push('低电量模式');
    text('power-note', energy.join(' · ') || '暂无电池读数');

    bar('disk-fill', valid(s.disk_free) && s.disk_total ? 1 - s.disk_free / s.disk_total : NaN);
    element('device-disk').replaceChildren(valid(s.disk_free) && s.disk_total ?
      field('可用', storage(s.disk_free) + ' / ' + storage(s.disk_total)) : '—');
    element('device-usage').replaceChildren(
      field('CPU', valid(s.app_cpu) ? s.app_cpu.toFixed(2) + '%' : '—'),
      field('内存', valid(s.app_memory) ? rounded(s.app_memory / 2 ** 20) + ' MB' : '—'));
    text('device-method', mac ?
      '内存按活跃、固定与压缩内存估算。系统热状态由 macOS 判断，芯片温度取可读测点中的最高值。运行时间不含休眠。' :
      '内存按总量减去可用量计算。温区由 Windows 提供，可能位于主板等部件，无法据此推算 CPU 核心温度。');
    element('device-error').hidden = true;
    element('device-readings').hidden = false;
  }

  async function refresh(token) {
    if (!running || token !== generation) return;
    request = new AbortController();
    const controller = request;
    const timeout = setTimeout(() => controller.abort(), 8000);
    let delay = 4000;
    try {
      const response = await fetch('/api/device', {
        headers: {'X-Flow-Ledger': 'device'}, cache:'no-store', signal: controller.signal
      });
      if (!response.ok) throw Error('device');
      const reading = await response.json();
      if (token !== generation) return;
      attempts++;
      render(reading);
      if (attempts === 1 && !valid(reading.cpu)) delay = 1500;
    } catch {
      if (token !== generation) return;
      text('sample-time', '');
      text('hardware', '本机配置暂不可用');
      element('device-error').hidden = false;
      element('device-readings').hidden = true;
      samples = [];
      attempts = 0;
      delay = 10000;
    } finally {
      clearTimeout(timeout);
      if (running && token === generation) timer = setTimeout(() => refresh(token), delay);
    }
  }

  function sync() {
    const active = !element('device').hidden && !document.hidden && !window.ledgerWindowHidden;
    if (active === running) return;
    generation++;
    running = active;
    clearTimeout(timer);
    request?.abort();
    samples = [];
    attempts = 0;
    if (active) {
      text('sample-time', '');
      text('hardware', '正在读取本机配置…');
      element('device-error').hidden = true;
      element('device-readings').hidden = true;
      refresh(generation);
    } else {
      element('trace-line').removeAttribute('d');
      element('trace-area').removeAttribute('d');
    }
  }
  return {sync};
})();
