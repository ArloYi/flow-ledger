// Execute the shipped consent handlers with all requests intercepted in memory.
const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const code = fs.readFileSync('app/ui/speed.js', 'utf8');
const elements = new Map();
const el = id => {
  if (!elements.has(id)) elements.set(id, {
    checked: false, disabled: false, open: false,
    showModal() { this.open = true; },
    close() { this.open = false; this.onclose?.(); },
    focus() {}, addEventListener(event, callback) { this['on'+event] = callback; }
  });
  return elements.get(id);
};
const requests = [];
const ctx = vm.createContext({AbortSignal, $:el, state:{active_networks:[{id:'synthetic-network'}]},
  fetch: async (url, options) => { requests.push({url,body:JSON.parse(options.body)}); return {ok:true}; },
  get:async()=>({active_networks:[{id:'synthetic-network'}]}), render(){}, error(){} });
vm.runInContext(code,ctx);
(async()=>{
  await el('speed-confirm').onclick();
  assert.equal(requests.length,0,'closed dialog cannot start');
  el('speed-open').onclick();
  assert.equal(el('speed-dialog').open,true);
  assert.equal(el('speed-confirm').disabled,true);
  await el('speed-confirm').onclick();
  assert.equal(requests.length,0,'opening or accidental click cannot start');
  el('speed-consent').checked=true;el('speed-consent').onchange();
  assert.equal(requests.length,0,'checkbox alone cannot start');
  el('speed-close').onclick();el('speed-open').onclick();
  assert.equal(el('speed-consent').checked,false,'consent must reset on reopening');
  await el('speed-confirm').onclick();
  assert.equal(requests.length,0);
  el('speed-consent').checked=true;el('speed-consent').onchange();
  const first=el('speed-confirm').onclick();
  await el('speed-confirm').onclick();await first;
  assert.equal(requests.length,1,'double activation starts only once');
  assert.equal(requests[0].url,'/api/speed/start');
  assert.equal(requests[0].body.consent,true);
  assert.equal(el('speed-dialog').open,false);
  assert.equal(el('speed-confirm').disabled,true);
  console.log('PASS: closed/unconfirmed/reopened/double-activation consent checks; all requests mocked, no network');
})().catch(e=>{console.error(e);process.exitCode=1});
