"""Normalize Jaeger query results to service spans and rank dependency evidence."""
from collections import defaultdict, deque
from math import ceil, isfinite
from statistics import mean, pstdev
import re

SERVICES = ("api-gateway", "order-service", "payment-service", "restaurant-service",
            "auth-service", "user-service", "notification-service", "sms-service",
            "delivery-service", "inventory-service", "location-service")
CONFIGURED = {
    "api-gateway": ["auth-service", "order-service", "restaurant-service"],
    "order-service": ["payment-service", "restaurant-service", "notification-service", "delivery-service"],
    "auth-service": ["user-service"], "restaurant-service": ["inventory-service"],
    "delivery-service": ["location-service"], "notification-service": ["sms-service"],
}
TRACE_ID = re.compile(r'^[0-9a-f]{16}(?:[0-9a-f]{16})?$')
SPAN_ID = re.compile(r'^[0-9a-f]{16}$')

def numeric(value):
    try:
        n = float(value)
        return n if isfinite(n) and n >= 0 else None
    except (TypeError, ValueError):
        return None

def percentile(values, quantile=.95):
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, ceil(quantile * len(ordered)) - 1)]

def _tags(raw):
    return {entry['key']: entry.get('value') for entry in raw.get('tags', [])
            if isinstance(entry, dict) and isinstance(entry.get('key'), str)}

def normalize_trace(raw):
    """Keep one SERVER span per handled request, bridging internal/HTTPX client spans."""
    tid = str(raw.get('traceID', '')).lower()
    if not TRACE_ID.fullmatch(tid):
        return None
    processes = raw.get('processes') or {}
    items = {}
    for span in raw.get('spans') or []:
        if not isinstance(span, dict):
            continue
        sid = str(span.get('spanID', '')).lower()
        if not SPAN_ID.fullmatch(sid):
            continue
        refs = [ref for ref in (span.get('references') or []) if isinstance(ref, dict)]
        parent = next((str(ref.get('spanID','')).lower() for ref in refs
                       if ref.get('refType')=='CHILD_OF' and str(ref.get('traceID',tid)).lower()==tid), None)
        svc = (processes.get(span.get('processID'), {}) or span.get('process') or {}).get('serviceName')
        items[sid] = (span, parent, svc, _tags(span))
    chosen = {}
    for sid,(span,parent,svc,tags) in items.items():
        if svc not in SERVICES:
            continue
        kind = str(tags.get('span.kind','')).lower()
        http_code = numeric(tags.get('http.response.status_code', tags.get('http.status_code')))
        if kind != 'server' and (kind or http_code is None):
            continue
        op = str(span.get('operationName') or 'request')[:120]
        route = str(tags.get('http.route', '')).rstrip('/')
        if route == '/health' or op.rstrip('/').split(' ')[-1]=='/health':
            continue
        start, duration = numeric(span.get('startTime')), numeric(span.get('duration'))
        if start is None or duration is None:
            continue
        error = (str(tags.get('error','')).lower() in ('true','1') or
                 str(tags.get('otel.status_code','')).upper() in ('ERROR','2') or
                 http_code is not None and http_code>=500)
        chosen[sid] = dict(id=sid, parent=parent, service=svc, operation=op, start=start/1000,
                           duration=round(duration/1000,3), error=bool(error),
                           status=int(http_code) if http_code is not None else None)
    if not chosen:
        return None
    start = min(row['start'] for row in chosen.values())
    for row in chosen.values():
        parent = row['parent']
        seen = {row['id']}
        while parent and parent not in chosen and parent in items and parent not in seen:
            seen.add(parent)
            parent = items[parent][1]
        row['parent'] = parent if parent in chosen and parent not in seen else None
        row['offset'] = round(row.pop('start')-start,3)
    spans = sorted(chosen.values(), key=lambda row:(row['offset'],-row['duration'],row['id']))
    root = next((s for s in spans if s['service']=='api-gateway' and not s['parent']),
                next((s for s in spans if not s['parent']),spans[0]))
    return dict(id=tid, start=int(start), duration=round(max(s['offset']+s['duration'] for s in spans),3),
                operation=root['operation'], error=root['error'], spans=spans)

def downstream(graph, service):
    seen = {service}
    pending = deque([service])
    while pending:
        for child in graph.get(pending.popleft(), ()):
            if child not in seen:
                seen.add(child)
                pending.append(child)
    return seen-{service}

def aggregate(traces):
    durations = defaultdict(list)
    errors = defaultdict(int)
    graph = {name:set() for name in SERVICES}
    examples = defaultdict(list)
    for trace in traces:
        by_id = {span['id']: span for span in trace['spans']}
        for span in by_id.values():
            svc = span['service']
            durations[svc].append(span['duration'])
            errors[svc] += int(span['error'])
            examples[svc].append((span['error'],span['duration'],trace['id']))
            parent = by_id.get(span['parent'])
            if parent and parent['service'] != svc:
                graph[parent['service']].add(svc)
    stats = {}
    for svc, values in durations.items():
        stats[svc] = dict(mean_latency=round(mean(values),2),p95_latency=round(percentile(values),2),
                          std_latency=round(max(10.,pstdev(values)),2),error_rate=errors[svc]/len(values),
                          request_count=len(values),evidence=max(examples[svc])[2])
    return stats,{k:sorted(v) for k,v in graph.items()}

def rank_incidents(stats, baseline, graph, threshold=2.5):
    abnormal = {}
    for svc,row in stats.items():
        if row['request_count']<3:
            continue
        base=baseline.get(svc,{})
        z = ((row['mean_latency']-base['mean_latency'])/max(10.,base['std_latency'])
             if base.get('request_count',0)>=3 else None)
        if row['error_rate']>=.1 or z is not None and z>=threshold:
            abnormal[svc] = z
    results=[]
    for svc,z in abnormal.items():
        # Leaf candidates with degraded callers are stronger than propagated symptoms.
        if downstream(graph,svc) & abnormal.keys():
            continue
        callers=sorted(other for other in abnormal if svc in downstream(graph,other))
        results.append(dict(root_cause=svc,confidence=round((1+len(callers))/len(abnormal),3),
                            affected_services=callers,anomalous_services=sorted(abnormal),
                            evidence=stats[svc]['evidence'], z_score=round(z,2) if z is not None else None,
                            error_rate=round(stats[svc]['error_rate'],3),p95=stats[svc]['p95_latency']))
    return sorted(results,key=lambda row:(-row['confidence'],-row['error_rate'],row['root_cause']))

def merge_trace(old, new):
    """Combine late span fragments while preserving earlier parent and status evidence."""
    if old == new: return old
    start=min(old['start'],new['start'])
    indexed={}
    for capture in (old,new):
        for item in capture['spans']:
            span=dict(item)
            span['offset']=round(capture['start']-start+span['offset'],3)
            prev=indexed.get(span['id'])
            if prev:
                span['parent']=span['parent'] or prev['parent']
                span['status']=span['status'] if span['status'] is not None else prev['status']
                span['error']=span['error'] or prev['error']
                span['duration']=max(span['duration'],prev['duration'])
            indexed[span['id']]=span
    spans=sorted(indexed.values(),key=lambda s:(s['offset'],-s['duration'],s['id']))
    root=next((s for s in spans if s['service']=='api-gateway' and not s['parent']),
              next((s for s in spans if not s['parent']),spans[0]))
    return dict(id=old['id'],start=start,duration=round(max(s['offset']+s['duration'] for s in spans),3),
                operation=root['operation'],error=root['error'],spans=spans)
