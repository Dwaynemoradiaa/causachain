export const names = {
  'api-gateway':'Gateway',
  'auth-service':'Auth',
  'order-service':'Orders',
  'user-service':'Users',
  'payment-service':'Payments',
  'restaurant-service':'Restaurants',
  'notification-service':'Notifications',
  'delivery-service':'Delivery',
  'inventory-service':'Inventory',
  'sms-service':'SMS',
  'location-service':'Location'
};
export const links = [
  ['api-gateway', 'auth-service'],
  ['api-gateway', 'order-service'],
  ['api-gateway', 'restaurant-service'],
  ['auth-service', 'user-service'],
  ['order-service', 'payment-service'],
  ['order-service', 'restaurant-service'],
  ['order-service', 'notification-service'],
  ['order-service', 'delivery-service'],
  ['restaurant-service', 'inventory-service'],
  ['notification-service', 'sms-service'],
  ['delivery-service', 'location-service']
];
export const library = [
  {id:'sms-delay', title:'SMS delivery latency', target:'sms-service', caseId:'CC-1041', icon:'message', color:'amber'},
  {id:'payment-errors', title:'Payment gateway errors', target:'payment-service', caseId:'CC-1042', icon:'card', color:'rose'},
  {
    id:'inventory-delay',
    title:'Slow inventory reservations',
    target:'inventory-service',
    caseId:'CC-1043',
    icon:'box',
    color:'violet'
  }
];
export function percentile(values, p = .95){
  if (!values.length)return null;
  const sorted = values.slice().sort((a, b) => a-b);
  return sorted[Math.max(0, Math.ceil(sorted.length * p)-1)];
}
export function visibleAt(traces, clock){
  return traces.filter(t => t.start + t.duration <= clock).sort((a, b) => a.start-b.start);
}
export function aggregate(traces){
  const svc = {}, edges = new Map();
  let count = 0, errors = 0;
  for (const trace of traces){
    const spans = new Map(trace.spans.map(s => [s.id, s]));
    for (const span of trace.spans){
      const name = span.service;
      const row = svc[name]??={durations:[], errors:0, count:0};
      row.durations.push(span.duration);
      row.count++;
      row.errors += Number(span.error);
      count++;
      errors += Number(span.error);
      if (!row.evidence || Number(span.error) * 1e8 + span.duration > row.evidence.score)row.evidence = {id:trace.id, score:Number(span.error) * 1e8 + span.duration};
      const parent = spans.get(span.parent);
      if (parent && parent.service !== name){
        const k = parent.service + '|' + name;
        edges.set(k, (edges.get(k) ?? 0) + 1);
      }
    }
  }
  for (const row of Object.values(svc)){
    row.p95 = percentile(row.durations);
    row.mean = row.durations.reduce((a, b) => a + b, 0)/row.count;
    row.errorRate = row.errors/row.count;
  }
  return {
    svc,
    edges,
    count,
    errors,
    p95:percentile(traces.map(t => t.duration)),
    requests:traces.length,
    failed:traces.filter(t => t.error).length
  };
}
export function signal(current, base){
  if (!current)return 'unknown';
  if (current.count < 3)return current.errors?'degraded':'normal';
  if (current.errorRate >= .1)return 'degraded';
  if (base?.count >= 3 && current.p95 >= Math.max(base.p95 * 1.8, base.p95 + 80))return 'degraded';
  return 'normal';
}
export function series(traces, clock, period, num = 16){
  const bins = Array.from({length:num}, () => []), start = clock-period;
  for (const t of traces){
    const done = t.start + t.duration;
    const k = Math.floor((done-start) * num/period);
    if (k >= 0 && done <= clock)bins[Math.min(k, num-1)].push(t);
  }
  return bins.map(batch => {
    const a = aggregate(batch);
    return {count:batch.length, p95:a.p95, errors:a.errors, total:a.count, services:Object.keys(a.svc).length};
  });
}
export function replayView(replay, sec, windowMinutes, prefs = {}){
  const clock = replay.start + sec * 1000, all = visibleAt(replay.traces, clock), firstBad = replay.phases[1].at;
  const baseline = aggregate(all.filter(t => t.start + t.duration <= replay.start + firstBad * 1000));
  const recent = all.filter(t => t.start + t.duration > clock-windowMinutes * 60000);
  const meta = library.find(s => s.id === replay.id), target = replay.target;
  const evidencePool = all.filter(t => t.start >= replay.start + firstBad * 1000 && t.start < replay.start + replay.phases.at(-1).at * 1000);
  const candidates = evidencePool.map(t => ({t, s:t.spans.find(s => s.service === target)})).filter(x => x.s);
  const b = baseline.svc[target];
  const abnormal = candidates.filter(({s}) => s.error || (b && s.duration > Math.max(b.p95 * 1.8, b.p95 + 80)));
  const cases = [];
  if (abnormal.length){
    const first = abnormal[0], worst = abnormal.slice().sort((a, b) => Number(b.s.error)-Number(a.s.error) || b.s.duration-a.s.duration)[0];
    const byId = new Map(worst.t.spans.map(s => [s.id, s])), callers = [];
    let parent = byId.get(worst.s.parent);
    while (parent && !callers.includes(parent.service)){
      callers.push(parent.service);
      parent = byId.get(parent.parent);
    }
    const recoveredAt = replay.start + replay.phases.at(-1).at * 1000;
    const pref = prefs[meta.caseId] ?? {};
    cases.push({
      id:meta.caseId,
      title:replay.title,
      root_cause:target,
      opened:first.t.start + first.t.duration,
      updated:abnormal.at(-1).t.start + abnormal.at(-1).t.duration,
      evidence:worst.t.id,
      affected_services:callers,
      p95:percentile(candidates.map(x => x.s.duration)),
      error_rate:candidates.filter(x => x.s.error).length/candidates.length,
      recovered:clock >= recoveredAt && candidates.length && all.some(t => t.start >= recoveredAt && t.spans.some(s => s.service === target && !s.error && s.duration <= Math.max(b?.p95 * 1.8 || 0, (b?.p95 || 0) + 80)))?recoveredAt:null,
      revision:pref.revision ?? 0,
      status:pref.status ?? 'open',
      notes:pref.notes ?? [],
      tx:null
    });
  }
  return {
    clock,
    all,
    recent,
    stats:aggregate(recent),
    baseline,
    cases,
    bins:series(all, clock, windowMinutes * 60000),
    source:'replay',
    state:'ready'
  };
}
export function liveView(payload, minutes){
  const clock = payload.now, all = visibleAt(payload.traces, clock), recent = all.filter(t => t.start + t.duration > clock-minutes * 60000);
  return {
    clock,
    all,
    recent,
    stats:aggregate(recent),
    baseline:aggregate(all.filter(t => t.start + t.duration <= clock-minutes * 60000)),
    cases:payload.cases || [],
    bins:series(all, clock, minutes * 60000),
    source:'live',
    state:payload.source.status
  };
}
export function compareTraces(a, b){
  const left = aggregate([a]).svc, right = aggregate([b]).svc;
  return Object.keys(names).filter(s => left[s] || right[s]).map(service => ({service, a:left[service]?.durations.reduce((x, y) => x + y, 0) ?? null, b:right[service]?.durations.reduce((x, y) => x + y, 0) ?? null}));
}
export function filterTraces(traces, service, outcome, q){
  let needle = q.trim().toLowerCase();
  return traces.filter(t => (!service || t.spans.some(s => s.service === service)) && (!outcome || (outcome === 'success'?!t.error:outcome === 'error'?t.error:t.spans.some(s => s.error))) && (!needle || t.id.includes(needle) || t.operation.toLowerCase().includes(needle) || t.spans.some(s => s.service.includes(needle)))).slice().sort((a, b) => b.start-a.start);
}
