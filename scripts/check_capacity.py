"""Exercise the 50,000-trace retention limit using generated local records."""
import json
import tempfile
import time
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from causal_engine.store import Store

def main():
    total=50_250
    now=time.time_ns()//1_000_000
    started=time.perf_counter()
    with tempfile.TemporaryDirectory() as folder:
        db=Store(Path(folder)/'capacity.sqlite')
        for start in range(0,total,500):
            traces=[]
            for i in range(start,min(total,start+500)):
                spans=[dict(id='0000000000000001',parent=None,service='api-gateway',operation='POST /order',
                            offset=0,duration=20,error=False,status=200),
                       dict(id='0000000000000002',parent='0000000000000001',service='order-service',
                            operation='POST /orders',offset=4,duration=10,error=False,status=200)]
                traces.append(dict(id=f'{i:032x}',start=now-total+i,duration=20,error=False,operation='POST /order',spans=spans))
            db.ingest(traces,now)
        with db.connect() as conn:
            kept=conn.execute('SELECT count(*) FROM traces').fetchone()[0]
            services=conn.execute('SELECT count(*) FROM trace_services').fetchone()[0]
        assert kept==50000 and services==100000
        assert db.trace(f'{0:032x}') is None and db.trace(f'{total-1:032x}')
        rows,more=db.trace_page(100,service='order-service')
        assert len(rows)==100 and more
    print(json.dumps(dict(generated=total,retained=kept,retained_service_rows=services,
                          elapsed_seconds=round(time.perf_counter()-started,2))))
if __name__=='__main__':main()

