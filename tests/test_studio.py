"""Regression tests for the Jaeger response, persistence and live incident API."""
import asyncio
import copy
import tempfile
import unittest
from pathlib import Path

import httpx

from causal_engine.main import Collector, app, millis
from causal_engine.store import Store
from causal_engine.telemetry import aggregate, merge_trace, normalize_trace, rank_incidents


def frame(number, start, slow=True):
    tid=f'{number:032x}'
    processes={'p1':{'serviceName':'api-gateway'},'p2':{'serviceName':'order-service'},'p3':{'serviceName':'sms-service'}}
    def span(sid,parent,svc,name,kind,offset,duration,status=None):
        tags=[{'key':'span.kind','value':kind}]
        if status is not None: tags.append({'key':'http.response.status_code','value':status})
        refs=[{'spanID':f'{parent:016x}','traceID':tid,'refType':'CHILD_OF'}] if parent else []
        return dict(spanID=f'{sid:016x}',processID=svc,operationName=name,references=refs,tags=tags,
                    startTime=(start+offset)*1000,duration=duration*1000)
    d=1100 if slow else 30
    spans=[span(1,None,'p1','POST /order','server',0,d+50,200),
           span(2,1,'p1','gateway.create','internal',1,d+45),
           span(3,2,'p1','POST','client',2,d+43),
           span(4,3,'p2','POST /orders','server',5,d+35,200),
           span(5,4,'p2','POST','client',12,d+10),
           span(6,5,'p3','POST /sms/send','server',15,d,503 if slow else 200)]
    return dict(traceID=tid,processes=processes,spans=spans)


class Normalization(unittest.TestCase):
    def test_server_spans_bridge_two_layers(self):
        record=normalize_trace(frame(1,1000))
        self.assertEqual(len(record['spans']),3)
        self.assertEqual(record['spans'][1]['parent'],record['spans'][0]['id'])
        self.assertEqual(record['spans'][2]['parent'],record['spans'][1]['id'])
        self.assertFalse(record['error'])
        self.assertTrue(record['spans'][2]['error'])
        self.assertEqual((record['duration'],record['spans'][2]['offset']),(1150,15))

    def test_filters_unknown_services_and_health(self):
        raw=frame(3,0);raw['traceID']='bad'
        self.assertIsNone(normalize_trace(raw))
        raw=frame(3,0);raw['spans']=[raw['spans'][0]];raw['spans'][0]['operationName']='GET /health'
        self.assertIsNone(normalize_trace(raw))

    def test_candidate_is_downstream_of_slow_callers(self):
        before,after=[normalize_trace(frame(i,i*1000,False)) for i in range(5)],[normalize_trace(frame(i,i*1000)) for i in range(6,11)]
        base,_=aggregate(before);stats,graph=aggregate(after)
        incident=rank_incidents(stats,base,graph)[0]
        self.assertEqual(incident['root_cause'],'sms-service')
        self.assertEqual(set(incident['affected_services']),{'api-gateway','order-service'})

    def test_late_fragment_keeps_root_and_parent(self):
        raw=frame(8,1000);full=normalize_trace(raw)
        part=copy.deepcopy(raw);part['spans']=part['spans'][5:]
        merged=merge_trace(full,normalize_trace(part))
        self.assertEqual(merged,full)


