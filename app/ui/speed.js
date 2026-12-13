'use strict';

let speedTarget = null;
$('speed-open').onclick = () => {
  const active = state?.active_networks || [];
  if (active.length !== 1 || state.error) return;
  speedTarget = active[0].id;
  $('speed-consent').checked = false;
  $('speed-confirm').disabled = true;
  $('speed-dialog').showModal();
  $('speed-close').focus()
};
$('speed-close').onclick = () => $('speed-dialog').close();
$('speed-consent').onchange = () => {
  $('speed-confirm').disabled = !$('speed-consent').checked
};
$('speed-dialog').addEventListener('close', () => {
  speedTarget = null;
  $('speed-consent').checked = false;
  $('speed-confirm').disabled = true
});
async function speedPost(path, payload) {
  const r = await fetch(path, {
    method: 'POST',
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify(payload),
    signal: AbortSignal.timeout(8000)
  });
  if (!r.ok) throw Error('request failed')
}
$('speed-confirm').onclick = async () => {
  const b = $('speed-confirm');
  if (!$('speed-dialog').open || !$('speed-consent').checked || b.disabled || !speedTarget) return;
  b.disabled = true;
  try {
    await speedPost('/api/speed/start', {id: speedTarget, consent: true});
    $('speed-dialog').close();
    state = await get('/api/overview');
    render();
    error('', 'speed')
  } catch {
    error('测速未开始，网络可能已变化，请重新选择当前网络。', 'speed')
  } finally {
    b.disabled = !$('speed-dialog').open || !$('speed-consent').checked
  }
};
$('speed-cancel').onclick = async () => {
  try {
    await speedPost('/api/speed/cancel', {});
    state = await get('/api/overview');
    render()
  } catch {
    error('取消请求未送达，请重试或退出应用停止测速。', 'speed')
  }
};
