"""D2 consistency check (CdC F.6): the Edge model on the PC and in the simulator must give the same outputs.

Compares, row by row, the [REPLAY] lines of the PC replay (scripts/run_replay_edge_host.sh ->
03_Simulation/checks/replay_edge.log) with a Wokwi serial capture of the firmware built with -DREPLAY_MODE=1.

  python 02_Code_Source/scripts/check_replay_parity.py [--pc LOG] [--wokwi CAPTURE]

Compared per row i: pred (model output) and, when both logs have them (firmware with the Jalon 3 option B alarm),
rule and alarm. A capture of an older firmware (pred only) is compared on pred. Exit 0 = identical on every row and
both logs cover the same rows; the known fault-row false positive (row 18) is listed, not hidden.
"""
import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PC = ROOT / "03_Simulation" / "checks" / "replay_edge.log"
DEFAULT_WOKWI = ROOT / "03_Simulation" / "serial" / "d2_replay_wokwi_final.txt"
ROW = re.compile(r"\[REPLAY\] i=(\d+) seq=(\d+) class=(\d+) shock=(\d+) fault=(\d+) pred=(-?\d+) expect=(\d+) (\S+)"
                 r"(?: rule=(\d) alarm=(\w+))?")


def rows(path):
    out = {}
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        m = ROW.search(line)
        if m:
            i, seq, cls, shock, fault, pred, expect, status, rule, alarm = m.groups()
            out[int(i)] = {"seq": seq, "class": cls, "shock": shock, "fault": fault, "pred": pred, "expect": expect,
                           "status": status, "rule": rule, "alarm": alarm}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pc", default=str(DEFAULT_PC))
    ap.add_argument("--wokwi", default=str(DEFAULT_WOKWI))
    a = ap.parse_args()
    for p in (a.pc, a.wokwi):
        if not Path(p).exists():
            sys.exit(f"FAIL missing {p}")
    pc, wk = rows(a.pc), rows(a.wokwi)
    print(f"PC    {a.pc}: {len(pc)} rows")
    print(f"Wokwi {a.wokwi}: {len(wk)} rows")
    ok = bool(pc) and set(pc) == set(wk)
    print(f"{'PASS' if ok else 'FAIL'} same rows in both logs")
    fields = ["seq", "class", "shock", "fault", "expect", "pred"]
    with_alarm = all(r["alarm"] for r in pc.values()) and all(r["alarm"] for r in wk.values())
    if with_alarm:
        fields += ["rule", "alarm"]
    diff = [(i, f, pc[i][f], wk[i][f]) for i in sorted(set(pc) & set(wk)) for f in fields if pc[i][f] != wk[i][f]]
    for i, f, x, y in diff:
        print(f"FAIL row {i}: {f} PC={x} Wokwi={y}")
    print(f"{'PASS' if not diff else 'FAIL'} identical {', '.join(fields)} on {len(set(pc) & set(wk))} rows"
          + ("" if with_alarm else " (capture without the option B fields: model output only)"))
    mism = [i for i in sorted(pc) if pc[i]["pred"] != pc[i]["expect"]]
    print(f"INFO model vs shock_label: {len(pc) - len(mism)}/{len(pc)} match; mismatches on rows {mism} "
          f"({', '.join(pc[i]['status'] for i in mism) or 'none'}), the same on the PC and on Wokwi")
    if with_alarm:
        tp = sum(r["alarm"] != "none" and r["shock"] == "1" for r in pc.values())
        fp = sum(r["alarm"] != "none" and r["shock"] == "0" for r in pc.values())
        fn = sum(r["alarm"] == "none" and r["shock"] == "1" for r in pc.values())
        print(f"INFO alarm rule OR model on these rows: tp={tp} fp={fp} fn={fn}")
    ok = ok and not diff
    print(f"\nREPLAY PARITY: {'PASS' if ok else 'FAIL'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
