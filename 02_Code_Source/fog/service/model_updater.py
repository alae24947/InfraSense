"""Model update, Fog side (Jalon 3, task D9). Called from the Fog service main loop every POLL_S = 60 s.

With a Cloud (CLOUD_URL set):
  1. GET /api/modele/latest/metadata. If its model_version differs from the one the engine runs:
     GET /api/modele/latest (the file), check X-Model-Version and the sha256 of the metadata, write fog_vN.joblib,
     fog_vN.json and metadata.json into the Fog's own model cache (FOG_MODELS_CACHE, Docker: /data/models), load it
     with fog_model_io.load (schema, sha256 and feature version checked again) and hot-swap it: engine.set_model().
     No restart: the next telemetry is decided with the new version, and fog/state.model_version shows it.
  2. GET /api/modele/edge (the Edge parameters, a cmd/model body). If its version was not published yet and it is a
     valid cmd_model message: publish it on m2i2a/equipe21/<bldg>/cmd/model, QoS 1, retained, for every building.
     The Edge applies it only if it is valid and newer than the running version (P20) and reports it in status.model.
  3. on_edge_online(bldg): when an Edge status "online" arrives, the current parameters are published again for that
     building. Needed because a broker may not keep retained messages (broker.emqx.io, checked 21 Dec 2026): an ESP32
     that connects later would never receive them. Harmless: the Edge ignores a version that is not newer (P20).
Without a Cloud: hot reload from the local MODELS_DIR (fog_engine.check_model_version, D4).
A failure (Cloud down, bad file) is logged and changes nothing: the Fog keeps the model it has.
Standard library only (urllib).
"""
import hashlib
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

FOG = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(FOG / "anomaly_detection")); sys.path.insert(0, str(FOG.parent / "scripts"))
import fog_model_io as fmio  # noqa: E402
import fog_engine as fe      # noqa: E402
import validate_contract as vc  # noqa: E402

POLL_S = 60.0
PREFIX = "m2i2a/equipe21"


class ModelUpdater:
    def __init__(self, engine, publish=None, base_url="", api_key="", api_header="X-API-Key", cache_dir=None,
                 buildings=("building1", "building2"), poll_s=POLL_S, timeout_s=10.0, log=print):
        self.eng = engine
        self.publish = publish                  # publish(topic, payload_str) -> None; None = read-only Fog
        self.base_url = base_url.rstrip("/")
        self.api_key, self.api_header = api_key, api_header
        self.cache_dir = Path(cache_dir or fmio.MODELS_DIR)
        self.buildings = list(buildings)
        self.poll_s, self.timeout_s, self.log = poll_s, timeout_s, log
        self.next_poll = 0.0                    # first poll at once
        self.edge_published = None              # version of the last cmd/model we published
        self.edge_payload = None                # its payload, re-sent to an Edge that comes online
        self.stats = {"polls": 0, "model_updates": 0, "cmd_published": 0, "errors": 0}

    # ---- HTTP ---------------------------------------------------------------------------------------------------
    def _get(self, route):
        req = urllib.request.Request(self.base_url + route, method="GET")
        if self.api_key:
            req.add_header(self.api_header, self.api_key)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                return r.status, r.read(), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, b"", {}

    # ---- one poll -----------------------------------------------------------------------------------------------
    def due(self, now=None):
        return (now or time.time()) >= self.next_poll

    def poll(self, now=None):
        """One poll (call when due()). Returns a dict of what changed, for logs and tests."""
        self.next_poll = (now or time.time()) + self.poll_s
        self.stats["polls"] += 1
        out = {"model": None, "cmd": None}
        try:
            if self.base_url:
                out["model"] = self._sync_fog_model()
                out["cmd"] = self._sync_edge_cmd()
            elif fe.check_model_version(self.eng, self.cache_dir):
                out["model"] = self.eng.model_version
                self.log(f"[MODEL] hot reload from {self.cache_dir}: now {self.eng.model_version}")
        except (urllib.error.URLError, OSError, ValueError, KeyError) as e:
            self.stats["errors"] += 1
            self.log(f"[MODEL] update check failed ({type(e).__name__}: {getattr(e, 'reason', e)}), "
                     f"keeping {self.eng.model_version or 'the median rule'}")
        return out

    def _sync_fog_model(self):
        code, body, _ = self._get("/api/modele/latest/metadata")
        if code == 404:
            return None                                          # nothing published on the Cloud yet
        if code != 200:
            raise ValueError(f"metadata: HTTP {code}")
        meta = json.loads(body)
        new = meta["model_version"]
        if new == self.eng.model_version:
            return None
        code, blob, headers = self._get("/api/modele/latest")
        if code != 200:
            raise ValueError(f"model file: HTTP {code}")
        hv = {k.lower(): v for k, v in headers.items()}.get("x-model-version")
        if hv != new:
            raise ValueError(f"file version {hv} != metadata {new} (a new model was published meanwhile, retry)")
        if hashlib.sha256(blob).hexdigest() != meta["sha256"]:
            raise ValueError(f"{meta['file']}: sha256 differs from the metadata, refused")
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        text = (json.dumps(meta, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
        for name, data in ((meta["file"], blob), (f"fog_v{meta['version_n']}.json", text), ("metadata.json", text)):
            tmp = self.cache_dir / (name + ".tmp")
            tmp.write_bytes(data)
            os.replace(tmp, self.cache_dir / name)               # metadata.json last: atomic switch
        old = self.eng.model_version
        self.eng.set_model(*fmio.load(self.cache_dir))
        self.stats["model_updates"] += 1
        self.log(f"[MODEL] Fog model updated from the Cloud: {old or 'median rule'} -> {self.eng.model_version} "
                 f"(sha256 ok, {len(blob)} bytes, no restart)")
        return self.eng.model_version

    def _sync_edge_cmd(self):
        code, body, _ = self._get("/api/modele/edge")
        if code == 404:
            return None
        if code != 200:
            raise ValueError(f"edge params: HTTP {code}")
        cmd = json.loads(body)
        if cmd.get("version") == self.edge_published:
            return None
        errs = vc.validate("cmd_model", cmd)
        if errs:
            raise ValueError(f"edge params from the Cloud are not a valid cmd/model: {errs[0]}")
        if self.publish is None:
            self.log(f"[MODEL] Edge parameters {cmd['version']} available, not published (read-only Fog)")
            self.edge_published = cmd["version"]
            return None
        payload = json.dumps(cmd, separators=(",", ":"))
        for b in self.buildings:
            self.publish(f"{PREFIX}/{b}/cmd/model", payload)
            self.log(f"[MODEL] published {PREFIX}/{b}/cmd/model (QoS 1, retained) {payload}")
        self.edge_published, self.edge_payload = cmd["version"], payload
        self.stats["cmd_published"] += 1
        return cmd["version"]

    def on_edge_online(self, bldg, edge_model=None):
        """An Edge node of bldg came online: send it the current parameters again (brokers without retain),
        unless its status already reports that version (status.model)."""
        if self.publish is None or self.edge_payload is None or edge_model == self.edge_published:
            return False
        try:
            self.publish(f"{PREFIX}/{bldg}/cmd/model", self.edge_payload)
        except OSError as e:
            self.log(f"[MODEL] re-send to {bldg} failed ({e}); next poll or next online status retries")
            return False
        self.log(f"[MODEL] {bldg} Edge online: re-sent {PREFIX}/{bldg}/cmd/model {self.edge_payload}")
        self.stats["cmd_resent"] = self.stats.get("cmd_resent", 0) + 1
        return True
