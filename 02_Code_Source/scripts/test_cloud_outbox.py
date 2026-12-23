"""D6 test: Fog -> Cloud store-and-forward. No broker, no Docker, no real Cloud needed (uses fake_cloud_api.py).

  python 02_Code_Source/scripts/test_cloud_outbox.py        # expected: ALL PASS, exit 0

What it proves:
  1-3  the SQLite outbox: queue, no double queuing, order, sent / failed bookkeeping;
  4    the API key is sent, and a wrong key leaves the message waiting (never lost);
  5    a retry of a message the Cloud already has is stored once (X-Message-Id);
  6    Cloud outage: 50 messages, the Cloud stops after the first 20 and comes back later -> all 50 arrive, once each,
       in order. This is the "Cloud arrêté puis relancé, aucun message perdu" test of task D6.
"""
import socket
import sys
import time
from pathlib import Path

SRC = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SRC / "fog" / "storage")); sys.path.insert(0, str(SRC / "fog" / "service")); sys.path.insert(0, str(SRC / "scripts"))
from store import Store  # noqa: E402
import cloud_sender  # noqa: E402
from cloud_sender import CloudSender  # noqa: E402
from fake_cloud_api import FakeCloud  # noqa: E402

KEY = "test-key"
results = []


def check(name, ok, detail=""):
    results.append(ok)
    print(f"{'PASS' if ok else 'FAIL'} {name}{(' - ' + detail) if detail else ''}", flush=True)


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def state_msg(i):
    return {"schema": 1, "bldg": "building1", "ts_ms": 1765000000000 + i * 10240, "state": 0, "f_med_hz": 6.84,
            "f_comp_hz": 6.83, "resid_rel": 0.001, "n_valid": 12}


def wait_until(cond, timeout_s):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        if cond():
            return True
        time.sleep(0.1)
    return cond()


def main():
    # 1-3: outbox bookkeeping
    st = Store(":memory:")
    a = st.outbox_add("state", "state:building1:1", state_msg(1))
    b = st.outbox_add("state", "state:building1:1", state_msg(1))
    st.outbox_add("alert", "alert:building1:n1:7:2", {"type": "shock"})
    check("1 outbox: queued once, the same msg_id twice is ignored", a and not b and st.count("outbox") == 2)
    p = st.outbox_pending()
    check("2 outbox: oldest first", [r[2] for r in p] == ["state:building1:1", "alert:building1:n1:7:2"])
    st.outbox_mark_failed(p[0][0], "test error")
    st.outbox_mark_sent(p[1][0])
    rows = st.db.execute("SELECT msg_id, sent, tries, last_error FROM outbox ORDER BY id").fetchall()
    check("3 outbox: failed stays pending with its error, sent leaves the queue",
          rows == [("state:building1:1", 0, 1, "test error"), ("alert:building1:n1:7:2", 1, 1, None)]
          and len(st.outbox_pending()) == 1)

    # 4: API key
    port = free_port()
    fake = FakeCloud(KEY).start(port=port)
    st = Store(":memory:")
    st.outbox_add("state", "state:building1:2", state_msg(2))
    bad = CloudSender(st, f"http://127.0.0.1:{port}", api_key="wrong", log=lambda t: None)
    sent, err = bad.run_once()
    check("4a wrong API key: refused (401) and the message keeps waiting",
          sent == 0 and err == "HTTP 401" and st.count("outbox", "sent = 0") == 1, f"error={err}")
    good = CloudSender(st, f"http://127.0.0.1:{port}", api_key=KEY, log=lambda t: None)
    sent, err = good.run_once()
    check("4b right API key: sent, outbox empty", sent == 1 and err is None and st.count("outbox", "sent = 0") == 0)

    # 5: a retry of a message the Cloud already stored (its answer was lost) is stored once
    before = fake.counts()["unique"]
    e1 = good.post("state", "state:building1:2", state_msg(2))
    c = fake.counts()
    check("5 same X-Message-Id sent again: accepted, stored once",
          e1 is None and c["unique"] == before and c["duplicates"] == 1, str(c))

    # 5b: a message the Cloud refuses (422) must not block the ones behind it; it stays in the Fog SQLite
    fake.refuse_ids.add("state:building1:bad")
    st.outbox_add("state", "state:building1:bad", state_msg(3))
    st.outbox_add("state", "state:building1:after", state_msg(4))
    sent, err = good.run_once()
    row = st.db.execute("SELECT sent, last_error FROM outbox WHERE msg_id = 'state:building1:bad'").fetchone()
    check("5b refused message (422): set aside (sent=2, error kept), the next one is sent, nothing waits",
          sent == 1 and err is None and row == (2, "HTTP 422") and st.count("outbox", "sent = 0") == 0
          and good.stats["refused"] == 1, f"sent={sent} err={err} row={row}")
    fake.stop()

    # 6: Cloud outage with the real background thread
    cloud_sender.BACKOFF_MAX_S = 2.0          # keep the test short: retries every <= 2 s instead of <= 30 s
    port = free_port()
    fake = FakeCloud(KEY).start(port=port)
    st = Store(":memory:")
    logs = []
    snd = CloudSender(st, f"http://127.0.0.1:{port}", api_key=KEY, log=logs.append).start()
    for i in range(20):
        st.outbox_add("state", f"state:building1:{100 + i}", state_msg(100 + i)); snd.notify()
    ok_first = wait_until(lambda: fake.counts()["unique"] == 20, 10)
    fake.stop()                                # Cloud down
    for i in range(20, 50):
        st.outbox_add("state", f"state:building1:{100 + i}", state_msg(100 + i)); snd.notify()
    time.sleep(3)
    waiting = st.count("outbox", "sent = 0")
    check("6a Cloud down: the 30 new messages wait in the outbox", ok_first and waiting == 30, f"waiting={waiting}")
    fake = FakeCloud(KEY).start(port=port)     # Cloud back (empty fake: it counts only what arrives now)
    ok = wait_until(lambda: st.count("outbox", "sent = 0") == 0, 20)
    c = fake.counts()
    snd.stop()
    fake.stop()
    check("6b Cloud back: the 30 waiting messages arrive, once each, nothing lost",
          ok and c["unique"] == 30 and c["duplicates"] == 0, str(c))
    order = [r[0] for r in st.db.execute("SELECT msg_id FROM outbox ORDER BY sent_ms, id").fetchall()]
    check("6c order kept: sent in the order they were queued", order == [f"state:building1:{100 + i}" for i in range(50)])
    check("6d the sender logged the outage and the return",
          any("unreachable" in t for t in logs) and any("back online" in t for t in logs))

    n_fail = results.count(False)
    print(f"SUMMARY: {len(results) - n_fail} PASS, {n_fail} FAIL")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
