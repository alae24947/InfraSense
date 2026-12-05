"""Python-emulated Edge node (Annex F.4 option E). Replays dataset_v2 rows through the SAME MQTT contract as
firmware.ino: telemetry QoS0, alert QoS1 (event = shock | sensor_fault), status retained with Last Will.
It complements the Wokwi node, it does not replace it. Do not run it at the same time as Wokwi on one building."""
import json
import os
import threading
import time

import pandas as pd
import paho.mqtt.client as mqtt

PREFIX = os.getenv("TEAM_PREFIX", "m2i2a/equipe21")
HOST, PORT = os.getenv("MQTT_HOST", "mosquitto"), int(os.getenv("MQTT_PORT", "1883"))
USER, PWD = os.environ["MQTT_EDGE_USER"], os.environ["MQTT_EDGE_PASSWORD"]
DATASET = os.getenv("DATASET_PATH", "/data/dataset_v2.csv")
SPLIT = os.getenv("SIM_SPLIT", "test")
PERIOD = float(os.getenv("SIM_PERIOD_S", "0.5"))
LOOP = os.getenv("SIM_LOOP", "1") == "1"
SHOCK_G = float(os.getenv("SHOCK_PEAK_THRESHOLD_G", "0.035"))   # same as config.h

# What a correct Edge reports in `flags` (bit1 MPU, bit2 crack range, bit3 outlier). drift / crack_stuck are
# not detectable without history, so they stay unflagged, like on the real node.
FLAGS = {"stuck": 0b0010, "dropout": 0b0010, "spike": 0b1010, "crack_oor": 0b0100}

df = pd.read_csv(DATASET, keep_default_na=False, na_values=[""])
df = df[df.split == SPLIT].sort_values(["bldg", "ts_ms"])


def run(bldg, rows):
    base = f"{PREFIX}/{bldg}"
    ready = threading.Event()
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"edge21-sim-{bldg}")
    c.username_pw_set(USER, PWD)
    c.will_set(f"{base}/status", "offline", qos=1, retain=True)

    def on_connect(cl, u, fl, rc, pr):
        cl.publish(f"{base}/status", "online", qos=1, retain=True)
        ready.set()

    c.on_connect = on_connect
    c.reconnect_delay_set(1, 30)
    c.connect_async(HOST, PORT)
    c.loop_start()
    ready.wait()
    seq = 0
    while True:
        for r in rows.itertuples(index=False):
            seq += 1
            flags = FLAGS.get(r.fault_type, 0)
            shock = int(r.peak_g >= SHOCK_G)
            event = "shock" if shock else "sensor_fault" if flags & 0b1110 else None
            msg = {"schema": 1, "bldg": bldg, "node": "node-sim", "seq": seq, "ts_ms": int(r.ts_ms),
                   "t_c": float(r.t_c), "rh": float(r.rh), "crack_mm": float(r.crack_mm),
                   "rms_g": float(r.rms_g), "peak_g": float(r.peak_g), "crest": float(r.crest),
                   "f_hz": float(r.f_hz), "shock": shock, "flags": flags, "edge_model": "edge-sim"}
            if event:
                msg.update(event=event, score=1.0 if shock else 0.5, local_alarm_ms=0)
                c.publish(f"{base}/alert", json.dumps(msg), qos=1)
            else:
                c.publish(f"{base}/telemetry", json.dumps(msg), qos=0)
            time.sleep(PERIOD)
        if not LOOP:
            break
    c.publish(f"{base}/status", "offline", qos=1, retain=True).wait_for_publish()
    c.loop_stop()


threads = [threading.Thread(target=run, args=(b, g), daemon=True) for b, g in df.groupby("bldg")]
for t in threads:
    t.start()
for t in threads:
    t.join()