"""CausaChain live incident service. Run one collector per SQLite volume."""
import asyncio
import contextlib
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from typing import Literal
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from pydantic import BaseModel, Field

try:
    from .store import Store
    from .telemetry import SERVICES, CONFIGURED, TRACE_ID, aggregate, normalize_trace, merge_trace, rank_incidents
    from .web3_connector import ledger_enabled, log_incident_onchain
except ImportError:
    from store import Store
    from telemetry import SERVICES, CONFIGURED, TRACE_ID, aggregate, normalize_trace, merge_trace, rank_incidents
    from web3_connector import ledger_enabled, log_incident_onchain

log = logging.getLogger("causachain.collector")
def millis():
    return time.time_ns() // 1_000_000

class Collector:
    def __init__(self, db, client, cache=None):
        self.db, self.client = db, client
        self.stats, self.graph = {}, {}
        self.state = dict(status="starting", lastAttempt=None, lastSuccess=None, failedServices=[], capped=False)
        saved=db.collection() or {}
        self.state.update(saved.get("source",{}))
        self.since = None
        self.cache=cache
        self.registry_tasks=set()
        self.registry_lock=asyncio.Lock()

    async def tick(self, now):
        gate = asyncio.Semaphore(3)
        start = max(now-900_000, (self.since or now-900_000)-60_000)
        async def fetch(service):
            async with gate:
                res = await self.client.get("/api/traces", params=dict(service=service, start=start*1000, end=now*1000, limit=120))
                res.raise_for_status()
                body=res.json()
                if not isinstance(body.get("data"),list) or body.get("errors"):
                    raise ValueError("Invalid collector response")
                return body["data"]
        responses=await asyncio.gather(*(fetch(s) for s in SERVICES),return_exceptions=True)
        failed, merged, capped=[], {}, False
        for service, response in zip(SERVICES,responses):
            if isinstance(response,Exception):
                failed.append(service)
                continue
            capped |= len(response)>=120
            for raw in response:
                if not isinstance(raw,dict) or not isinstance(raw.get("traceID"),str):
                    continue
                # Normalize each response separately: processID aliases are response-local.
                trace=normalize_trace(raw)
                if trace:
                    existing=merged.get(trace["id"])
                    merged[trace["id"]]=merge_trace(existing,trace) if existing else trace
        ok=len(failed)<len(SERVICES)
        if ok:
            await asyncio.to_thread(self.db.ingest, list(merged.values()), now)
        recent,truncated=await asyncio.to_thread(self.db.window,now-90_000,now,1200)
        refs,base_capped=await asyncio.to_thread(self.db.window,now-900_000,now-90_001,4000)
        self.stats,self.graph=aggregate(recent)
        baseline,_=aggregate(refs)
        if ok:
            findings=rank_incidents(self.stats,baseline,self.graph,float(os.getenv("ANOMALY_THRESHOLD","2.5")))
            new=await asyncio.to_thread(self.db.record,findings,self.stats,now,not (failed or capped or truncated or base_capped))
            if findings and self.cache is not None:
                try: await self.cache.set("latest_incident",json.dumps(findings[0]),ex=300)
                except Exception: log.warning("Incident cache unavailable")
            if ledger_enabled():
                for cid,f in new:
                    txn=asyncio.create_task(self.save_receipt(cid,f))
                    self.registry_tasks.add(txn)
                    txn.add_done_callback(self.registry_tasks.discard)
            if not failed: self.since=now
        status="offline" if not ok else "partial" if failed or capped or truncated or base_capped else "ready" if recent else "empty"
        self.state=dict(status=status,lastAttempt=now,lastSuccess=now if ok else self.state["lastSuccess"],
                        failedServices=failed,capped=bool(capped or truncated or base_capped))

        self.state["ledgerEnabled"]=ledger_enabled()
        await asyncio.to_thread(self.db.save_collection,self.state,self.stats,self.graph)

    async def save_receipt(self,cid,finding):
        async with self.registry_lock:
            tx=await log_incident_onchain(finding)
            if tx: await asyncio.to_thread(self.db.receipt,cid,tx)

    async def run(self):
        interval=max(3,int(os.getenv("POLL_INTERVAL_SECONDS","15")))
        while True:
            try: await self.tick(millis())
            except Exception:
                log.exception("Collection failed")
                self.state={**self.state,"status":"offline","lastAttempt":millis()}
                with contextlib.suppress(Exception): await asyncio.to_thread(self.db.save_collection,self.state,self.stats,self.graph)
            await asyncio.sleep(interval)