class Persistence(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/'data.sqlite'
        self.store=Store(self.path)
    def tearDown(self): self.temp.cleanup()

    def test_retention_pins_case_evidence_and_persists_notes(self):
        trace=normalize_trace(frame(23,500))
        self.store.ingest([trace],3000)
        stats,g=aggregate([trace]*3)
        f=rank_incidents(stats,{},g)
        cid=self.store.record(f,stats,3000,True)[0][0]
        self.store.triage(cid,'acknowledged','Evidence reviewed',0,5000)
        self.store.ingest([],90_000_000)
        self.assertEqual(self.store.trace_page(10)[0],[])
        self.assertEqual(Store(self.path).trace(trace['id']),trace)
        self.assertEqual(Store(self.path).list_cases()[0]['notes'][0]['text'],'Evidence reviewed')
        with self.assertRaises(ValueError): self.store.triage(cid,'resolved','',0,6000)
        self.store.record([],{},6000,True)
        self.assertIsNone(self.store.list_cases()[0]['recovered'])

    def test_archive_filter_and_cursor_are_stable_at_same_timestamp(self):
        traces=[normalize_trace(frame(i,12000,i%2==0)) for i in range(1,10)]
        self.store.ingest(traces,14000);self.store.ingest(traces,15000)
        rows,more=self.store.trace_page(2,service='sms-service',outcome='span',query='order')
        self.assertTrue(more)
        rows2,last=self.store.trace_page(2,rows[-1]['start'],rows[-1]['id'],'sms-service','span','order')
        self.assertFalse(last)
        self.assertEqual([int(x['id'],16) for x in rows+rows2],[8,6,4,2])
        self.assertTrue(all(x['hasSpanError'] and not x['error'] for x in rows))


class LiveAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.store=Store(Path(self.tmp.name)/'db')
        self.now=millis();self.mode='normal'
        self.fixtures=[frame(i,self.now-i*3500,True) for i in range(1,6)]
        self.fixtures.extend(frame(20+i,self.now-220_000-i*3000,False) for i in range(1,7))
        def respond(request):
            if self.mode=='offline' or self.mode=='partial' and request.url.params['service']=='sms-service':return httpx.Response(503)
            return httpx.Response(200,json={'data':self.fixtures})
        self.client=httpx.AsyncClient(base_url='http://fixture',transport=httpx.MockTransport(respond))
        self.collector=Collector(self.store,self.client);app.state.db=self.store
        self.api=httpx.AsyncClient(transport=httpx.ASGITransport(app),base_url='http://studio')
        await self.collector.tick(self.now)
    async def asyncTearDown(self):
        await self.api.aclose();await self.client.aclose();self.tmp.cleanup()

    async def test_ingest_to_api_and_case_notes(self):
        snap=(await self.api.get('/api/studio/snapshot')).json()
        self.assertEqual(snap['source']['status'],'ready')
        self.assertEqual(len(snap['traces']),11)
        c=snap['cases'][0]
        self.assertFalse(c['tx'])
        exact=await self.api.get('/api/studio/traces/'+c['evidence'])
        self.assertEqual(exact.status_code,200)
        self.assertTrue(any(x['error'] for x in exact.json()['spans']))
        addr='/api/studio/cases/'+c['id']
        changes=await asyncio.gather(*[self.api.patch(addr,json={'revision':0,'note':f'note {i}'}) for i in range(2)])
        self.assertEqual(sorted(x.status_code for x in changes),[200,409])
        self.assertEqual((await self.api.patch(addr,json={'revision':1,'note':'   '})).status_code,422)
        self.assertEqual((await self.api.patch(addr,json={'revision':1,'status':'resolved'})).status_code,200)
        self.assertEqual((await self.api.get('/api/incidents/latest')).json()['incident']['status'],'resolved')

    async def test_loss_of_collector_is_explicit_and_does_not_recover_cases(self):
        self.mode='partial';await self.collector.tick(self.now+5000)
        self.assertEqual(self.collector.state['failedServices'],['sms-service'])
        self.mode='offline';await self.collector.tick(self.now+7000)
        snap=(await self.api.get('/api/studio/snapshot')).json()
        self.assertEqual(snap['source']['status'],'offline');self.assertEqual(snap['source']['lastSuccess'],self.now+5000)
        self.assertIsNone(snap['cases'][0]['recovered']);self.assertEqual(len(snap['traces']),11)

    async def test_pages_and_filters(self):
        url='/api/studio/traces'
        page=(await self.api.get(url,params={'limit':3,'outcome':'span'})).json()
        self.assertEqual(len(page['traces']),3)
        nxt=(await self.api.get(url,params={'limit':3,'outcome':'span',**page['next']})).json()
        self.assertEqual(len(nxt['traces']),2)
        self.assertEqual((await self.api.get(url,params={'before':123})).status_code,400)
        self.assertEqual((await self.api.get(url,params={'service':'unknown'})).status_code,422)
        self.assertEqual((await self.api.get(url+'/bad')).status_code,404)
        for entry in ['/health','/api/status','/api/services','/api/graph','/api/incidents']:
            self.assertEqual((await self.api.get(entry)).status_code,200)

