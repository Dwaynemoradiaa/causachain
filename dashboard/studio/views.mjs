import {answer, prompts} from './evidence.mjs';
import {names, links, library, signal, compareTraces, filterTraces} from './metrics.mjs';
import {icon, svcIcon} from './icons.mjs';
import {esc, ms, pct, time, stamp, sec, pill, mapPanel, servicePanel, empty} from './visuals.mjs';
const label = {
  overview:'Overview',
  map:'Service map',
  traces:'Trace explorer',
  trace:'Trace detail',
  compare:'Compare traces',
  incidents:'Incidents',
  replay:'Replay lab',
  ledger:'Evidence ledger',
  ask:'Ask the evidence'
};
const navs = [
  ['overview', 'grid', 'Overview'],
  ['map', 'network', 'Service map'],
  ['traces', 'trace', 'Trace explorer'],
  ['incidents', 'case', 'Incidents'],
  ['replay', 'play', 'Replay lab'],
  ['ledger', 'book', 'Evidence ledger'],
  ['ask', 'message', 'Ask the evidence']
];
export function shellBar(s, v){
  const area = s.route === 'trace' || s.route === 'compare'?'traces':s.route;
  const nav = (arr) => arr.map(([id, ic, title]) =>`<a class="nav-item ${id === area?'active':''}" ${id === area?'aria-current="page"':''} href="#${id}">${icon(ic, 18)}<span>${title}</span>${id === 'incidents' && v?.cases?.filter(c => c.status !== 'resolved').length?`<span class="nav-count">${v.cases.filter(c => c.status !== 'resolved').length}</span>`:''}</a>`).join('');
  const sidebar =`<a class="brand" href="#overview"><img src="./assets/mark.svg" alt="">CausaChain</a><div class="workspace"><span class="cube">${icon('layers', 19)}</span><div><strong>Incident Studio</strong><small>Checkout workspace</small></div></div><nav aria-label="Workspace"><div class="nav-label">Observe</div>${nav(navs.slice(0, 3))}<div class="nav-label">Investigate</div>${nav(navs.slice(3))}</nav><div class="rail-bottom"><button class="rail-control" data-action="motion" aria-pressed="${s.motion}"><span>${icon('wave', 17)} Motion</span><i class="sw ${s.motion?'on':''}"></i></button><div class="rail-foot"><span class="rail-avatar">${icon('terminal', 18)}</span><div><strong>Checkout stack</strong><small>11 configured services</small></div></div></div>`;
  const source = s.mode === 'live'?'Live collector':'Simulated replay';
  const top =`<div class="crumb"><button class="icon-btn nav-toggle" data-action="menu" aria-label="Open navigation" aria-expanded="${s.menu}">${icon('menu')}</button><span class="crumb-first">Workspace</span><span class="slash">/</span><strong>${label[s.route] || 'Workspace'}</strong></div><div class="top-actions">${s.liveAllowed?`<select id="mode" aria-label="Data source"><option value="replay" ${s.mode === 'replay'?'selected':''}>Simulated replay</option><option value="live" ${s.mode === 'live'?'selected':''}>Live collector</option></select>`:pill(source, 'violet')}<span class="clock">${v?time(v.clock) + ' UTC':''}</span></div>`;
  return {sidebar, top};
}
const title = (name, desc, buttons = '') =>`<div class="page-head"><div><h1>${esc(name)}</h1><p>${esc(desc)}</p></div><div class="hero-actions">${buttons}</div></div>`;
const tile = (ic, c = 'violet') =>`<span class="tile ${c}">${icon(ic, 20)}</span>`;
const head = (ic, name, desc, action = '', color = 'violet') =>`<div class="panel-head"><div class="headed">${tile(ic, color)}<div><h2>${esc(name)}</h2>${desc?`<small>${esc(desc)}</small>`:''}</div></div>${action}</div>`;
const btn = (href, txt, ic, primary = false) =>`<a class="${primary?'btn':'quiet'}" href="#${href}">${ic?icon(ic, 16):''}${esc(txt)}</a>`;
const windowSelect = s =>`<select id="window" aria-label="Metric window">${[1, 3, 5, 10].map(n =>`<option value="${n}" ${s.minutes === n?'selected':''}>Last ${n} min</option>`).join('')}</select>`;
function lookupTitle(c){
  return c.title || ((names[c.root_cause] || c.root_cause) + ' anomaly');
}
const statusPill = c => pill(c.status === 'acknowledged'?'Acknowledged':c.status === 'resolved'?'Resolved':'Open', c.status === 'resolved'?'green':c.status === 'acknowledged'?'violet':'amber');
function outcome(t){
  if (t.error)return pill('Failed', 'rose');
  if (t.hasSpanError || t.spans?.some(s => s.error))return pill('Partial failure', 'amber');
  return pill('Success', 'green');
}
const caseText = c => ({
  'sms-service':'Checkout can confirm while its SMS branch stalls. Follow the notification span to see the delay.',
  'payment-service':'Payment errors propagate back to checkout. Compare the payment result with the order response.',
  'inventory-service':'Stock reservations hold up the restaurant response while orders still finish successfully.'
})[c.root_cause] || 'Inspect the service spans and upstream callers associated with this finding.';
function metric(label, value, detail, k, ic, c){
  return `<article class="metric"><div class="metric-head">${tile(ic, c)}<span>${label}</span></div><div class="metric-value">${esc(value)}</div><small>${esc(detail)}</small><canvas aria-hidden="true" data-chart="${k}"></canvas></article>`;
}
function focus(v){
  const c = v.cases.find(c => c.status !== 'resolved' && !c.recovered) || v.cases[0];
  if (!c)return `<section class="panel focus-card">${head('focus', 'Incident focus', 'Current investigation')}${empty('No case in view', 'A case appears when samples show a service degrading.')}</section>`;
  return `<section class="panel focus-card">${head('focus', 'Incident focus', 'Current investigation', '', 'amber')}<div class="body focus-body"><div class="case-line"><span class="mono">${esc(c.id)}</span>${statusPill(c)}</div><h3 class="focus-title">${esc(lookupTitle(c))}</h3><p>${esc(v.source === 'replay'?caseText(c):'Start with the evidence trace, then check which callers also showed symptoms.')}</p><div class="focus-line">${icon(svcIcon[c.root_cause], 15)} Suspected service <b>${esc(names[c.root_cause] || c.root_cause)}</b></div></div><div class="panel-foot"><a class="btn" href="#incidents/${encodeURIComponent(c.id)}">${icon('case', 16)}Open investigation</a></div></section>`;
}
function trend(v, s){
  const max = Math.max(0, ...v.bins.map(x => x.p95 ?? 0));
  return `<section class="panel">${head('activity', 'Trace latency', 'P95 by completion time',`<span class="chip">P95</span>`)}<div class="chart-in"><div class="between"><small>Peak ${ms(max || null)}</small><small>${esc(s.minutes)}-minute window</small></div><canvas class="timeline" data-chart="timeline" role="img" aria-label="Trace latency over the ${s.minutes}-minute window. Peak P95 ${ms(max || null)}."></canvas><div class="timeband"><span>${time(v.clock-s.minutes * 60000)}</span><span>${time(v.clock)} UTC</span></div></div></section>`;
}
function serviceList(v){
  const top = Object.entries(v.stats.svc).sort((a, b) => b[1].p95-a[1].p95).slice(0, 4);
  return `<section class="panel">${head('layers', 'Highest latency', 'Services ranked by P95')}${top.length?`<ul class="list-mini">${top.map(([id, z]) =>`<li><button data-service-open="${id}"><span class="mini-mark">${icon(svcIcon[id], 16)}</span><b>${esc(names[id])}</b><span class="end">${ms(z.p95)}</span></button></li>`).join('')}</ul>`:empty('No service samples', 'New spans appear here after collection.')}</section>`;
}
function overview(v, s){
  const a = v.stats;
  return title('System overview', 'Trace requests, follow dependencies and investigate incidents.', windowSelect(s) + (s.mode === 'replay'?btn('replay', 'Replay controls', 'play', true):`<button class="btn" data-action="refresh">${icon('repeat', 16)}Refresh</button>`)) +
 `<div class="stats-grid">${metric('Traces observed', a.requests, 'Completed requests', 'count', 'layers', 'violet')}${metric('P95 trace latency', ms(a.p95), 'End to end', 'p95', 'clock', 'mint')}${metric('Span error rate', pct(a.count?a.errors/a.count:null), a.errors + ' of ' + a.count + ' spans', 'error', 'pulse', 'amber')}${metric('Services reporting', Object.keys(a.svc).length + ' / 11', 'Checkout stack', 'services', 'network', 'violet')}</div><div class="overview-grid">${mapPanel(v, s.selected)}${focus(v)}</div><div class="lower-grid">${trend(v, s)}${serviceList(v)}</div>`;
}
function serviceMap(v, s){
  return title('Service map', 'Select any service to inspect its measurements and example traces.', windowSelect(s)) +`<div class="stack expanded">${mapPanel(v, s.selected, true)}${servicePanel(v, s.selected)}</div>`;
}
function traces(v, s){
  const retained = s.mode === 'live', list = retained?s.archive.rows:filterTraces(v.all, s.filter, s.outcome, s.q), limit = 12, max = Math.max(1, Math.ceil(list.length/limit));
  if (!retained)s.page = Math.max(1, Math.min(s.page, max));
  const page = retained?list:list.slice((s.page-1) * limit, s.page * limit), checked = s.checked;
  const paging = retained?'Page ' + s.page + ' · Last 24 h':list.length + ' traces · Page ' + s.page + ' of ' + max;
  return title('Trace explorer', 'Find a request, inspect its spans or compare two executions.') +
 `<section class="panel">${head('trace', 'Captured traces', s.mode === 'replay'?'Completed by the replay cursor':'Retained live traces · up to 24 hours',`<button class="quiet" data-action="compare" ${checked.length === 2?'':'disabled'}>${icon('compare', 16)}Compare (${checked.length}/2)</button>`)}<div class="toolbar"><label class="search-wrap">${icon('search', 16)}<span class="sr">Search traces</span><input class="search-input" id="search" placeholder="Search trace ID, route or service" value="${esc(s.q)}" maxlength="100"></label><select id="filter" aria-label="Filter by service"><option value="">All services</option>${Object.entries(names).map(([id, n]) =>`<option value="${id}" ${id === s.filter?'selected':''}>${n}</option>`).join('')}</select><select id="outcome" aria-label="Filter by outcome">${[['', 'All outcomes'], ['error', 'Failed requests'], ['span', 'Any span error'], ['success', 'Successful requests']].map(([id, n]) =>`<option value="${id}" ${id === s.outcome?'selected':''}>${n}</option>`).join('')}</select></div>
 ${retained && s.archive.error?empty('Trace archive unavailable', s.archive.error):retained && s.archive.loading?empty('Reading the trace archive…', 'Fetching this page from the collector.'):page.length?`<div class="table-wrap"><table class="rows"><thead><tr><th scope="col">Pick</th><th scope="col">Trace ID</th><th scope="col">Operation</th><th scope="col">Outcome</th><th scope="col">Duration</th><th scope="col">Started · UTC</th></tr></thead><tbody>${page.map(t =>`<tr><td><input type="checkbox" data-pick="${esc(t.id)}" aria-label="Compare trace ${esc(t.id)}" ${checked.includes(t.id)?'checked':''} ${checked.length >= 2 && !checked.includes(t.id)?'disabled':''}></td><td><a class="code-link mono" href="#trace/${esc(t.id)}">${esc(t.id.slice(0, 12))}</a></td><td>${esc(t.operation)}</td><td>${outcome(t)}</td><td>${ms(t.duration)}</td><td class="mono">${time(t.start)}</td></tr>`).join('')}</tbody></table></div>`:empty('No matching traces', 'Try clearing a filter or moving the replay cursor forward.')}
 <div class="pager"><span>${esc(paging)}</span><button class="quiet" data-action="prev" ${s.page <= 1?'disabled':''}>Previous</button><button class="quiet" data-action="next" ${(retained?!s.archive.next:s.page >= max)?'disabled':''}>Next</button></div></section>`;
}
function traceDetail(v, s){
  const t = v.all.find(t => t.id === s.args[0]) || s.extra[s.args[0]];
  if (!t)return title('Trace detail', 'Request evidence') + empty(s.loadingTrace?'Loading trace…':'Trace unavailable', s.mode === 'replay'?'Open the trace in its replay after the request finishes.':'This trace may be outside retention.');
  const by = new Map(t.spans.map(z => [z.id, z])), span = by.get(s.span) || t.spans[0];
  return `<a class="backlink" href="#traces">Back to trace explorer</a>`+ title(t.operation, stamp(t.start) + ' · ' + t.id) +`<div class="stats-grid">${[
    ['End-to-end time', ms(t.duration)],
    ['Server spans', t.spans.length],
    ['Services', new Set(t.spans.map(x => x.service)).size],
    ['Outcome', t.error?'Failed':t.spans.some(x => x.error)?'Partial failure':'Success']
  ].map(([k, n]) =>`<div class="metric"><div class="metric-head">${esc(k)}</div><div class="metric-value">${esc(n)}</div></div>`).join('')}</div><section class="panel">${head('trace', 'Span waterfall', 'Select a span to see its HTTP result and parent.')}<div class="water">${t.spans.map(r =>`<button data-span="${esc(r.id)}" aria-pressed="${r.id === span.id}" class="water-row ${span.id === r.id?'active':''}"><span class="span-name">${esc(names[r.service] || r.service)}</span><span class="track"><i class="bar ${r.error?'error':''}" style="left:${Math.min(99, 100 * r.offset/Math.max(1, t.duration))}%;width:${Math.min(100, 100 * r.duration/Math.max(1, t.duration))}%"></i></span><span class="duration">${ms(r.duration)}</span></button>`).join('')}</div></section><div class="panel body" style="margin-top:14px"><div class="between"><h2>${esc(names[span.service])} span</h2>${pill(span.error?'Error':'Completed', span.error?'rose':'green')}</div><dl class="facts"><div><dt>Operation</dt><dd>${esc(span.operation)}</dd></div><div><dt>HTTP status</dt><dd>${span.status == null?'No response':esc(span.status)}</dd></div><div><dt>Parent service</dt><dd>${esc(names[by.get(span.parent)?.service] || 'Root span')}</dd></div><div><dt>Start offset</dt><dd>${ms(span.offset)}</dd></div></dl></div>`;
}
function compare(v, s){
  const [a, b] = s.args.map(id => v.all.find(t => t.id === id) || s.extra[id]);
  if (!a || !b)return title('Compare traces', 'Side-by-side execution') + empty('Select two completed traces', 'Use the checkboxes in the trace explorer.');
  return `<a class="backlink" href="#traces">Back to trace explorer</a>`+ title('Compare traces', 'Service time is the sum of server spans in each request.') +`<section class="panel">${head('compare', 'Service latency difference', 'Change from the first trace to the second')}<div class="table-wrap"><table class="rows"><thead><tr><th>Service</th><th><a class="code-link" href="#trace/${a.id}">A · ${a.id.slice(0, 8)}</a></th><th><a class="code-link" href="#trace/${b.id}">B · ${b.id.slice(0, 8)}</a></th><th>Change</th></tr></thead><tbody>${compareTraces(a, b).map(r =>`<tr><td>${esc(names[r.service])}</td><td>${ms(r.a)}</td><td>${ms(r.b)}</td><td>${r.a == null || r.b == null?'—':(r.b > r.a?'+':r.b < r.a?'−':'') + ms(Math.abs(r.b-r.a))}</td></tr>`).join('')}</tbody></table></div></section>`;
}
function incidents(v, s){
  const id = s.args[0], c = v.cases.find(c => c.id === id);
  if (!id)return title('Incidents', 'Review suspected services, follow the evidence and track triage.') +`<div class="case-list">${v.cases.length?v.cases.map(c =>`<a class="panel body case-line" href="#incidents/${encodeURIComponent(c.id)}">${tile('case', 'amber')}<div><small class="mono">${esc(c.id)}</small><h3>${esc(lookupTitle(c))}</h3><small>${esc(names[c.root_cause])} · ${time(c.opened)} UTC</small></div><span class="end">${statusPill(c)}</span></a>`).join(''):empty('No incidents at this time', 'Move the replay forward or collect a window of live requests.')}</div>`;
  if (!c)return title('Incident unavailable', 'Choose an incident visible at this point in time.', btn('incidents', 'All incidents', 'case'));
  const states = ['open', 'acknowledged', 'resolved'];
  return `<a class="backlink" href="#incidents">Back to incidents</a>`+ title(lookupTitle(c), c.id + ' · Opened ' + stamp(c.opened),`<button class="quiet" data-export="${esc(c.id)}">${icon('download', 16)}Export report</button>`) +`<div class="overview-grid"><section class="panel">${head('focus', 'Investigation evidence', 'Measurements and affected callers', statusPill(c), 'amber')}<div class="body"><p>${esc(v.source === 'replay'?caseText(c):'This candidate is ranked using elevated errors or latency and observed dependencies.')}</p><dl class="facts"><div><dt>Suspected service</dt><dd>${esc(names[c.root_cause] || c.root_cause)}</dd></div><div><dt>Service P95 during detection</dt><dd>${ms(c.p95)}</dd></div><div><dt>Service span error rate</dt><dd>${pct(c.error_rate)}</dd></div><div><dt>Signal</dt><dd>${c.recovered?'Recovery observed':'Degradation observed'}</dd></div></dl><div class="tag-row">${(c.affected_services || []).map(k =>`<span class="chip">${esc(names[k] || k)}</span>`).join('')}</div><div class="sep"></div>${btn('trace/' + c.evidence, 'Open evidence trace', 'trace', true)}</div></section><section class="panel">${head('flag', 'Triage', 'Investigation workflow')}<div class="body"><label for="case-status" class="field-label">Case status</label><select id="case-status" data-case="${esc(c.id)}">${states.map(x =>`<option value="${x}" ${x === c.status?'selected':''}>${x[0].toUpperCase() + x.slice(1)}</option>`).join('')}</select><p class="hint">${s.mode === 'replay'?'Replay notes and status are saved in this browser.':'Notes and status are shared through the live incident database.'}</p></div></section></div><section class="panel">${head('book', 'Investigation notes', 'Record the finding for the next responder')}<div class="body"><form id="note-form" data-case="${esc(c.id)}"><label for="case-note" class="field-label">Add a note</label><textarea id="case-note" required maxlength="1600" placeholder="What did the trace show?">${esc(s.drafts[c.id] || '')}</textarea><button class="btn" type="submit">Save note</button></form>${c.notes.length?`<ul class="case-notes">${c.notes.slice().reverse().map(n =>`<li><time>${stamp(n.at)}</time><p>${esc(n.text)}</p></li>`).join('')}</ul>`:''}</div></section>`;
}
function replayLab(v, s){
  if (s.mode === 'live')return title('Replay lab', 'Explore the three bundled checkout incidents.') +`<div class="panel body"><button class="btn" data-action="to-replay">${icon('play', 16)}Open a simulated replay</button></div>`;
  const r = s.replay, idx = r.phases.findLastIndex(p => p.at <= s.sec);
  return title('Replay lab', 'Follow an incident from its healthy baseline through recovery.') +`<div class="stack"><div class="cards3">${library.map(meta =>`<button data-scenario="${meta.id}" class="panel scenario-card ${r.id === meta.id?'active':''}" aria-pressed="${r.id === meta.id}">${tile(meta.icon, meta.color)}<h2>${esc(meta.title)}</h2><small>12 min · ${esc(names[meta.target])}</small></button>`).join('')}</div><section class="panel">${head('play', r.title, r.description)}<div class="body"><div class="between"><span class="chip">${esc(r.phases[idx].label)}</span><span class="mono">${sec(s.sec)} / ${sec(r.durationSec)}</span></div><label class="sr" for="cursor">Replay position in seconds</label><input class="range" id="cursor" type="range" min="0" max="${r.durationSec}" value="${s.sec}"><div class="timeband"><span>${time(r.start)}</span><span>${time(r.start + r.durationSec * 1000)} UTC</span></div><div class="actions" style="margin-top:14px"><button class="btn" data-action="play">${icon(s.playing?'pause':'play', 15)}${s.playing?'Pause':'Play'}</button><select id="speed" aria-label="Replay speed">${[1, 4, 8, 16].map(n =>`<option value="${n}" ${n === s.speed?'selected':''}>${n}× speed</option>`).join('')}</select>${btn('overview', 'View overview', 'grid')}</div><div class="phase-row">${r.phases.map((p, i) =>`<button class="choice ${i === idx?'current':''}" data-seek="${p.at}">${sec(p.at)} · ${esc(p.label)}</button>`).join('')}</div></div></section><div class="lower-grid">${trend(v, s)}${focus(v)}</div></div>`;
}
function ledger(v, s){
  const txs = v.cases.filter(c => /^0x[0-9a-f]{64}$/i.test(c.tx || ''));
  return title('Evidence ledger', 'Review case evidence and confirmed registry receipts.') +`<section class="panel">${head('book', 'Evidence records', v.source === 'replay'?'Simulated case records · no chain transactions':s.payload?.ledgerEnabled?'Sepolia registry configured':'Registry integration is off')}<div class="body"><dl class="facts"><div><dt>Cases in view</dt><dd>${v.cases.length}</dd></div><div><dt>Confirmed receipts</dt><dd>${txs.length}</dd></div></dl>${v.cases.map(c =>`<div class="case-line" style="padding:9px 0"><div><a class="code-link" href="#incidents/${encodeURIComponent(c.id)}">${esc(c.id)} · ${esc(lookupTitle(c))}</a><small style="display:block;overflow-wrap:anywhere">${esc(c.tx || 'Case evidence available')}</small></div><button class="quiet end" data-export="${esc(c.id)}">${icon('download', 15)}Report</button></div>`).join('') || empty('No case records', 'Cases appear here after detection.')}</div></section>`;
}
function ask(v, s){
  const a = s.question?answer(s.question, v):null;
  return title('Ask the evidence', 'Ask about the current trace window and open the measurements behind the answer.') +`<section class="panel">${head('message', 'Evidence questions', 'Answers are calculated from the selected data source.')}<div class="body"><form id="evidence-form"><label class="field-label" for="question">Your question</label><div class="actions"><input class="search-input" style="max-width:560px;padding-left:12px" id="question" maxlength="180" required value="${esc(s.questionDraft || '')}" placeholder="Did checkout requests fail?"><button class="btn" type="submit">Ask</button></div></form><div class="phase-row">${prompts.map(q =>`<button class="choice" data-question="${esc(q)}">${esc(q)}</button>`).join('')}</div>${a?`<div class="sep"></div><h3>${esc(s.question)}</h3><p style="margin:8px 0 13px">${esc(a.text)}</p><div class="actions">${a.trace?btn('trace/' + a.trace, 'View trace', 'trace'):''}${a.incident?btn('incidents/' + a.incident, 'Open case', 'case'):''}</div>`:''}</div></section>`;
}
export const renderPage = (v, s) => ({overview, map:serviceMap, traces, trace:traceDetail, compare, incidents, replay:replayLab, ledger, ask}[s.route] || overview)(v, s);
export function report(c, v){
  return [
    '# ' + lookupTitle(c),
    '',
    'Case ' + c.id,
    '',
    'Data source: ' + (v.source === 'replay'?'Simulated incident replay':'Live Jaeger collector'),
    'Opened (UTC): ' + stamp(c.opened),
    'Status: ' + c.status,
    'Suspected service: ' + c.root_cause,
    'Evidence trace: ' + c.evidence,
    'Service P95: ' + ms(c.p95),
    'Service error rate: ' + pct(c.error_rate),
    'Affected callers: ' + (c.affected_services || []).join(', '),
    'Recovery observed: ' + (c.recovered?stamp(c.recovered):'pending'),
    'Confirmed registry receipt: ' + (c.tx || 'none'),
    '',
    '## Investigation notes',
    '',
    ...c.notes.map(n => '- ' + stamp(n.at) + ' · ' + n.text),
    ''
  ].join('\n');
}
