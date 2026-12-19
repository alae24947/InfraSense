"""Jalon 2: check the Wokwi evidence saved in 03_Simulation/ (README §2b Tasks 1-5).

Usage:  python 02_Code_Source/scripts/check_wokwi_evidence.py
For every expected file: MISSING, or each required serial line PASS/FAIL. Runs IT-1 on the broker log,
the chronogram plot and the on-device IT-8 check when their files exist. Exit 0 only if everything passes.
IT-1 on the broker log tolerates only the known P5 rejection (f_hz outside the 1-20 Hz band, README §3) and
names it. No video: team decision of 6 Dec 2026 (the professor runs the public Wokwi link), so none is checked.
"""
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SIM = ROOT / "03_Simulation"
S = ROOT / "02_Code_Source" / "scripts"
PUB = SIM / "mqtt_logs" / "2026-12-06_task2"   # Wokwi on broker.emqx.io, 6 Dec 2026 (Test A)

# file -> list of (label, regex that must appear in the file)
EXPECT = {
    SIM / "serial" / "task1_boot.txt": [
        ("boot banner", r"InfraSense edge-\S+ .*mode=PUBLIC"),
        ("MPU6050 found", r"MPU6050 OK"),
        ("4 tasks + 100 Hz timer", r"tasks started: acq\(4,c1\) proc\(3,c1\) comm\(2,c0\) env\(1,c0\), timer 100 Hz"),
        ("Wi-Fi", r"WiFi OK ip="),
        ("MQTT connected, status + subscribe OK", r"MQTT connected host=\S+ .*status_ok=1 sub_ok=1"),
        ("telemetry line", r"\[TEL\] seq=\d+ .*f_hz="),
    ],
    SIM / "serial" / "task2_mqtt.txt": [
        ("QoS 1 alert acknowledged", r"\[ALERT q1\] seq=\d+ ok=1"),
        ("cmd/model received", r"\[RX\] \S+/cmd/model"),
        ("cmd/model applied", r"\[CMD\] applied"),
        ("older cmd/model rejected", r"\[CMD\] rejected: version not newer"),
    ],
    PUB / "sub_public.log": [
        ("telemetry on the broker", r"/telemetry \{"),
        ("alert on the broker", r"/alert \{"),
        ("status online", r"/status \{.*\"online\""),
        ("Last Will offline", r"/status \{.*\"offline\""),
        ("cmd/model on the broker", r"/cmd/model \{"),
    ],
    SIM / "serial" / "task3_stats_chrono.txt": [
        ("stats line (jitter)", r"\[STATS\] uptime=\d+s jitter"),
        ("uptime >= 60 s at stats", r"\[STATS\] uptime=([6-9]\d|\d{3,})s"),
        ("chronogram captured", r"\[TR\] end"),
    ],
    SIM / "serial" / "task4_shock.txt": [
        ("shock detected, buzzer latency", r"\[SHOCK\] .*buzzer latency=\d+ us"),
        ("shock alert sent QoS 1", r"\[ALERT q1\] seq=\d+ ok=1"),
    ],
    SIM / "serial" / "task4_it7_network_cut.txt": [
        ("broker unreachable", r"MQTT connect failed"),
        ("alarm still fires (IT-7)", r"\[SHOCK\] .*buzzer latency"),
    ],
    SIM / "it8" / "serial_device.txt": [
        ("IT-8 replay finished", r"IT8 end"),
    ],
}
EXTRA_FILES = [  # not machine-checked, only presence
    (SIM / "wokwi_links.txt", "public link line", r"https://wokwi\.com/projects/\d+"),
]


def run(label, cmd, known=None):
    """PASS if exit 0, or if every REJECT line matches known = (regex, name of the documented issue)."""
    r = subprocess.run(cmd, capture_output=True, text=True, cwd=ROOT)
    out = (r.stdout + r.stderr).strip().splitlines()
    rejects = [line for line in out if line.startswith("REJECT")]
    ok = r.returncode == 0 or bool(known and rejects and all(re.search(known[0], line) for line in rejects))
    note = f" ({len(rejects)} rejected = {known[1]})" if ok and rejects else ""
    print(f"  {'PASS' if ok else 'FAIL'} {label}: {(out[-1:] or [''])[0]}{note}")
    return ok


def main():
    ok = True
    for f, rules in EXPECT.items():
        rel = f.relative_to(ROOT)
        if not f.exists():
            print(f"MISSING {rel}")
            ok = False
            continue
        text = f.read_text(encoding="utf-8", errors="replace")
        print(f"{rel}")
        for label, rx in rules:
            hit = re.search(rx, text) is not None
            ok &= hit
            print(f"  {'PASS' if hit else 'FAIL'} {label}")
    for f, label, rx in EXTRA_FILES:
        hit = f.exists() and re.search(rx, f.read_text(encoding="utf-8")) is not None
        ok &= hit
        print(f"{f.relative_to(ROOT)}\n  {'PASS' if hit else 'FAIL'} {label}")

    py = sys.executable
    print("Tools on the saved files")
    if (PUB / "sub_public.log").exists():
        ok &= run("IT-1 on the public-broker capture", [py, str(S / "validate_contract.py"), "--log", str(PUB / "sub_public.log")],
                  known=(r"\[telemetry\]: f_hz \S+ outside band", "known P5: f_hz past a band edge in a shock window"))
    chrono = SIM / "serial" / "task3_stats_chrono.txt"
    if chrono.exists() and "[TR] end" in chrono.read_text(encoding="utf-8", errors="replace"):
        ok &= run("chronogram SVG", [py, str(S / "plot_chronogram.py"), str(chrono), "-o", str(SIM / "chronogram" / "chronogram.svg")])
    it8 = SIM / "it8" / "serial_device.txt"
    if it8.exists():
        ok &= run("IT-8 on device", [py, str(S / "it8_serial_check.py"), str(it8)])
    print("03_Simulation/video/\n  INFO no video (team decision, 6 Dec): the professor runs the public link of wokwi_links.txt")
    print("\nWOKWI EVIDENCE:", "COMPLETE" if ok else "INCOMPLETE (see MISSING / FAIL above)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
