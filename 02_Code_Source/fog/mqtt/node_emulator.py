#!/usr/bin/env python3
"""node_emulator.py - fake ESP32 node (task KAO-3).

Publishes contract-valid MQTT messages (guide section 4) so the Fog, Cloud
and dashboard can be tested without the Wokwi node.
All physics values are v0 ASSUMPTIONS copied from
ia/dataset_generation/make_v0.py; replace them when generator v1 is frozen.

Run from 02_Code_Source/:
  python fog/mqtt/node_emulator.py --building building1 --mode thermal
  python fog/mqtt/node_emulator.py --building both --mode shock --shock-prob 1
  python fog/mqtt/node_emulator.py --mode fault --count 30 --dry-run --speed 1000
"""
import argparse
import json
import math
import os
import random
import sys
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt
from dotenv import load_dotenv
from jsonschema import Draft202012Validator

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]                       # 02_Code_Source/
PARAMS = json.loads((ROOT / "contract" / "params.json").read_text(encoding="utf-8"))

PREFIX = "m2i2a/equipe21"
NODE = "node1"
EDGE_MODEL = "edge-0.1.0"

# ---- v0 ASSUMPTIONS (from make_v0.py) -------------------------------------
F0 = {"building1": 6.84, "building2": 9.10}   # Hz at 20 C
SLOPE = -0.012                                 # Hz per degree C
T_MEAN, T_AMP, T_NOISE = 20.0, 8.0, 0.3        # day-night curve
RH_MEAN, RH_NOISE = 55.0, 2.0
F_NOISE = 0.03                                 # Hz
RMS_MU, RMS_SD = 0.004, 0.0005
CREST_MU, CREST_SD = 4.5, 0.4
SHOCK_RMS = (0.01, 0.03)
SHOCK_CREST = (7.0, 12.0)
DRIFT_MAX = 0.10                               # up to -10 % frequency
CRACK_BASE, CRACK_GAIN, CRACK_NOISE = 0.3, 5.0, 0.02
# ---------------------------------------------------------------------------

VALIDATORS = {
    name: Draft202012Validator(
        json.loads((HERE / "schemas" / f"{name}.schema.json").read_text(encoding="utf-8")))
    for name in ("telemetry", "alert", "status")
}


