import {names, library, replayView, liveView} from './metrics.mjs';
import {shellBar, renderPage, report} from './views.mjs';
import {esc, mountVisuals, empty, time} from './visuals.mjs';
const main = document.querySelector('main'), top = document.querySelector('#topbar'), side = document.querySelector('#sidebar'), scrim = document.querySelector('#scrim'), toastNode = document.querySelector('#toast');
function read(key, fallback){
  try{
    return JSON.parse(localStorage.getItem('cc-studio-2:' + key)) ?? fallback;
  } catch{
    return fallback;
  }
}
function write(key, value){
  try{
    localStorage.setItem('cc-studio-2:' + key, JSON.stringify(value));
    return true;
  } catch{
    return false;
  }
}
const mobile = matchMedia('(max-width:760px)');
const query = new URL(location.href).searchParams;
const newArchive = () => ({rows:[], next:null, cursors:[null], loading:false, error:''});
const defaultMotion = !matchMedia('(prefers-reduced-motion: reduce)').matches;
const s = {
  question:'',
  questionDraft:'',
  archive:newArchive(),
  route:'overview',
  args:[],
  mode:'replay',
  liveAllowed:false,
  scenario:query.get('replay') || read('scenario', 'sms-delay'),
  replay:null,
  sec:480,
  speed:4,
  playing:false,
  motion:read('motion', defaultMotion) && defaultMotion,
  menu:false,
  minutes:5,
  selected:'sms-service',
  q:'',
  outcome:'',
  filter:'',
  page:1,
  checked:[],
  span:null,
  extra:{},
  prefs:read('cases', {}),
  drafts:{},
  payload:null,
  error:'',
  busy:false,
  loadingTrace:false
};
const bundle = new Map(), allowedRoutes = new Set(['overview', 'map', 'traces', 'trace', 'compare', 'incidents', 'replay', 'ledger', 'ask']);
let generation = 0, liveSeq = 0, detailSeq = 0, archiveSeq = 0, searchTimer = 0, cleanup = () => {}, currentView = null, toastTask = 0, previous = '', playLast = performance.now();
const offlinePayload = () => ({now:Date.now(), traces:[], cases:[], source:{status:'offline'}, ledgerEnabled:false});
function toast(msg){
  clearTimeout(toastTask);
  toastNode.hidden = false;
  toastNode.textContent = msg;
  toastTask = setTimeout(() => toastNode.hidden = true, 3300);
}
function closeMenu(returnFocus = false){
  s.menu = false;
  side.inert = mobile.matches;
  document.body.classList.remove('nav-open');
  scrim.hidden = true;
  document.querySelector('.nav-toggle')?.setAttribute('aria-expanded', 'false');
  if (returnFocus)document.querySelector('.nav-toggle')?.focus();
}
function contextUrl(){
  const u = new URL(location.href);
  if (s.mode === 'replay' && s.replay){
    u.searchParams.set('replay', s.replay.id);
    u.searchParams.set('at', String(s.sec));
    u.searchParams.delete('source');
  }
 else if (s.mode === 'live'){
    u.searchParams.set('source', 'live');
    u.searchParams.delete('replay');
    u.searchParams.delete('at');
  }
  history.replaceState(null, '', u);
}
function view(){
  return s.mode === 'live'?liveView(s.payload || offlinePayload(), s.minutes):s.replay?replayView(s.replay, s.sec, s.minutes, s.prefs):null;
}
function draw(){
  cleanup();
  cleanup = () => {};
  const focused = document.activeElement, focusId = focused?.id, range = focusId === 'search' || focusId === 'case-note'?[focused.selectionStart, focused.selectionEnd]:null;
  const v = currentView = view(), bars = shellBar(s, v);
  if (side.innerHTML !== bars.sidebar)side.innerHTML = bars.sidebar;
  top.innerHTML = bars.top;
  side.inert = mobile.matches && !s.menu;
  document.documentElement.classList.toggle('theme-off', !s.motion);
  if (!v){
    main.innerHTML = s.error?`<div class="panel">${empty('Workspace could not open', s.error)}<div class="pager"><button class="btn" data-action="retry">Try again</button></div></div>`:'<div class="initial"><span class="spin"></span> Opening workspace…</div>';
    return;
  }
  let banner = '';
  if (s.mode === 'live'){
    const src = s.payload?.source ?? {};
    const statuses = {
      offline:'Collector unavailable. Cached traces are shown when available.',
      empty:'Collector connected. No recent completed requests.',
      partial:'Partial collection. Some service queries failed or reached the sample limit.',
      starting:'The collector is waiting for its first poll.'
    };
    if (statuses[v.state])banner += `<div class="strip" role="status">${esc(statuses[v.state])} ${src.lastSuccess?'Last successful poll ' + time(src.lastSuccess) + ' UTC.':''}</div>`;
    if (s.payload?.capped)banner += '<div class="strip">This view uses the latest 300 sampled traces from the last 15 minutes. Open Trace explorer for older retained requests.</div>';
  }
  if (s.error)banner += `<div class="strip">${esc(s.error)} <button class="choice" data-action="retry">Retry</button></div>`;
  main.innerHTML = banner + renderPage(v, s);
  const key = [s.mode, s.route, ...s.args].join('/');
  if (previous !== key){
    main.classList.remove('pane-enter');
    void main.offsetHeight;
    main.classList.add('pane-enter');
    if (previous){
      main.focus({preventScroll:true});
      window.scrollTo({top:0, behavior:'instant'});
    }
    previous = key;
  }
 else if (focusId){
    const newFocus = document.getElementById(focusId);
    if (newFocus && newFocus !== document.body){
      newFocus.focus({preventScroll:true});
      if (range)newFocus.setSelectionRange(...range);
    }
  }
  cleanup = mountVisuals(main, v, s.selected, s.motion && !matchMedia('(prefers-reduced-motion: reduce)').matches);
  document.title = (main.querySelector('h1')?.textContent || 'Workspace') + ' · CausaChain';
}
function route(){
  if (location.hash === '#workspace-content'){
    main.focus();
    return;
  }
  const parts = location.hash.slice(1).split('/');
  s.route = allowedRoutes.has(parts[0])?parts[0]:'overview';
  s.args = parts.slice(1).filter(Boolean);
  s.span = null;
  s.playing = false;
  closeMenu();
  draw();
  void getMissingTraces();
  if (s.route === 'traces' && s.mode === 'live')void readArchive();
}
async function json(url, options = {}){
  const controller = new AbortController(), timer = setTimeout(() => controller.abort(), 12000);
  try{
    const res = await fetch(url, {...options, signal:controller.signal, cache:'no-store'});
    if (!res.ok){
      let message = 'Request failed (' + res.status + ').';
      try{
        const body = await res.json();
        if (typeof body.detail === 'string')message = body.detail;
      } catch{}
      throw Error(message);
    }
    return await res.json();
  }
 finally{
    clearTimeout(timer);
  }
}
async function readArchive(){
  if (s.mode !== 'live' || s.route !== 'traces')return;
  const seq = ++archiveSeq;
  const params = new URLSearchParams({limit:'12'}), cursor = s.archive.cursors[s.page-1];
  if (cursor){
    params.set('before', cursor.before);
    params.set('trace_id', cursor.trace_id);
  }
  if (s.q.trim())params.set('q', s.q.trim());
  if (s.filter)params.set('service', s.filter);
  if (s.outcome)params.set('outcome', s.outcome);
  s.archive.loading = true;
  s.archive.error = '';
  if (!s.archive.rows.length)draw();
  try{
    const data = await json('./api/studio/traces?' + params);
    if (seq !== archiveSeq || s.mode !== 'live')return;
    s.archive.rows = data.traces;
    s.archive.next = data.next;
  }
 catch (e){
    if (seq !== archiveSeq || s.mode !== 'live')return;
    s.archive.rows = [];
    s.archive.next = null;
    s.archive.error = e.message;
  }
  if (seq === archiveSeq){
    s.archive.loading = false;
    if (s.route === 'traces')draw();
  }
}
function resetArchive(delay = 0){
  s.page = 1;
  if (s.mode === 'live'){
    archiveSeq++;
    clearTimeout(searchTimer);
    s.archive = newArchive();
    s.archive.loading = true;
    searchTimer = setTimeout(() => void readArchive(), delay);
  }
  draw();
}
async function getMissingTraces(){
  const seq = ++detailSeq;
  if (s.mode !== 'live' || !['trace', 'compare'].includes(s.route))return;
  const ids = s.args.filter(id => /^[a-f0-9]{16}(?:[a-f0-9]{16})?$/.test(id) && !s.extra[id] && !currentView?.all.some(t => t.id === id));
  if (!ids.length)return;
  s.loadingTrace = true;
  draw();
  try{
    await Promise.all(ids.map(async id => {
      const rec = await json('./api/studio/traces/' + id);
      if (seq === detailSeq)s.extra[id] = rec;
    }));
  }
 catch (e){
    if (seq === detailSeq)toast(e.message);
  }
 finally{
    if (seq === detailSeq){
      s.loadingTrace = false;
      draw();
    }
  }
}
async function refreshLive(foreground = false){
  if (s.mode !== 'live')return;
  const seq = ++liveSeq;
  if (foreground && !s.payload){
    s.payload = {...offlinePayload(), source:{status:'starting'}};
    draw();
  }
  try{
    const data = await json('./api/studio/snapshot');
    if (seq !== liveSeq || s.mode !== 'live')return;
    s.payload = data;
    s.error = '';
  }
 catch{
    if (seq !== liveSeq || s.mode !== 'live')return;
    const old = s.payload || offlinePayload();
    s.payload = {...old, source:{...old.source, status:'offline'}};
  }
  if (!['case-note', 'search', 'cursor'].includes(document.activeElement?.id) || foreground)draw();
  await getMissingTraces();
}
async function loadReplay(id, requested){
  const seq = ++generation;
  liveSeq++;
  detailSeq++;
  s.mode = 'replay';
  archiveSeq++;
  s.playing = false;
  s.error = '';
  s.loadingTrace = false;
  const meta = library.find(m => m.id === id) || library[0];
  try{
    let r = bundle.get(meta.id);
    if (!r){
      r = await json('./replays/' + meta.id + '.json');
      if (r.id !== meta.id || !Array.isArray(r.traces))throw Error('The replay file could not be read.');
      bundle.set(r.id, r);
    }
    if (seq !== generation)return;
    s.replay = r;
    s.scenario = r.id;
    s.sec = Math.max(0, Math.min(r.durationSec, requested == null || !Number.isFinite(Number(requested))?r.focusSec:Number(requested)));
    s.selected = r.target;
    s.page = 1;
    s.checked = [];
    s.extra = {};
    s.q = '';
    s.filter = '';
    s.outcome = '';
    write('scenario', r.id);
    contextUrl();
    draw();
  } catch (e){
    if (seq === generation){
      s.error = e.message;
      draw();
    }
  }
}
async function changeMode(mode){
  if (mode === 'live' && s.liveAllowed){
    generation++;
    s.mode = 'live';
    s.archive = newArchive();
    s.page = 1;
    s.playing = false;
    s.replay = null;
    s.checked = [];
    s.extra = {};
    s.q = '';
    s.filter = '';
    s.outcome = '';
    s.error = '';
    s.payload = null;
    contextUrl();
    await refreshLive(true);
    await readArchive();
  }
 else await loadReplay(s.scenario, null);
}
function go(hash){
  if (location.hash === '#' + hash)route();else location.hash = hash;
}
function setCursor(value, keepPlaying = false){
  s.sec = Math.max(0, Math.min(s.replay.durationSec, Math.round(Number(value))));
  if (!keepPlaying || s.sec === s.replay.durationSec)s.playing = false;
  contextUrl();
  draw();
}
async function triage(id, changes){
  if (s.busy)return;
  const c = currentView?.cases.find(item => item.id === id);
  if (!c)return;
  s.busy = true;
  try{
    if (s.mode === 'live'){
      await json('./api/studio/cases/' + encodeURIComponent(id), {method:'PATCH', headers:{'Content-Type':'application/json'}, body:JSON.stringify({...changes, revision:c.revision})});
      if (changes.note)delete s.drafts[id];
      await refreshLive(true);
    } else{
      const prefs = read('cases', {}), old = prefs[id] || {status:'open', revision:0, notes:[]};
      if (old.revision !== c.revision){
        s.prefs = prefs;
        throw Error('The case changed in another tab. Review it and try again.');
      }
      const next = {...old, revision:old.revision + 1};
      if (changes.note)next.notes = [...old.notes, {at:Date.now(), text:changes.note}].slice(-100);
      if (changes.status)next.status = changes.status;
      prefs[id] = next;
      if (!write('cases', prefs))throw Error('Browser storage is unavailable. Your change could not be saved.');
      s.prefs = prefs;
      if (changes.note)delete s.drafts[id];
      draw();
    }
    toast(changes.note?'Investigation note saved.':'Case status updated.');
  }
 catch (e){
    toast(e.message);
    if (s.mode === 'live')await refreshLive(true);else draw();
  } finally{
    s.busy = false;
  }
}
function download(id){
  const c = currentView.cases.find(c => c.id === id);
  if (!c)return;
  const a = document.createElement('a'), u = URL.createObjectURL(new Blob([report(c, currentView)], {type:'text/markdown;charset=utf-8'}));
  a.href = u;
  a.download = c.id + '-investigation.md';
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(u), 2000);
  toast('Investigation report downloaded.');
}
document.addEventListener('click', e => {
  const el = e.target.closest('button,a[data-action]');
  if (!el)return;
  const d = el.dataset;
  if (d.question){
    s.question = d.question;
    s.questionDraft = d.question;
    draw();
    return;
  }
  if (d.node || d.serviceOpen){
    s.selected = d.node || d.serviceOpen;
    if (s.route !== 'map')go('map');else draw();
    return;
  }
  if (d.filterService){
    s.filter = d.filterService;
    s.q = '';
    s.outcome = '';
    s.page = 1;
    s.archive = newArchive();
    go('traces');
    return;
  }
  if (d.span){
    s.span = d.span;
    draw();
    return;
  }
  if (d.scenario){
    void loadReplay(d.scenario, null);
    return;
  }
  if (d.seek !== undefined){
    setCursor(d.seek);
    return;
  }
  if (d.export){
    download(d.export);
    return;
  }
  switch (d.action){
 case 'menu':s.menu = !s.menu;scrim.hidden = !s.menu;document.body.classList.toggle('nav-open', s.menu);el.setAttribute('aria-expanded', String(s.menu));side.inert = !s.menu && mobile.matches;if (s.menu)side.querySelector('.nav-item.active')?.focus();break;
 case 'motion':s.motion = !s.motion;write('motion', s.motion);draw();break;
 case 'compare':if (s.checked.length === 2)go('compare/' + s.checked.join('/'));break;
 case 'prev':s.page--;if (s.mode === 'live')void readArchive();else draw();break;
 case 'next':if (s.mode === 'live'){
    if (!s.archive.next || s.archive.loading)break;
    s.archive.cursors[s.page] = s.archive.next;
    s.page++;
    void readArchive();
  } else{
    s.page++;
    draw();
  }break;
 case 'play':if (s.sec === s.replay.durationSec)s.sec = 0;s.playing = !s.playing;playLast = performance.now();draw();break;
 case 'refresh':void refreshLive(true);break;case 'to-replay':void changeMode('replay');break;
 case 'retry':s.mode === 'live'?void refreshLive(true):void loadReplay(s.scenario, null);break;
 }
});
document.addEventListener('change', e => {
  const el = e.target;
  if (el.dataset.pick){
    s.checked = el.checked?[...new Set([...s.checked, el.dataset.pick])].slice(0, 2):s.checked.filter(id => id !== el.dataset.pick);
    draw();
    return;
  }
  switch (el.id){
 case 'mode':void changeMode(el.value);break;
 case 'window':s.minutes = Number(el.value);draw();break;
 case 'filter':s.filter = el.value;resetArchive();break;
 case 'outcome':s.outcome = el.value;resetArchive();break;
 case 'speed':s.speed = Number(el.value);break;
 case 'cursor':setCursor(el.value);break;
 case 'case-status':void triage(el.dataset.case, {status:el.value});break;
 }
});
document.addEventListener('input', e => {
  if (e.target.id === 'question')s.questionDraft = e.target.value;
  if (e.target.id === 'search'){
    s.q = e.target.value;
    resetArchive(190);
  }
  if (e.target.id === 'case-note')s.drafts[e.target.closest('form').dataset.case] = e.target.value;
  if (e.target.id === 'cursor'){
    s.playing = false;
    const label = e.target.closest('.body').querySelector('.mono');
    if (label)label.textContent = Math.floor(e.target.value/60) + ':' + String(e.target.value%60).padStart(2, '0') + ' / 12:00';
  }
});
document.addEventListener('submit', e => {
  if (e.target.id === 'evidence-form'){
    e.preventDefault();
    s.question = document.getElementById('question').value.trim();
    draw();
    return;
  }
  if (e.target.id === 'note-form'){
    e.preventDefault();
    const note = document.querySelector('#case-note').value.trim();
    if (note)void triage(e.target.dataset.case, {note});
  }
});
scrim.addEventListener('click', () => closeMenu(true));
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && s.menu)closeMenu(true);
});
mobile.addEventListener('change', () => closeMenu());
window.addEventListener('hashchange', route);
window.addEventListener('storage', e => {
  if (e.key === 'cc-studio-2:cases'){
    s.prefs = read('cases', {});
    draw();
  }
});
matchMedia('(prefers-reduced-motion: reduce)').addEventListener('change', e => {
  if (e.matches)s.motion = false;
  draw();
});
setInterval(() => {
  if (s.playing && s.mode === 'replay' && !document.hidden){
    const elapsed = Math.floor((performance.now()-playLast)/1000);
    if (elapsed >= 1){
      playLast += 1000 * elapsed;
      setCursor(s.sec + elapsed * s.speed, true);
    }
  }
}, 300);
document.addEventListener('visibilitychange', () => {
  playLast = performance.now();
});
setInterval(() => {
  if (s.mode === 'live' && !document.hidden){
    void refreshLive();
    if (s.page === 1 && s.route === 'traces' && document.activeElement?.id !== 'search')void readArchive();
  }
}, 15000);
async function init(){
  route();
  try{
    s.liveAllowed = (await json('./runtime.json')).live === true;
  } catch{
    s.liveAllowed = false;
  }
  if (query.get('source') === 'live' && s.liveAllowed)await changeMode('live');else await loadReplay(s.scenario, query.get('at'));
}
void init();
