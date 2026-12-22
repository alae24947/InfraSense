"""Fake Cloud API for testing the Fog -> Cloud link (task D6) before the real Cloud API (task B4) exists.
Standard library only. NOT the Cloud: it only counts what it receives, like the real API should.

  python 02_Code_Source/scripts/fake_cloud_api.py --port 8000 --api-key test-key

  POST /api/mesures, /api/alertes, /api/etats, /api/statuts   JSON body; needs the API key header; answers 201
  GET  /count                                     {"received": n, "unique": n, "duplicates": n, "by_route": {...}}

Same rules as the contract proposal for the real API (contract/README.md, "Fog -> Cloud REST"):
  - missing or wrong key -> 401;
  - a body that is not JSON -> 400;
  - X-Message-Id already seen -> 200 (accepted again, stored once): a retry never creates a second row.
"""
import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROUTES = ("/api/mesures", "/api/alertes", "/api/etats", "/api/statuts")


class FakeCloud:
    def __init__(self, api_key="", api_header="X-API-Key"):
        self.api_key, self.api_header = api_key, api_header
        self.lock = threading.Lock()
        self.received, self.duplicates = 0, 0
        self.ids = set()
        self.refuse_ids = set()                       # msg_ids answered 422 (test of a refused message)
        self.by_route = {r: 0 for r in ROUTES}
        self.server = None

    def handler(self):
        fake = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *_):            # quiet
                pass

            def _answer(self, code, body):
                data = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/count":
                    with fake.lock:
                        return self._answer(200, fake.counts())
                if self.path == "/health":
                    return self._answer(200, {"ok": True})
                self._answer(404, {"error": "not found"})

            def do_POST(self):
                if self.path not in ROUTES:
                    return self._answer(404, {"error": "not found"})
                if fake.api_key and self.headers.get(fake.api_header) != fake.api_key:
                    return self._answer(401, {"error": "bad or missing API key"})
                body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
                try:
                    json.loads(body)
                except json.JSONDecodeError:
                    return self._answer(400, {"error": "not JSON"})
                msg_id = self.headers.get("X-Message-Id", "")
                if msg_id in fake.refuse_ids:             # test hook: content refused, like the real API's 422
                    return self._answer(422, {"error": "invalid message"})
                with fake.lock:
                    fake.received += 1
                    if msg_id and msg_id in fake.ids:
                        fake.duplicates += 1
                        return self._answer(200, {"ok": True, "duplicate": True})
                    fake.ids.add(msg_id)
                    fake.by_route[self.path] += 1
                self._answer(201, {"ok": True})

        return H

    def counts(self):
        return {"received": self.received, "unique": len(self.ids), "duplicates": self.duplicates,
                "by_route": dict(self.by_route)}

    def start(self, host="127.0.0.1", port=8000):
        """Starts in a background thread (for tests). Call stop() to simulate a Cloud outage."""
        self.server = ThreadingHTTPServer((host, port), self.handler())
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--api-key", default="test-key")
    ap.add_argument("--api-header", default="X-API-Key")
    a = ap.parse_args()
    fake = FakeCloud(a.api_key, a.api_header)
    srv = ThreadingHTTPServer((a.host, a.port), fake.handler())
    print(f"[FAKE CLOUD] http://{a.host}:{a.port}  key header {a.api_header}  (GET /count to see what arrived)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    print(f"[FAKE CLOUD] stop: {fake.counts()}", flush=True)


if __name__ == "__main__":
    main()
