"""SQLite trace retention and incident triage. Every write is a transaction."""
import json
import secrets
import sqlite3
from contextlib import contextmanager
from pathlib import Path

try:
    from .telemetry import merge_trace
except ImportError:
    from telemetry import merge_trace

class Store:
    def __init__(self,path):
        self.path=Path(path)
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS collection(id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS traces(id TEXT PRIMARY KEY, start INTEGER NOT NULL,
                  duration REAL NOT NULL, error INTEGER NOT NULL, operation TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS trace_page ON traces(start DESC,id DESC);
                CREATE TABLE IF NOT EXISTS cases(id TEXT PRIMARY KEY, target TEXT NOT NULL, opened INTEGER NOT NULL,
                  seen INTEGER NOT NULL, last_evidence TEXT NOT NULL, evidence TEXT NOT NULL, recovered INTEGER,
                  status TEXT NOT NULL DEFAULT 'open', notes TEXT NOT NULL DEFAULT '[]', revision INTEGER NOT NULL DEFAULT 0);
                CREATE INDEX IF NOT EXISTS case_active ON cases(target,recovered);
                CREATE UNIQUE INDEX IF NOT EXISTS case_one_active ON cases(target) WHERE recovered IS NULL;
                CREATE TABLE IF NOT EXISTS case_evidence(case_id TEXT PRIMARY KEY, trace_id TEXT NOT NULL, payload TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS pinned_trace ON case_evidence(trace_id);
                CREATE TABLE IF NOT EXISTS trace_services(trace_id TEXT NOT NULL REFERENCES traces(id) ON DELETE CASCADE,
                  service TEXT NOT NULL, errors INTEGER NOT NULL, PRIMARY KEY(trace_id,service));
                CREATE INDEX IF NOT EXISTS service_trace ON trace_services(service,trace_id);
                CREATE TABLE IF NOT EXISTS receipts(case_id TEXT PRIMARY KEY, tx TEXT NOT NULL);
            """)

    @contextmanager
    def connect(self):
        db=sqlite3.connect(self.path,timeout=10)
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            with db:
                yield db
        finally:
            db.close()

    def ingest(self, traces, now):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for trace in traces:
                previous=db.execute('SELECT payload FROM traces WHERE id=?',(trace['id'],)).fetchone()
                if previous:
                    old=json.loads(previous[0])
                    if old==trace: continue
                    trace=merge_trace(old,trace)
                    if old==trace: continue
                payload=json.dumps(trace,separators=(',',':'))
                db.execute("""INSERT INTO traces VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET
                    start=excluded.start,duration=excluded.duration,error=excluded.error,
                    operation=excluded.operation,payload=excluded.payload""",
                    (trace['id'],trace['start'],trace['duration'],trace['error'],trace['operation'],payload))
                service_errors={}
                for span in trace['spans']:
                    service_errors[span['service']]=service_errors.get(span['service'],0)+int(span['error'])
                db.executemany("""INSERT INTO trace_services VALUES(?,?,?) ON CONFLICT(trace_id,service)
                     DO UPDATE SET errors=excluded.errors""",[(trace['id'],k,n) for k,n in service_errors.items()])
            db.execute('DELETE FROM traces WHERE start < ?', (now-86_400_000,))
            # Retain at most 50,000 traces even under a burst of traffic.
            cutoff=db.execute('SELECT start,id FROM traces ORDER BY start DESC,id DESC LIMIT 1 OFFSET 49999').fetchone()
            if cutoff:
                db.execute('DELETE FROM traces WHERE (start,id)<(?,?)',tuple(cutoff))

    def window(self,start,end,limit):
        with self.connect() as db:
            rows=db.execute('SELECT payload FROM traces WHERE start>=? AND start<=? ORDER BY start DESC,id DESC LIMIT ?',
                            (start,end,limit+1)).fetchall()
        return [json.loads(r[0]) for r in reversed(rows[:limit])],len(rows)>limit

    def trace_page(self,limit,before=None,trace_id=None,service=None,outcome=None,query=None):
        where,params=[],[]
        if before is not None:
            where.append('(t.start,t.id)<(?,?)')
            params.extend((before,trace_id))
        if service:
            where.append('EXISTS(SELECT 1 FROM trace_services s WHERE s.trace_id=t.id AND s.service=?)')
            params.append(service)
        has_error='EXISTS(SELECT 1 FROM trace_services s WHERE s.trace_id=t.id AND s.errors>0)'
        if outcome=='span': where.append(has_error)
        if outcome in ('error','success'):
            where.append('t.error=?')
            params.append(int(outcome=='error'))
        if query:
            where.append("""(instr(t.id,?)>0 OR instr(lower(t.operation),?)>0 OR EXISTS
                (SELECT 1 FROM trace_services s WHERE s.trace_id=t.id AND instr(s.service,?)>0))""")
            params.extend([query.strip().lower()]*3)
        clauses=' WHERE '+' AND '.join(where) if where else ''
        with self.connect() as db:
            rows=db.execute('SELECT t.id,t.start,t.duration,t.error,t.operation,'+has_error+' AS hasSpanError FROM traces t'
                        +clauses+' ORDER BY t.start DESC,t.id DESC LIMIT ?',[*params,limit+1]).fetchall()
        return [dict(x) for x in rows[:limit]],len(rows)>limit

    def trace(self,tid):
        with self.connect() as db:
            row=db.execute('SELECT payload FROM traces WHERE id=?',(tid,)).fetchone()
            if not row:
                row=db.execute('SELECT payload FROM case_evidence WHERE trace_id=? LIMIT 1',(tid,)).fetchone()
            return json.loads(row[0]) if row else None

    def record(self, findings, stats, now, complete):
        created=[]
        active={f['root_cause'] for f in findings}
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            for f in findings:
                svc=f['root_cause']
                old=db.execute('SELECT id,last_evidence FROM cases WHERE target=? AND recovered IS NULL',(svc,)).fetchone()
                payload=json.dumps(f,separators=(',',':'))
                if old:
                    cid=old['id']
                    db.execute('UPDATE cases SET seen=?,last_evidence=?,evidence=? WHERE id=?',(now,f['evidence'],payload,old['id']))
                else:
                    cid='CC-'+secrets.token_hex(5).upper()
                    db.execute('INSERT INTO cases(id,target,opened,seen,last_evidence,evidence) VALUES(?,?,?,?,?,?)',
                               (cid,svc,now,now,f['evidence'],payload))
                    created.append((cid,f))
                db.execute("""INSERT OR REPLACE INTO case_evidence(case_id,trace_id,payload)
                              SELECT ?,id,payload FROM traces WHERE id=?""",(cid,f['evidence']))
            if complete:
                for row in db.execute('SELECT id,target FROM cases WHERE recovered IS NULL').fetchall():
                    # No samples is not evidence of recovery.
                    if row['target'] not in active and stats.get(row['target'],{}).get('request_count',0)>=3:
                        db.execute('UPDATE cases SET recovered=? WHERE id=?',(now,row['id']))
        return created

    def list_cases(self,limit=100):
        with self.connect() as db:
            rows=db.execute('SELECT c.*,r.tx FROM cases c LEFT JOIN receipts r ON r.case_id=c.id ORDER BY opened DESC,id DESC LIMIT ?', (limit,)).fetchall()
        return [{**json.loads(r['evidence']),'id':r['id'],'opened':r['opened'],'updated':r['seen'],
                 'recovered':r['recovered'],'status':r['status'],'revision':r['revision'],
                 'notes':json.loads(r['notes']),'tx':r['tx']} for r in rows]

    def triage(self,cid,status,note,revision,now):
        with self.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT status,notes,revision FROM cases WHERE id=?',(cid,)).fetchone()
            if not row: raise KeyError(cid)
            if row['revision']!=revision:raise ValueError('This case changed. Refresh it and try again.')
            notes=json.loads(row['notes'])
            if note: notes.append({'at':now,'text':note})
            db.execute('UPDATE cases SET status=?,notes=?,revision=revision+1 WHERE id=?',
                       (status or row['status'],json.dumps(notes[-100:]),cid))
            return row['revision']+1

    def receipt(self,cid,tx):
        with self.connect() as db:
            db.execute('INSERT OR IGNORE INTO receipts VALUES(?,?)',(cid,tx))

    def save_collection(self,source,stats,graph):
        payload=json.dumps(dict(source=source,stats=stats,graph=graph),separators=(',',':'))
        with self.connect() as db:
            db.execute('INSERT OR REPLACE INTO collection VALUES(1,?)',(payload,))

    def collection(self):
        with self.connect() as db:
            row=db.execute('SELECT payload FROM collection WHERE id=1').fetchone()
            return json.loads(row[0]) if row else None
