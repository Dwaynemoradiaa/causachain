import test from 'node:test';
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {library, names, links, replayView, filterTraces, compareTraces} from '../dashboard/studio/metrics.mjs';
import {answer} from '../dashboard/studio/evidence.mjs';
import {report, renderPage} from '../dashboard/studio/views.mjs';
const load = id => JSON.parse(readFileSync(new URL('../dashboard/replays/' + id + '.json', import.meta.url)));
for (const meta of library){
  const r = load(meta.id);
  test(meta.id + ' is internally consistent across all twelve minutes', () => {
    assert.equal(r.traces.length, 80);
    assert.equal(new Set(r.traces.map(t => t.id)).size, 80);
    for (const t of r.traces){
      const by = new Map(t.spans.map(s => [s.id, s]));
      assert.equal(by.size, t.spans.length);
      for (const s of t.spans){
        assert.ok(s.service in names);
        assert.ok(s.duration >= 0 && s.offset + s.duration <= t.duration);
        if (!s.parent)continue;
        const p = by.get(s.parent);
        assert.ok(p && s.offset >= p.offset && s.offset + s.duration <= p.offset + p.duration);
        assert.ok(links.some(([f, to]) => f === p.service && to === s.service));
      }
    }
  });
  test(meta.id + ' respects the cursor and keeps a discoverable evidence trace', () => {
    const zero = replayView(r, 0, 5);
    assert.equal(zero.stats.requests, 0);
    assert.equal(zero.cases.length, 0);
    const normal = replayView(r, 240, 5);
    assert.ok(normal.stats.requests > 0);
    assert.equal(normal.cases.length, 0);
    const view = replayView(r, r.focusSec, 5);
    assert.equal(view.cases[0].root_cause, meta.target);
    assert.ok(view.all.every(t => t.start + t.duration <= view.clock));
    assert.ok(view.all.find(t => t.id === view.cases[0].evidence));
    const complete = replayView(r, 720, 5);
    assert.equal(complete.all.length, 80);
    assert.ok(complete.cases[0].recovered);
  });
}
test('checkout outcome and SMS span outcome stay distinct', () => {
  const r = load('sms-delay'), v = replayView(r, 720, 5);
  assert.equal(filterTraces(v.all, '', 'error', '').length, 0);
  assert.equal(filterTraces(v.all, 'sms-service', 'span', 'order').length, 8);
  const recent = replayView(r, 480, 5);
  assert.match(answer('Did checkout requests fail?', recent).text, /0 of \d+ checkout requests failed/);
  const payment = replayView(load('payment-errors'), 720, 5);
  assert.equal(filterTraces(payment.all, '', 'error', '').length, 23);
  const inventory = replayView(load('inventory-delay'), 480, 5);
  assert.equal(inventory.stats.errors, 0);
  assert.ok(inventory.stats.svc['inventory-service'].p95 > 1000);
});
test('comparison identifies branches absent after declined payment', () => {
  const v = replayView(load('payment-errors'), 720, 5), a = v.all.find(t => t.error), b = v.all.find(t => !t.error && t.operation === 'POST /order');
  const rows = compareTraces(a, b);
  assert.equal(rows.find(r => r.service === 'sms-service').a, null);
  assert.ok(rows.find(r => r.service === 'sms-service').b > 0);
});
test('case notes render as text and export carries a real evidence ID', () => {
  const replay = load('sms-delay'), v = replayView(replay, 480, 5, {'CC-1041':{status:'acknowledged', revision:1, notes:[{at:1, text:'<script>test</script>'}]}});
  const out = renderPage(v, {mode:'replay', route:'incidents', args:['CC-1041'], drafts:{}});
  assert.ok(out.includes('&lt;script&gt;'));
  assert.ok(!out.includes('<script>test'));
  const md = report(v.cases[0], v);
  assert.ok(md.includes(v.cases[0].evidence));
  assert.ok(md.includes('Simulated incident replay'));
});
