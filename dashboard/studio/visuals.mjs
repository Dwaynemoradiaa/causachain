import {names, links, signal} from './metrics.mjs';
import {icon, svcIcon} from './icons.mjs';
export const esc = x => String(x ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'}[c]));
export const ms = x => x == null?'—':x >= 1000?(x/1000).toFixed(x >= 10000?1:2) + ' s':Math.round(x) + ' ms';
export const pct = x => x == null?'—':(x * 100).toFixed(1) + '%';
export const time = x => x == null?'—':new Date(x).toLocaleTimeString('en-GB', {hour12:false, timeZone:'UTC'});
export const stamp = x => x == null?'—':new Date(x).toISOString().replace('T', ' ').slice(0, 19) + ' UTC';
export const sec = x => Math.floor(x/60) + ':' + String(Math.floor(x%60)).padStart(2, '0');
export const empty = (title, msg) =>`<div class="empty"><span class="tile muted">${icon('focus', 22)}</span><strong>${esc(title)}</strong><p>${esc(msg)}</p></div>`;
export const pill = (v, t) =>`<span class="pill ${esc(t)}"><i></i>${esc(v)}</span>`;
const nodes = {
  'api-gateway':[11, 45],
  'auth-service':[36, 16],
  'order-service':[36, 65],
  'user-service':[61, 10],
  'payment-service':[61, 30],
  'restaurant-service':[61, 50],
  'notification-service':[61, 70],
  'delivery-service':[61, 90],
  'inventory-service':[87, 50],
  'sms-service':[87, 70],
  'location-service':[87, 90]
};
function stateOf(v, id){
  if (v.state === 'offline' || v.state === 'starting')return 'unknown';
  return signal(v.stats.svc[id], v.baseline.svc[id]);
}
export function mapPanel(v, selected, expanded = false){
  const nodesHtml = Object.entries(nodes).map(([id, [x, y]]) => {
    const st = stateOf(v, id);
    const isTarget = v.cases.some(c => c.root_cause === id && !c.recovered) && st !== 'unknown';
    return `<button class="node ${st} ${isTarget?'hot':''} ${selected === id?'selected':''}" style="left:${x}%;top:${y}%" data-node="${id}" aria-pressed="${selected === id}" aria-label="${esc(names[id])}, ${st === 'normal'?'reporting':st}. Inspect service"><i class="node-state"></i>${icon(svcIcon[id], 15)}<span>${esc(names[id])}</span></button>`;
  }).join('');
  return `<section class="panel topology"><div class="panel-head"><div class="headed"><span class="tile violet">${icon('network', 20)}</span><div><h2>Service map</h2><small>Checkout dependencies</small></div></div>${expanded?'':`<a class="quiet" href="#map" aria-label="Expand service map">${icon('focus', 17)}<span>Expand</span></a>`}</div><div class="mapbox"><div class="map-scroll"><div class="map-plane"><canvas class="wire" aria-hidden="true"></canvas>${nodesHtml}</div></div><div class="map-caption"><span><i class="line"></i>Observed</span><span><i class="line dash"></i>Configured only</span></div></div><div class="map-foot"><div class="legend"><span><i class="dot healthy"></i>Reporting</span><span><i class="dot bad"></i>Degraded</span><span><i class="dot gray"></i>No signal</span></div><small>Select a service</small></div></section>`;
}
export function servicePanel(v, id){
  const r = v.stats.svc[id], status = stateOf(v, id);
  const parents = links.filter(([, to]) => to === id).map(([from]) => names[from]).join(', ') || 'Entry point';
  return `<section class="panel"><div class="panel-head"><div class="headed"><span class="tile violet">${icon(svcIcon[id], 20)}</span><div><h2>${esc(names[id])}</h2><small>${esc(id)}</small></div></div>${pill(status === 'normal'?'Reporting':status === 'unknown'?'No signal':'Degraded', status === 'normal'?'green':status === 'degraded'?'amber':'neutral')}</div><div class="body"><dl class="facts"><div><dt>Server spans</dt><dd>${r?.count ?? 0}</dd></div><div><dt>P95 latency</dt><dd>${ms(r?.p95)}</dd></div><div><dt>Span errors</dt><dd>${pct(r?.errorRate)}</dd></div><div><dt>Called by</dt><dd>${esc(parents)}</dd></div></dl><div class="actions"><button class="btn" data-filter-service="${id}">${icon('trace', 16)}See traces</button>${r?`<a class="btn quiet-border" href="#trace/${r.evidence.id}">Inspect example</a>`:''}</div></div></section>`;
}
function canvasFrame(canvas, fn){
  const dpr = Math.min(devicePixelRatio || 1, 2), rect = canvas.getBoundingClientRect();
  if (!rect.width || !rect.height)return;
  const w = rect.width, h = rect.height;
  if (canvas.width !== Math.round(w * dpr) || canvas.height !== Math.round(h * dpr)){
    canvas.width = Math.round(w * dpr);
    canvas.height = Math.round(h * dpr);
  }
  const ctx = canvas.getContext('2d');
  if (!ctx)return;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, w, h);
  fn(ctx, w, h);
}
export function mountVisuals(root, view, selected, motion){
  const wire = root.querySelector('canvas.wire'), charts = [...root.querySelectorAll('canvas[data-chart]')];
  let frame = 0, alive = true;
  function drawWire(now){
    if (!wire)return;
    canvasFrame(wire, (c, w, h) => {
      for (const [from, to] of links){
        const a = nodes[from], b = nodes[to], observed = view.stats.edges.has(from + '|' + to), hot = observed && stateOf(view, to) === 'degraded', sel = from === selected || to === selected;
        const x = a[0] * w/100, y = a[1] * h/100, X = b[0] * w/100, Y = b[1] * h/100, m = (x + X)/2;
        c.beginPath();
        c.moveTo(x, y);
        c.bezierCurveTo(m, y, m, Y, X, Y);
        c.strokeStyle = !observed?'#4b455d':hot?'#ed9b73':sel?'#b49aff':'#82739f';
        c.lineWidth = hot || sel?1.8:1.2;
        c.setLineDash(observed?[]:[3, 5]);
        c.stroke();
        c.setLineDash([]);
        if (observed && motion){
          const t = (now/4200 + (a[1] + b[0])/59)%1, u = 1-t, px = u**3 * x + 3 * u * u * t * m + 3 * u * t * t * m + t**3 * X, py = (u**3 + 3 * u * u * t) * y + (3 * u * t * t + t**3) * Y;
          c.beginPath();
          c.arc(px, py, hot?2.8:2, 0, Math.PI * 2);
          c.fillStyle = hot?'#ffc191':'#b6a6ed';
          c.fill();
        }
      }
    });
  }
  function drawChart(canvas){
    const key = canvas.dataset.chart, large = key === 'timeline', isErr = key === 'error';
    const data = view.bins.map(b => key === 'count'?b.count:key === 'services'?b.services:isErr?(b.total?100 * b.errors/b.total:null):b.p95);
    canvasFrame(canvas, (c, w, h) => {
      const color = key === 'count'?'#7651df':isErr?'#c27736':key === 'services'?'#169585':'#8657e7';
      const p = large?6:2, vals = data.filter(v => v != null);
      if (!vals.length)return;
      const max = Math.max(...vals, large?20:1) * 1.1;
      const points = data.map((v, i) => v == null?null:[p + i * (w-2 * p)/Math.max(1, data.length-1), h-p-v/max * (h-2 * p)]);
      if (large){
        c.strokeStyle = '#e7e3ef';
        c.setLineDash([3, 4]);
        for (let k = 0;k <= 3;k++){
          let y = p + (h-2 * p) * k/3;
          c.beginPath();
          c.moveTo(0, y);
          c.lineTo(w, y);
          c.stroke();
        }
        c.setLineDash([]);
      }
      let part = [];
      function paint(){
        if (!part.length)return;
        c.beginPath();
        c.moveTo(...part[0]);
        for (let j = 1;j < part.length;j++){
          const a = part[j-1], b = part[j];
          c.bezierCurveTo((a[0] + b[0])/2, a[1], (a[0] + b[0])/2, b[1], ...b);
        }
        c.strokeStyle = color;
        c.lineWidth = large?2.7:1.9;
        c.stroke();
        const gradient = c.createLinearGradient(0, 0, 0, h);
        gradient.addColorStop(0, 'rgba(134,91,224,.21)');
        gradient.addColorStop(1, 'rgba(134,91,224,0)');
        c.lineTo(part.at(-1)[0], h);
        c.lineTo(part[0][0], h);
        c.closePath();
        c.fillStyle = gradient;
        c.fill();
        if (part.length === 1){
          c.beginPath();
          c.arc(...part[0], 2, 0, Math.PI * 2);
          c.fillStyle = color;
          c.fill();
        }
        part = [];
      }
      for (const pt of points){
        if (pt)part.push(pt);else paint();
      }
      paint();
    });
  }
  const redraw = () => {
    drawWire(0);
    charts.forEach(drawChart);
  };
  const observer = new ResizeObserver(redraw);
  if (wire)observer.observe(wire);
  charts.forEach(x => observer.observe(x));
  redraw();
  function loop(now){
    if (!alive)return;
    if (!document.hidden)drawWire(now);
    frame = requestAnimationFrame(loop);
  }
  if (wire && motion)frame = requestAnimationFrame(loop);
  return () => {
    alive = false;
    observer.disconnect();
    cancelAnimationFrame(frame);
  };
}