class Emulator:
    def __init__(self, bldg, args, seed, stop):
        self.bldg = bldg
        self.args = args
        self.rng = random.Random(seed)
        self.stop = stop
        self.seq = 0
        self.sim_s = 0.0                      # simulated clock (seconds)
        self.drift_step = 0
        self.last_t, self.last_rh = T_MEAN, RH_MEAN
        self.client = None
        self.connected = threading.Event()
        self.failed = threading.Event()

    # ---- helpers ----------------------------------------------------------
    def topic(self, suffix):
        return f"{PREFIX}/{self.bldg}/{suffix}"

    def status_payload(self, state):
        p = {"schema": 1, "bldg": self.bldg, "node": NODE, "status": state}
        VALIDATORS["status"].validate(p)
        return json.dumps(p, separators=(",", ":"))

    def environment(self):
        r = self.rng
        if self.args.mode == "normal":
            t = T_MEAN + r.gauss(0, T_NOISE)
        else:
            hour = (self.sim_s / 3600.0) % 24
            t = T_MEAN + T_AMP * math.sin(2 * math.pi * (hour - 9) / 24) + r.gauss(0, T_NOISE)
        rh = RH_MEAN - (t - T_MEAN) + r.gauss(0, RH_NOISE)
        return t, rh

    # ---- message builder --------------------------------------------------
    def build(self):
        a, r = self.args, self.rng
        self.seq += 1
        t_c, rh = self.environment()
        f_h = F0[self.bldg] + SLOPE * (t_c - T_MEAN)      # healthy frequency

        dmg = 0.0
        if a.mode == "drift":
            dmg = DRIFT_MAX * min(self.drift_step / max(a.drift_steps - 1, 1), 1.0)
            self.drift_step += 1
        crack = CRACK_BASE + CRACK_GAIN * dmg + r.gauss(0, CRACK_NOISE)
        f = f_h * (1 - dmg) + r.gauss(0, F_NOISE)
        rms = abs(r.gauss(RMS_MU, RMS_SD))
        crest = max(r.gauss(CREST_MU, CREST_SD), 1.0)

        shock, flags, event = 0, 0, None
        if a.mode == "shock" and r.random() < a.shock_prob:
            shock, event = 1, "shock"
            rms = r.uniform(*SHOCK_RMS)
            crest = r.uniform(*SHOCK_CREST)
            f += r.gauss(0, 0.3)
        if a.mode == "fault" and r.random() < a.fault_prob:
            event = "sensor_fault"
            kind = r.choice(["crack_high", "crack_zero", "mpu", "dht"])
            if kind == "crack_high":          # out of range -> bit 2
                crack, flags, f = 12.0, flags | 4, r.uniform(1, 20)
            elif kind == "crack_zero":        # dead reading -> bit 2
                crack, flags, f = 0.0, flags | 4, r.uniform(1, 20)
            elif kind == "mpu":               # accelerometer error -> bit 1
                flags, f = flags | 2, r.uniform(1, 20)
            else:                             # DHT22 error -> bit 0, keep last valid
                flags = flags | 1
                t_c, rh = self.last_t, self.last_rh
        if not flags & 1:
            self.last_t, self.last_rh = t_c, rh

        peak = rms * crest
        msg = {
            "schema": 1, "bldg": self.bldg, "node": NODE, "seq": self.seq,
            "ts_ms": int(time.time() * 1000),
            "t_c": round(t_c, 2), "rh": round(rh, 1), "crack_mm": round(crack, 3),
            "rms_g": round(rms, 5), "peak_g": round(peak, 5),
            "crest": round(crest, 2), "f_hz": round(f, 3),
            "shock": shock, "flags": flags, "edge_model": EDGE_MODEL,
        }
        alert = None
        if event:
            # score and local_alarm_ms are PLACEHOLDERS; the real alarm time is
            # measured on the ESP32 and labelled [I].
            alert = dict(msg, event=event,
                         score=round(r.uniform(0.85, 1.0), 2),
                         local_alarm_ms=r.randint(20, 60))
        return msg, alert

    # ---- MQTT -------------------------------------------------------------
    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            print(f"[{self.bldg}] connection refused: {reason_code}", file=sys.stderr)
            self.failed.set()
            return
        client.publish(self.topic("status"), self.status_payload("online"), qos=1, retain=True)
        self.connected.set()
        print(f"[{self.bldg}] connected", flush=True)

    def connect(self):
        a = self.args
        user = os.environ.get("MQTT_EDGE_USER")
        pw = os.environ.get("MQTT_EDGE_PASSWORD")
        if not user or not pw:
            raise RuntimeError("MQTT_EDGE_USER / MQTT_EDGE_PASSWORD missing (check .env)")
        host = a.host or os.environ.get("MQTT_HOST", "localhost")
        port = int(a.port or os.environ.get("MQTT_PORT", "1883"))

        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"emu-{self.bldg}")
        c.username_pw_set(user, pw)
        c.will_set(self.topic("status"), self.status_payload("offline"), qos=1, retain=True)
        c.on_connect = self._on_connect
        c.reconnect_delay_set(min_delay=1, max_delay=30)
        self.client = c
        try:
            c.connect(host, port, keepalive=30)
        except OSError as exc:
            raise RuntimeError(f"cannot reach broker {host}:{port}: {exc}")
        c.loop_start()
        t0 = time.time()
        while not (self.connected.is_set() or self.failed.is_set()) and time.time() - t0 < 10:
            time.sleep(0.1)
        if not self.connected.is_set():
            raise RuntimeError("could not connect (refused or timeout)")

    def send(self, suffix, payload, qos):
        VALIDATORS[suffix].validate(payload)            # contract check (IT-1)
        body = json.dumps(payload, separators=(",", ":"))
        if self.args.dry_run:
            print(f"{self.topic(suffix)} qos={qos} {body}", flush=True)
            return
        info = self.client.publish(self.topic(suffix), body, qos=qos)
        if qos > 0:
            try:
                info.wait_for_publish(timeout=5)
            except Exception as exc:
                print(f"[{self.bldg}] warning: {suffix} not confirmed: {exc}", file=sys.stderr)
        print(f"[{self.bldg}] {suffix} seq={payload['seq']} f={payload['f_hz']} "
              f"t={payload['t_c']} flags={payload['flags']}", flush=True)

    def close(self):
        if not self.client:
            return
        try:
            if self.connected.is_set():
                # a clean disconnect does NOT trigger the Last Will, so say it ourselves
                info = self.client.publish(self.topic("status"),
                                           self.status_payload("offline"), qos=1, retain=True)
                info.wait_for_publish(timeout=3)
        except Exception:
            pass
        self.client.disconnect()
        self.client.loop_stop()

    def run(self):
        a = self.args
        period = (PARAMS["telemetry_every_n_windows"] * PARAMS["window_samples"]
                  / PARAMS["sampling_rate_hz"])               # 10.24 s from params.json
        wait = period / a.speed
        n = 0
        try:
            if not a.dry_run:
                self.connect()
            while not self.stop.is_set() and (a.count == 0 or n < a.count):
                msg, alert = self.build()
                if alert:
                    self.send("alert", alert, 1)              # alerts first, QoS 1
                self.send("telemetry", msg, 0)                # telemetry QoS 0
                self.sim_s += a.sim_step_s
                n += 1
                if a.count and n >= a.count:
                    break
                self.stop.wait(wait)
        finally:
            self.close()


def parse_args():
    p = argparse.ArgumentParser(description="InfraSense node emulator (KAO-3)")
    p.add_argument("--building", choices=["building1", "building2", "both"], default="building1")
    p.add_argument("--mode", choices=["normal", "thermal", "shock", "drift", "fault"], default="normal")
    p.add_argument("--speed", type=float, default=1.0, help="1 = real 10.24 s period, 10 = ten times faster")
    p.add_argument("--count", type=int, default=0, help="messages per building, 0 = run until Ctrl+C")
    p.add_argument("--shock-prob", type=float, default=0.25)
    p.add_argument("--fault-prob", type=float, default=0.20)
    p.add_argument("--drift-steps", type=int, default=40)
    p.add_argument("--sim-step-s", type=float, default=600.0, help="simulated seconds per message (day = 144 msgs)")
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--host")
    p.add_argument("--port")
    p.add_argument("--dry-run", action="store_true", help="validate and print, no broker needed")
    return p.parse_args()


def main():
    args = parse_args()
    load_dotenv(ROOT / ".env")             # variables already in the shell win
    stop = threading.Event()
    errors = []
    buildings = ["building1", "building2"] if args.building == "both" else [args.building]

    def target(emu):
        try:
            emu.run()
        except Exception as exc:
            errors.append(f"[{emu.bldg}] {exc}")
            stop.set()

    threads = []
    for i, b in enumerate(buildings):
        t = threading.Thread(target=target, args=(Emulator(b, args, args.seed + i, stop),))
        t.start()
        threads.append(t)
    try:
        while any(t.is_alive() for t in threads):
            time.sleep(0.2)
    except KeyboardInterrupt:
        print("stopping...")
        stop.set()
        for t in threads:
            t.join()
    for e in errors:
        print(e, file=sys.stderr)
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())