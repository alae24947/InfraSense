"""R4 chronogram: turn the firmware's `[TR]` trace into an SVG timeline + a per-task timing summary.

Usage:  python 02_Code_Source/scripts/plot_chronogram.py SERIAL.txt [-o chronogram.svg] [--start-ms 0] [--ms N]
        (default: the whole trace; --start-ms/--ms draw a zoom, e.g. --start-ms 530 --ms 40)
Input lines (anything else is ignored):  [TR] <micros> <task 0..3> <start 1|0>
        (the firmware prints them at 65 s after boot, or after the serial command `c`)
Output: SVG (one row per task, a bar per execution) + per-task stats printed (runs, mean/max duration,
        share of the trace, acq period) + how often acq (prio 4) ran inside a proc run (prio 3) on core 1.
Timing is from the simulator clock: label [I] in the report.
"""
import argparse
import math
import re
import statistics as st
import sys
from pathlib import Path

TASKS = ["acq (prio 4, core 1)", "proc (prio 3, core 1)", "comm (prio 2, core 0)", "env (prio 1, core 0)"]
COLORS = ["#2b6cb0", "#c05621", "#2f855a", "#6b46c1"]
LINE = re.compile(r"\[TR\]\s+(\d+)\s+([0-3])\s+([01])\s*$")
STEPS = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000, 2000, 5000]


def parse(text):
    """Return ({task: [(start_us, end_us), ...]}, trace length in us), times relative to the first event."""
    ev = [(int(m.group(1)), int(m.group(2)), int(m.group(3))) for m in map(LINE.search, text.splitlines()) if m]
    if not ev:
        raise SystemExit("no [TR] lines found (wait 70 s after boot or send 'c', then copy the serial output)")
    t0 = ev[0][0]
    runs = {k: [] for k in range(4)}
    open_ = {}
    for us, task, start in ev:
        us -= t0
        if start:
            open_[task] = us
        elif task in open_:
            runs[task].append((open_.pop(task), us))
    return runs, ev[-1][0] - t0


def stats(runs, length_us):
    out = []
    for k, r in runs.items():
        if not r:
            out.append(f"{TASKS[k]:<24} no runs"); continue
        d = [b - a for a, b in r]
        line = (f"{TASKS[k]:<24} runs={len(r):4d} dur mean={st.mean(d):8.1f} us max={max(d):7d} us"
                f" share={100 * sum(d) / max(length_us, 1):5.2f}%")
        if k == 0 and len(r) > 2:
            p = [r[i + 1][0] - r[i][0] for i in range(len(r) - 1)]
            line += f" | period mean={st.mean(p):.1f} us sd={st.pstdev(p):.1f} min={min(p)} max={max(p)} [I]"
        out.append(line)
    inside = sum(1 for a, b in runs[0] for pa, pb in runs[1] if pa < a and b < pb)
    out.append(f"trace length {length_us / 1000:.1f} ms; core 1: acq (prio 4) ran {inside} times inside a proc run "
               f"(prio 3) = proc preempted" if runs[1] else f"trace length {length_us / 1000:.1f} ms; no proc run in the trace")
    return out


def svg(runs, start_ms, ms):
    W, H, X0, ROW = 1000, 60 + 50 * 4, 190, 50
    lo, span = start_ms * 1000, ms * 1000
    hi = lo + span
    sx = (W - X0 - 20) / span
    what = "whole trace" if start_ms == 0 and ms >= max((b for r in runs.values() for _, b in r), default=0) / 1000 \
        else f"{start_ms}-{start_ms + ms} ms of the trace"
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" font-family="sans-serif" font-size="12">',
         f'<rect width="{W}" height="{H}" fill="white"/>',
         f'<text x="{X0}" y="20" font-size="14">InfraSense Edge chronogram ({what}, simulator clock [I])</text>']
    for k in range(4):
        y = 40 + k * ROW
        s.append(f'<text x="10" y="{y + 22}">{TASKS[k]}</text>')
        s.append(f'<line x1="{X0}" y1="{y + 30}" x2="{W - 20}" y2="{y + 30}" stroke="#ccc"/>')
        for a, b in runs[k]:
            if b < lo:
                continue
            if a > hi:
                break
            a2, b2 = max(a, lo), min(b, hi)
            w = max((b2 - a2) * sx, 1.0)
            s.append(f'<rect x="{X0 + (a2 - lo) * sx:.2f}" y="{y + 8}" width="{w:.2f}" height="22" fill="{COLORS[k]}"/>')
    step = next((v for v in STEPS if ms / v <= 12), STEPS[-1])
    for t in range(math.ceil(start_ms / step) * step, start_ms + ms + 1, step):
        x = X0 + (t - start_ms) * 1000 * sx
        s.append(f'<line x1="{x:.1f}" y1="{H - 25}" x2="{x:.1f}" y2="{H - 20}" stroke="black"/>')
        s.append(f'<text x="{x:.1f}" y="{H - 6}" text-anchor="middle">{t} ms</text>')
    s.append("</svg>")
    return "\n".join(s)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("serial")
    ap.add_argument("-o", "--out", default=None)
    ap.add_argument("--start-ms", type=int, default=0, help="left edge of the drawing, ms after the first event")
    ap.add_argument("--ms", type=int, default=None, help="width of the drawing in ms (default: up to the end of the trace)")
    a = ap.parse_args()
    runs, length_us = parse(Path(a.serial).read_text(encoding="utf-8", errors="replace"))
    print("\n".join(stats(runs, length_us)))
    if a.ms is None:
        rest = max(length_us / 1000 - a.start_ms, 1)
        step = next((v for v in STEPS if rest / v <= 12), STEPS[-1])
        a.ms = math.ceil(rest / step) * step
    out = Path(a.out or Path(a.serial).with_suffix(".svg"))
    out.write_text(svg(runs, a.start_ms, a.ms), encoding="utf-8")
    print(f"wrote {out}")
    sys.exit(0)
