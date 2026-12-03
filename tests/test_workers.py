"""Exercise the real API and collector processes against a local Jaeger HTTP fixture."""
import concurrent.futures
import json
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from pathlib import Path
from urllib.request import urlopen

from test_studio import frame

ROOT=Path(__file__).resolve().parents[1]
@unittest.skipIf(os.name=='nt','The subprocess shutdown check uses POSIX signals.')
class WorkerRouting(unittest.TestCase):
    def test_two_api_workers_share_a_single_collector(self):
        now=time.time_ns()//1000000
        fixture=[frame(i,now-i*2300,i<=4) for i in range(1,5)]
        fixture.extend(frame(10+i,now-180000-i*2600,False) for i in range(1,5))
        payload=json.dumps({'data':fixture}).encode()
        class Receiver(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200);self.send_header('Content-Type','application/json')
                self.send_header('Content-Length',str(len(payload)));self.end_headers();self.wfile.write(payload)
            def log_message(self,*args): pass
        jaeger=ThreadingHTTPServer(('127.0.0.1',0),Receiver)
        thread=threading.Thread(target=jaeger.serve_forever,daemon=True)
        thread.start()
        try:
            with tempfile.TemporaryDirectory() as tmp:
                with socket.socket() as sock:
                    sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
                env={**os.environ,'CC_DB_PATH':str(Path(tmp)/'shared.sqlite'),'CC_ROLE':'api',
                     'JAEGER_URL':'http://127.0.0.1:'+str(jaeger.server_port),'POLL_INTERVAL_SECONDS':'3',
                     'REDIS_URL':'','INFURA_URL':'','WALLET_PRIVATE_KEY':''}
                processes=[]
                try:
                    for command in (['-m','causal_engine.worker'],['-m','uvicorn','causal_engine.main:app',
                                   '--host','127.0.0.1','--port',str(port),'--workers','2']):
                        processes.append(subprocess.Popen([sys.executable,*command],cwd=ROOT,env=env,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL))
                    addr=f'http://127.0.0.1:{port}/api/studio/snapshot'
                    def get():
                        with urlopen(addr,timeout=2) as response:return json.load(response)
                    deadline=time.monotonic()+15
                    while time.monotonic()<deadline:
                        try:
                            if get()['cases']: break
                        except OSError:pass
                        time.sleep(.1)
                    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
                        reads=list(pool.map(lambda _:get(),range(16)))
                    self.assertTrue(reads[0]['cases'],str(reads[0]['source'])+' trace_count='+str(len(reads[0]['traces']))+' child statuses='+str([p.poll() for p in processes]))
                    self.assertEqual(len({r['cases'][0]['id'] for r in reads}),1)
                    self.assertTrue(all(len(r['traces'])==8 and r['source']['status']=='ready' for r in reads))
                finally:
                    for proc in reversed(processes):
                        proc.terminate()
                        try:proc.wait(timeout=8)
                        except subprocess.TimeoutExpired:proc.kill();proc.wait()
        finally:
            jaeger.shutdown();jaeger.server_close();thread.join(timeout=1)

