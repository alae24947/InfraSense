"""D6/D10: after the Docker E2E run, the Cloud container must hold what the Fog forwarded (outbox -> API).
Reads 02_Code_Source/.env (CLOUD_API_KEY). Usage: python scripts/check_cloud_data.py [--url http://localhost:8000]
[--bldg building1] [--wait 60]. Exit 0 = all PASS."""
import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]


def env_key():
    p = SRC / ".env"
    for line in (p.read_text(encoding="utf-8").splitlines() if p.exists() else []):
        if line.strip().startswith("CLOUD_API_KEY="):
            return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def get(url, key):
    req = urllib.request.Request(url, headers={"X-API-Key": key})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8000")
    ap.add_argument("--bldg", default="building1")
    ap.add_argument("--wait", type=int, default=60, help="seconds to wait for the outbox to drain")
    a = ap.parse_args()
    key = env_key()
    ok = []

    def check(name, cond, detail):
        ok.append(bool(cond))
        print(f"{'PASS' if cond else 'FAIL'} {name}: {detail}")

    end = time.time() + a.wait
    while True:
        counts = get(f"{a.url}/api/compteurs", key)
        rows = get(f"{a.url}/api/etat?bldg={a.bldg}", key)
        row = next((r for r in rows if r.get("bldg") == a.bldg), None)
        if (row and row.get("etat") and counts.get("mesures", 0) > 0 and counts.get("etats", 0) > 0) or time.time() > end:
            break
        time.sleep(2)
    print("compteurs:", json.dumps(counts))
    check("Cloud stored telemetry from the Fog (mesures > 0)", counts.get("mesures", 0) > 0, counts.get("mesures"))
    check("Cloud stored Fog decisions (etats > 0)", counts.get("etats", 0) > 0, counts.get("etats"))
    check("Cloud stored alerts (alertes > 0, 2 shocks sent)", counts.get("alertes", 0) > 0, counts.get("alertes"))
    etat = (row or {}).get("etat") or {}
    check(f"/api/etat?bldg={a.bldg} has the latest Fog state", etat.get("state") in (0, 1, 2),
          json.dumps(etat)[:200] if etat else "none")
    print(f"CLOUD DATA: {sum(ok)}/{len(ok)} PASS")
    return 0 if all(ok) else 1


if __name__ == "__main__":
    sys.exit(main())
