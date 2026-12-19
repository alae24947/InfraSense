"""On-device IT-8: parse the `IT8 {...}` lines printed by the it8 firmware build (serial capture) and check them
against the Python reference with check_vectors.py, one vector file at a time (README P4).
Usage: python 02_Code_Source/scripts/it8_serial_check.py SERIAL.txt     Exit 0 = 0 FAIL.
"""
import json
import subprocess
import sys
import tempfile
from pathlib import Path

PRE = Path(__file__).resolve().parents[1] / "ia" / "data_preprocessing"


def main(path):
    per_file = {}
    for line in Path(path).read_text(encoding="utf-8", errors="replace").splitlines():
        i = line.find("IT8 {")
        if i < 0:
            continue
        r = json.loads(line[i + 4:])
        per_file.setdefault(r.pop("file"), {})[r.pop("name")] = r
    if not per_file:
        sys.exit("no 'IT8 {...}' lines in the capture")
    rc = 0
    for fn, res in per_file.items():
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as t:
            json.dump(res, t)
        rc |= subprocess.run([sys.executable, "check_vectors.py", fn, "--results", t.name], cwd=PRE).returncode
        Path(t.name).unlink()
    us = [r.get("us", 0) for res in per_file.values() for r in res.values()]
    print(f"\nIT-8 on-device: {'PASS (0 FAIL)' if rc == 0 else 'FAIL'}; compute_features time mean {sum(us) / len(us):.0f} us, "
          f"max {max(us)} us (simulator [I])")
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
