"""Fog -> Cloud sender (Jalon 3, task D6): sends the Store outbox to the Cloud REST API, in order, and keeps
retrying while the Cloud is unreachable. Nothing is lost: a message leaves the outbox only after a 2xx answer.

Standard library only (urllib), so the Fog image needs no new package.

Settings (from .env or the environment, so a change in the Cloud API is a setting, not a code change):
  CLOUD_URL              base URL of the Cloud API, e.g. http://cloud:8000 (empty = the Fog does not send)
  CLOUD_API_KEY          the API key
  CLOUD_API_HEADER       header that carries the key (default X-API-Key)
  CLOUD_ROUTE_TELEMETRY  route for Edge telemetry   (default /api/mesures)
  CLOUD_ROUTE_ALERT      route for Edge alerts      (default /api/alertes)
  CLOUD_ROUTE_STATE      route for Fog decisions    (default /api/etats)
  CLOUD_ROUTE_STATUS     route for Edge online/offline (default /api/statuts)
  CLOUD_TIMEOUT_S        timeout of one request (default 5)
A route set to "-" switches that kind off (messages of that kind are marked done without being sent).

Every request also carries the header X-Message-Id = the message's msg_id. The Cloud stores a msg_id only once,
so a message sent twice (the answer was lost after the Cloud had saved it) does not create two rows.
Retry: 1, 2, 4, 8, 16, 30, 30 ... s while the Cloud is unreachable; the order of the outbox is kept.
A message the Cloud refuses for its content (HTTP 400, 413, 422) can never succeed: it is marked refused (sent = 2,
kept in the Fog SQLite with the error) and the queue goes on, so one bad message cannot block all the others.
A wrong key (401/403) or a wrong route (404) is a setting to fix: those messages keep waiting.
"""
import json
import threading
import time
import urllib.error
import urllib.request

BACKOFF_START_S = 1.0
BACKOFF_MAX_S = 30.0
REFUSED = {f"HTTP {c}" for c in (400, 413, 422)}   # content refused by the Cloud: retrying cannot help
DEFAULT_ROUTES = {"telemetry": "/api/mesures", "alert": "/api/alertes", "state": "/api/etats", "status": "/api/statuts"}


class CloudSender:
    def __init__(self, store, base_url, api_key="", api_header="X-API-Key", routes=None, timeout_s=5.0,
                 log=print, batch=50):
        self.store = store
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.api_header = api_header
        self.routes = routes or dict(DEFAULT_ROUTES)
        self.timeout_s = timeout_s
        self.log = log
        self.batch = batch
        self.backoff_s = BACKOFF_START_S
        self.down = False                    # True from the first failure until the next success (for the logs)
        self.stats = {"sent": 0, "failed_tries": 0, "skipped_no_route": 0, "refused": 0}
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread = None

    @classmethod
    def from_env(cls, store, env, **kw):
        """Builds a sender from .env values; returns None when CLOUD_URL is empty (sending switched off)."""
        url = env.get("CLOUD_URL", "").strip()
        if not url:
            return None
        routes = {}
        for kind, default in DEFAULT_ROUTES.items():
            r = env.get(f"CLOUD_ROUTE_{kind.upper()}", default).strip()
            if r and r != "-":
                routes[kind] = r
        return cls(store, url, api_key=env.get("CLOUD_API_KEY", ""),
                   api_header=env.get("CLOUD_API_HEADER", "X-API-Key"), routes=routes,
                   timeout_s=float(env.get("CLOUD_TIMEOUT_S", 5)), **kw)

    # ---- one HTTP request ---------------------------------------------------------------------------------------

    def post(self, kind, msg_id, payload):
        """Sends one message. Returns None on success (HTTP 2xx), else a short error text."""
        route = self.routes.get(kind)
        if not route:
            return None                              # this kind is not sent: treat as done (see run_once)
        req = urllib.request.Request(self.base_url + route, data=json.dumps(payload).encode("utf-8"), method="POST",
                                     headers={"Content-Type": "application/json", "X-Message-Id": msg_id})
        if self.api_key:
            req.add_header(self.api_header, self.api_key)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as resp:
                if 200 <= resp.status < 300:
                    return None
                return f"HTTP {resp.status}"
        except urllib.error.HTTPError as e:          # 4xx/5xx answered by the Cloud
            return f"HTTP {e.code}"
        except (urllib.error.URLError, OSError) as e:  # Cloud down, connection refused, timeout
            return f"{type(e).__name__}: {getattr(e, 'reason', e)}"

    # ---- the loop -----------------------------------------------------------------------------------------------

    def run_once(self):
        """Sends pending messages in order. Stops at the first failure, so the order is kept.
        Returns (sent, error): error is None when the outbox was emptied (or nothing was pending)."""
        sent = 0
        for row_id, kind, msg_id, payload in self.store.outbox_pending(self.batch):
            if kind not in self.routes:
                self.store.outbox_mark_sent(row_id)      # nowhere to send it: do not block the queue
                self.stats["skipped_no_route"] += 1
                continue
            err = self.post(kind, msg_id, payload)
            if err in REFUSED:
                self.store.outbox_mark_refused(row_id, err)  # kept in the Fog SQLite, not retried
                self.stats["refused"] += 1
                self.log(f"[CLOUD] {msg_id} refused by the Cloud ({err}): kept in the Fog SQLite, queue goes on")
                continue
            if err:
                self.store.outbox_mark_failed(row_id, err)
                self.stats["failed_tries"] += 1
                return sent, err
            self.store.outbox_mark_sent(row_id)
            self.stats["sent"] += 1
            sent += 1
        return sent, None

    def _loop(self):
        while not self._stop.is_set():
            sent, err = self.run_once()
            if err:
                self.down = True
                self.log(f"[CLOUD] unreachable ({err}), {self.store.count('outbox', 'sent = 0')} waiting, "
                         f"retry in {self.backoff_s:.0f} s")
                self._stop.wait(self.backoff_s)
                self.backoff_s = min(self.backoff_s * 2, BACKOFF_MAX_S)   # 1, 2, 4, 8, 16, 30, 30 ...
                continue
            if sent:
                if self.down:
                    self.log(f"[CLOUD] back online, {sent} message(s) sent")
                    self.down = False
                self.backoff_s = BACKOFF_START_S
                continue                                   # maybe more than one batch was waiting
            self._wake.wait(1.0)                           # idle: wait for a new message (or 1 s)
            self._wake.clear()

    def notify(self):
        """Call after queuing a message: wakes the loop so it is sent at once instead of within 1 s."""
        self._wake.set()

    def start(self):
        self._thread = threading.Thread(target=self._loop, name="cloud-sender", daemon=True)
        self._thread.start()
        self.log(f"[CLOUD] sender started -> {self.base_url} routes={self.routes}")
        return self

    def stop(self, timeout=5.0):
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)
