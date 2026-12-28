"""Serve only an immutable generated HTML report and its JSON; no files or mutations."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
class Handler(BaseHTTPRequestHandler):
    routes={}
    def do_GET(self):
        data=self.routes.get(self.path)
        if data is None:
            self.send_error(404); return
        payload,kind=data
        self.send_response(200)
        self.send_header("Content-Type",kind)
        self.send_header("Content-Length",str(len(payload)))
        self.send_header("Cache-Control","no-store")
        self.send_header("Content-Security-Policy","default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'none'")
        self.send_header("X-Content-Type-Options","nosniff")
        self.end_headers()
        self.wfile.write(payload)
    def do_POST(self):
        self.send_error(405)
    do_PUT=do_POST
    do_DELETE=do_POST
    do_PATCH=do_POST
    def log_message(self,*a): pass
def main():
    p=argparse.ArgumentParser(); p.add_argument("--report",default="demo",type=Path);p.add_argument("--port",default=8080,type=int);p.add_argument("--bind",default="127.0.0.1");a=p.parse_args()
    doc=a.report.joinpath("report.html").read_bytes()
    jsondoc=a.report.joinpath("report.json").read_bytes()
    Handler.routes={"/":(doc,"text/html;charset=utf-8"),"/report.json":(jsondoc,"application/json;charset=utf-8")}
    ThreadingHTTPServer((a.bind,a.port),Handler).serve_forever()
if __name__=="__main__":main()
