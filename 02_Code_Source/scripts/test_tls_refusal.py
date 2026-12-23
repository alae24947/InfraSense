"""D10: TLS 8883 must refuse clients without the right certificate / credentials; a good client must still connect.
Needs the stack up, 02_Code_Source/.env (VIEWER_USER/VIEWER_PASSWORD) and the CA from gen_certs.sh. Exit 0 = all PASS."""
import glob
import os
import ssl
import sys
import threading
import time
from pathlib import Path

import paho.mqtt.client as mqtt

SRC = Path(__file__).resolve().parents[1]
# Runs on the host: not MQTT_HOST, whose .env value "mosquitto" only resolves inside Docker (see fog_service.py)
HOST, PORT = os.environ.get("MQTT_TLS_HOST", "localhost"), int(os.environ.get("MQTT_TLS_PORT", "8883"))


def load_env():
    env = {}
    p = SRC / ".env"
    if p.exists():
        for line in p.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def find_ca():
    if os.environ.get("CA_CERT"):
        return os.environ["CA_CERT"]
    for pat in ("certs/ca*.crt", "certs/ca*.pem", "fog/mqtt/config/certs/ca*.crt", "fog/mqtt/config/certs/ca*.pem", "fog/mqtt/certs/ca*.crt"):
        hits = sorted(glob.glob(str(SRC / pat)))
        if hits:
            return hits[0]
    return None


def attempt(user, pwd, tls):
    """-> 'connected' | 'refused:<reason>' | 'error:<ExceptionName>' | 'timeout'"""
    c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"d10-{os.getpid()}-{time.time_ns()}")
    ev, res = threading.Event(), {}

    def on_connect(cl, ud, flags, rc, props=None):
        res["rc"] = rc
        ev.set()
    c.on_connect = on_connect
    if user:
        c.username_pw_set(user, pwd)
    tls(c)
    try:
        c.connect(HOST, PORT, keepalive=10)
    except Exception as e:                      # TLS handshake failure raises here
        return f"error:{type(e).__name__}"
    c.loop_start()
    ok = ev.wait(6)
    c.loop_stop()
    try:
        c.disconnect()
    except Exception:
        pass
    if not ok:
        return "timeout"
    return "connected" if not res["rc"].is_failure else f"refused:{res['rc']}"


def main():
    env = load_env()
    user, pwd = env.get("VIEWER_USER"), env.get("VIEWER_PASSWORD")
    if not (user and pwd):
        print("FAIL: VIEWER_USER / VIEWER_PASSWORD missing in .env")
        return 1
    ca = find_ca()
    print(f"broker {HOST}:{PORT}, CA = {ca}")
    results = []

    def check(name, got, want_connected):
        ok = (got == "connected") == want_connected
        results.append(ok)
        print(f"{'PASS' if ok else 'FAIL'} {name}: {got}")

    # A. TLS but CA not trusted (client without the right certificate), valid credentials -> must not connect
    check("A TLS client without the broker CA is refused", attempt(user, pwd, lambda c: c.tls_set(cert_reqs=ssl.CERT_REQUIRED)), False)
    # B. plain TCP on the TLS port, valid credentials -> must not connect
    check("B plain (non-TLS) client on 8883 is refused", attempt(user, pwd, lambda c: None), False)
    if not ca or not os.path.exists(ca):
        print("FAIL: CA certificate not found (set CA_CERT=/path/to/ca.crt); C and D not run")
        return 1

    def with_ca(c):
        c.tls_set(ca_certs=ca, cert_reqs=ssl.CERT_REQUIRED)
        c.tls_insecure_set(True)                # CA is still verified; only the host name check is off
    # C. right CA, wrong password -> broker must refuse
    check("C right CA, wrong password is refused", attempt(user, pwd + "-wrong", with_ca), False)
    # D. positive control: right CA + right credentials must connect (otherwise A-C prove nothing)
    check("D right CA + right credentials connects (control)", attempt(user, pwd, with_ca), True)
    n = len(results)
    print(f"TLS REFUSAL: {sum(results)}/{n} PASS")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
