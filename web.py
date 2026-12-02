"""A small screen for the agent: a page to type a request, and the agent's steps streamed live as they happen.

Run:  .venv\\Scripts\\python.exe web.py   then open http://localhost:8765
Standard library only - no extra install. Each step is sent as one JSON line the moment it happens.
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from agent import agent_steps

PORT = 8765
PAGE = Path(__file__).with_name("index.html")


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path != "/":
            self.send_error(404)
            return
        body = PAGE.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self) -> None:
        if self.path != "/run":
            self.send_error(404)
            return
        length = int(self.headers.get("Content-Length", 0))
        request = str(json.loads(self.rfile.read(length) or b"{}").get("request", "")).strip()[:500]
        if not request:
            self.send_error(400, "Empty request")
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
        self.end_headers()
        try:
            for event in agent_steps(request):
                self.wfile.write((json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
                self.wfile.flush()  # send this step now, not at the end
        except Exception as error:  # show the failure on the page instead of a silent stop
            self.wfile.write((json.dumps({"kind": "error", "text": str(error)}, ensure_ascii=False) + "\n").encode("utf-8"))

    def log_message(self, *args) -> None:  # keep the console quiet
        pass


if __name__ == "__main__":
    print(f"Agent screen: http://localhost:{PORT}")
    ThreadingHTTPServer(("localhost", PORT), Handler).serve_forever()
