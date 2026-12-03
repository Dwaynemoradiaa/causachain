import {names} from './metrics.mjs';
import {ms, pct, time} from './visuals.mjs';
export const prompts = [
  'Which service should I investigate?',
  'Did checkout requests fail?',
  'Which service had the most errors?',
  'How fresh are these measurements?'
];
export function answer(question, v){
  const q = question.trim().toLowerCase(), candidate = v.cases.find(c => !c.recovered && c.status !== 'resolved') || v.cases[0];
  if (/fresh|source|recent|current|when/.test(q))return {text:(v.source === 'replay'?'This is a simulated workload at the replay cursor. ':'The collector is ' + v.state + '. ') + `The measurement window ends at ${time(v.clock)} UTC and contains ${v.stats.requests} completed traces.`};
  if (!v.stats.requests)return {text:'There are no completed requests in this window. Advance the replay or wait for the collector to receive traffic.'};
  if (/checkout|orders? fail|requests? fail|customer|succeed/.test(q)){
    const orders = v.recent.filter(t => /post.*order/i.test(t.operation)), failed = orders.filter(t => t.error), partial = orders.filter(t => !t.error && t.spans.some(s => s.error)), example = failed[0] || partial[0] || orders[0];
    return {
      text:`${failed.length} of ${orders.length} checkout requests failed at the root. ${partial.length} completed with an error in a downstream span.`,
      trace:example?.id
    };
  }
  if (/error|failure rate/.test(q)){
    const entry = Object.entries(v.stats.svc).sort((a, b) => b[1].errors-a[1].errors || b[1].errorRate-a[1].errorRate)[0];
    if (!entry || !entry[1].errors)return {text:`All ${v.stats.count} server spans in this window completed without a recorded span error.`};
    const [id, row] = entry;
    return {
      text:`${names[id]} recorded ${row.errors} errors in ${row.count} spans (${pct(row.errorRate)}). Services tied on error count are ordered by error rate.`,
      trace:row.evidence.id
    };
  }
  if (/root|cause|suspect|investigat|evidence|slow|latency/.test(q)){
    if (!candidate){
      const [id, row] = Object.entries(v.stats.svc).sort((a, b) => b[1].p95-a[1].p95)[0];
      return {
        text:`No incident is visible at this point. ${names[id]} has the highest measured service P95 at ${ms(row.p95)}.`,
        trace:row.evidence.id
      };
    }
    return {
      text:`Case ${candidate.id} identifies ${names[candidate.root_cause]} as the service to inspect. Its detection window had a P95 of ${ms(candidate.p95)}. Check the evidence trace alongside the caller spans.`,
      trace:candidate.evidence,
      incident:candidate.id
    };
  }
  return {text:'I can answer questions about checkout failures, observed errors, the suspected service and measurement freshness. Choose a question below.'};
}
