"""Serve the bundled replay studio on this computer. Python 3.9+, standard library."""
import argparse
import json
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import webbrowser
from urllib.parse import unquote, urlsplit

WEB = Path(__file__).resolve().parent / 'dashboard'
class Studio(SimpleHTTPRequestHandler):
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map,'.mjs':'text/javascript'}
    def __init__(self,*args,**kwargs):
        super().__init__(*args,directory=str(WEB),**kwargs)
    def send_head(self):
        path=unquote(urlsplit(self.path).path)
        if path=='/runtime.json':
            import io
            data=b'{"live":false}'
            self.send_response(200); self.send_header('Content-Type','application/json'); self.send_header('Content-Length',str(len(data))); self.end_headers()
            return io.BytesIO(data)
        target=(WEB / path.lstrip('/')).resolve()
        if path!='/' and (WEB not in target.parents or not target.is_file() or target.suffix not in {'.json','.mjs','.css','.woff2','.html','.ico','.png','.svg','.txt'}):
            self.send_error(404); return None
        return super().send_head()
if __name__=='__main__':
    arg=argparse.ArgumentParser()
    arg.add_argument('--port',type=int,default=8035)
    arg.add_argument('--no-browser',action='store_true')
    opt=arg.parse_args()
    try: server=ThreadingHTTPServer(('127.0.0.1',opt.port),Studio)
    except OSError: server=ThreadingHTTPServer(('127.0.0.1',0),Studio)
    with server:
        url='http://127.0.0.1:'+str(server.server_port)+'/'
        print('CausaChain Incident Studio   '+url+'\nKeep this window open. Press Ctrl+C to stop.',flush=True)
        if not opt.no_browser: webbrowser.open(url)
        try: server.serve_forever()
        except KeyboardInterrupt: pass