@asynccontextmanager
async def collector_session():
    db=Store(os.getenv("CC_DB_PATH","./state/causachain.sqlite"))
    jaeger=os.getenv("JAEGER_URL","http://jaeger:16686")
    local=urlsplit(jaeger).hostname in {"jaeger","127.0.0.1","localhost","::1"}
    async with httpx.AsyncClient(base_url=jaeger,timeout=5,trust_env=not local) as client:
        cache=None
        if os.getenv("REDIS_URL"):
            try:
                import redis.asyncio as redis
                cache=redis.from_url(os.environ["REDIS_URL"],decode_responses=True,socket_connect_timeout=1,socket_timeout=1)
            except ImportError: log.info("Optional Redis cache unavailable")
        collector=Collector(db,client,cache)
        task=asyncio.create_task(collector.run())
        try: yield collector
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError): await task
            for txn in list(collector.registry_tasks): txn.cancel()
            if collector.registry_tasks: await asyncio.gather(*collector.registry_tasks,return_exceptions=True)
            if cache: await cache.aclose()

@asynccontextmanager
async def lifespan(application):
    if os.getenv("CC_ROLE","combined")=="api":
        application.state.db=Store(os.getenv("CC_DB_PATH","./state/causachain.sqlite"))
        yield
    else:
        async with collector_session() as collector:
            application.state.db=collector.db
            yield

app=FastAPI(title="CausaChain Incident Studio",version="2.0",lifespan=lifespan)
app.add_middleware(GZipMiddleware,minimum_size=1200)
def database(): return app.state.db

def collection():
    saved=database().collection() or dict(source=dict(status="starting",lastAttempt=None,lastSuccess=None,
                                      failedServices=[],capped=False),stats={},graph={})
    last=saved["source"].get("lastAttempt")
    if last and millis()-last>max(60_000,4000*int(os.getenv("POLL_INTERVAL_SECONDS","15"))):
        saved["source"]["status"]="offline"
    return saved

@app.get("/health")
def health():
    source=collection()["source"]
    return {"status":source["status"],"last_run":source["lastSuccess"]}
@app.get("/api/status")
def status():
    saved=collection()
    return {"status":saved["source"]["status"],"last_run":saved["source"]["lastSuccess"],"service_stats":saved["stats"]}
@app.get("/api/graph")
def graph(): return {"graph":collection()["graph"],"configured":CONFIGURED}
@app.get("/api/services")
def services():
    rows=[]
    saved=collection()
    for svc in SERVICES:
        s=saved["stats"].get(svc)
        state="unknown" if not s or saved["source"]["status"]=="offline" else ("warning" if s["error_rate"]>=.1 or s["p95_latency"]>1000 else "ok")
        rows.append(dict(name=svc,status=state,latency_ms=s["mean_latency"] if s else None,error_rate=s["error_rate"] if s else None))
    return {"services":rows}
@app.get("/api/incidents")
def incidents(): return {"incidents":database().list_cases()}
@app.get("/api/incidents/latest")
def latest(): return {"incident":next(iter(database().list_cases(1)),None)}
@app.get("/api/studio/snapshot")
def snapshot():
    db=database()
    clock=millis()
    rows,capped=db.window(clock-900_000,clock,300)
    source=collection()["source"]
    return dict(now=clock,source=source,traces=rows,capped=capped,limit=300,
                cases=db.list_cases(),ledgerEnabled=source.get("ledgerEnabled",False))
@app.get("/api/studio/traces")
def trace_page(limit:int=Query(50,ge=1,le=100),before:int|None=None,trace_id:str|None=None,service:str|None=None,
               outcome:Literal["success","error","span"]|None=None,q:str=Query("",max_length=100)):
    if service and service not in SERVICES: raise HTTPException(422,"Unknown service.")
    if (before is None)!=(trace_id is None) or trace_id is not None and not TRACE_ID.fullmatch(trace_id):
        raise HTTPException(400,"Trace cursor needs both a timestamp and trace ID.")
    rows,more=database().trace_page(limit,before,trace_id,service,outcome,q)
    return {"traces":rows,"next":{"before":rows[-1]["start"],"trace_id":rows[-1]["id"]} if more else None}
@app.get("/api/studio/traces/{tid}")
def trace_detail(tid:str):
    row=database().trace(tid) if TRACE_ID.fullmatch(tid) else None
    if not row: raise HTTPException(404,"Trace unavailable or outside retention.")
    return row

class Triage(BaseModel):
    revision:int=Field(ge=0)
    status:Literal["open","acknowledged","resolved"]|None=None
    note:str=Field(default="",max_length=1600)
@app.patch("/api/studio/cases/{cid}")
def update_case(cid:str,change:Triage):
    if not (change.status or change.note.strip()): raise HTTPException(422,"Enter a note or choose a status.")
    try: revision=database().triage(cid,change.status,change.note.strip(),change.revision,millis())
    except KeyError: raise HTTPException(404,"Case unavailable.")
    except ValueError as exc: raise HTTPException(409,str(exc))
    return {"id":cid,"revision":revision}
