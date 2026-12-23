"""Answers the two admin calls publishing makes, the way the demo Worker does."""
import hashlib
import json
import re
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WORKER_JS = Path(sys.argv[1])
KITS = {}


class Handler(BaseHTTPRequestHandler):
    def reply(self, body):
        data = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        build = re.search(r'const WORKER_BUILD = "([^"]+)"', WORKER_JS.read_text(encoding="utf-8")).group(1)
        self.reply({"channel": "demo", "worker_build": build, "kits": KITS})

    def do_PUT(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        meta = {**body["meta"], "sha256": hashlib.sha256(body["text"].encode()).hexdigest()}
        KITS[self.path.rsplit("/", 1)[-1]] = meta
        self.reply({"ok": True, "meta": meta})


ThreadingHTTPServer(("127.0.0.1", 8799), Handler).serve_forever()
