#!/usr/bin/env python3
"""YAS-5 parity check: compare the ESP32 C++ features with Alae's vectors.

The feature code is NOT copied here. This script extracts the block between
the markers in firmware.ino, compiles it with the host g++, runs it on the
six windows of 02_Code_Source/ia/data_preprocessing/test_vectors.json and
checks the contract tolerance from contract/params.json.

This proves numerical parity on the host. It is not a replacement for the
Wokwi run: the Wokwi chronogram and the real ESP32 timing stay [I].

Usage:
    python3 02_Code_Source/edge/test/feature_parity_check.py
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BEGIN = "// ===== BEGIN FEATURE PARITY BLOCK"
END = "// ===== END FEATURE PARITY BLOCK"


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    sys.exit(1)


def read_defines(config_path: Path) -> dict[str, str]:
    defines: dict[str, str] = {}
    pattern = re.compile(r"^#define\s+([A-Z][A-Z0-9_]*)\s+(.+?)\s*$")
    for line in config_path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line)
        if match:
            value = match.group(2).split("//", 1)[0].strip()
            defines[match.group(1)] = value
    return defines


def main() -> None:
    edge = Path(__file__).resolve().parents[1]
    source = Path(__file__).resolve().parents[2]
    firmware_path = edge / "firmware.ino"
    config_path = edge / "config.h"
    params_path = source / "contract" / "params.json"
    vectors_path = source / "ia" / "data_preprocessing" / "test_vectors.json"

    for path in (firmware_path, config_path, params_path, vectors_path):
        if not path.is_file():
            fail(f"missing required file: {path}")

    params = json.loads(params_path.read_text(encoding="utf-8"))
    vectors = json.loads(vectors_path.read_text(encoding="utf-8"))

    # 1) config.h must mirror the contract (YAS-2).
    defines = read_defines(config_path)
    expected = {
        "SAMPLE_RATE_HZ": params["sampling_rate_hz"],
        "WINDOW_SAMPLES": params["window_samples"],
        "TELEMETRY_EVERY_N_WINDOWS": params["telemetry_every_n_windows"],
        "FFT_MIN_HZ": params["fft_band_hz"][0],
        "FFT_MAX_HZ": params["fft_band_hz"][1],
        "MIN_RMS_G": params["min_rms_g"],
        "FALLBACK_SAMPLE_RATE_HZ": params["fallback"]["sampling_rate_hz"],
    }
    for name, value in expected.items():
        if name not in defines:
            fail(f"config.h does not define {name}")
        if float(defines[name].rstrip("fF")) != float(value):
            fail(
                f"config.h {name}={defines[name]!r} does not match "
                f"contract/params.json value {value!r}"
            )
    print("OK: config.h mirrors contract/params.json")

    # 2) Extract the real firmware feature block (single source of truth).
    firmware = firmware_path.read_text(encoding="utf-8")
    if BEGIN not in firmware or END not in firmware:
        fail("feature parity markers are missing from firmware.ino")
    block = firmware.split(BEGIN, 1)[1].split("\n", 1)[1].split(END, 1)[0]

    # 3) Generate a tiny host harness around that exact block.
    lines = [
        "#include <cmath>",
        "#include <cstdio>",
        "#define PI 3.14159265358979323846",
        f"#define WINDOW_SAMPLES {int(params['window_samples'])}",
        f"#define FFT_MIN_HZ {float(params['fft_band_hz'][0])!r}",
        f"#define FFT_MAX_HZ {float(params['fft_band_hz'][1])!r}",
        f"#define MIN_RMS_G {float(params['min_rms_g'])!r}",
        "struct FeatureSet { double rms_g; double peak_g; double crest; double f_hz; };",
        "static double fftReal[WINDOW_SAMPLES];",
        "static double fftImag[WINDOW_SAMPLES];",
        block,
        "int main() {",
    ]
    for index, vector in enumerate(vectors["vectors"]):
        window = vector["window"]
        if len(window) != int(params["window_samples"]):
            fail(f"{vector['name']}: expected {params['window_samples']} samples, got {len(window)}")
        values = ", ".join(f"{float(x)!r}f" for x in window)
        lines.append(f"  static const float w{index}[WINDOW_SAMPLES] = {{ {values} }};")
    lines.append("  struct Test { const char *name; const float *w; double rms, peak, crest, f; };")
    lines.append("  Test tests[] = {")
    for index, vector in enumerate(vectors["vectors"]):
        expected_values = vector["expected"]
        lines.append(
            f'    {{"{vector["name"]}", w{index}, '
            f'{float(expected_values["rms_g"])!r}, {float(expected_values["peak_g"])!r}, '
            f'{float(expected_values["crest"])!r}, {float(expected_values["f_hz"])!r}}},'
        )
    lines.append("  };")
    lines.append(
        r"""
  const double rel_tol = TOL_REL;
  const double f_tol = TOL_ABS_F;
  int passed = 0;
  int count = (int)(sizeof(tests) / sizeof(tests[0]));
  for (int i = 0; i < count; ++i) {
    Test &t = tests[i];
    FeatureSet out = computeFeatures(t.w, WINDOW_SAMPLES, FS_HZ);
    auto rel = [](double a, double b) { return b == 0.0 ? std::fabs(a - b) : std::fabs(a - b) / std::fabs(b); };
    double er = rel(out.rms_g, t.rms);
    double ep = rel(out.peak_g, t.peak);
    double ec = rel(out.crest, t.crest);
    double ef = std::fabs(out.f_hz - t.f);
    bool ok = er <= rel_tol && ep <= rel_tol && ec <= rel_tol && ef <= f_tol;
    if (ok) ++passed;
    std::printf("%-26s %s  rms %.9f  peak %.9f  crest %.9f  f %.9f  (rel %.2e/%.2e/%.2e, df %.2e)\n",
                t.name, ok ? "PASS" : "FAIL", out.rms_g, out.peak_g, out.crest, out.f_hz,
                er, ep, ec, ef);
  }
  std::printf("RESULT: %d/%d vectors within contract tolerance\n", passed, count);
  return passed == count ? 0 : 1;
}"""
    )
    source_code = "\n".join(lines)
    source_code = source_code.replace("TOL_REL", repr(float(vectors["tolerance"]["rms_peak_crest_rel"])))
    source_code = source_code.replace("TOL_ABS_F", repr(float(vectors["tolerance"]["f_hz_abs"])))
    source_code = source_code.replace("FS_HZ", repr(float(params["sampling_rate_hz"])))

    compiler = shutil.which("g++")
    if compiler is None:
        fail("g++ not found; install it to run the host parity check")

    with tempfile.TemporaryDirectory(prefix="infrasense-parity-") as tmp:
        cpp_path = Path(tmp) / "feature_check.cpp"
        exe_path = Path(tmp) / "feature_check"
        cpp_path.write_text(source_code, encoding="utf-8")
        build = subprocess.run(
            [compiler, "-O2", "-std=c++17", "-Wall", "-Wextra", str(cpp_path), "-o", str(exe_path)],
            text=True,
            capture_output=True,
        )
        if build.returncode != 0:
            print(build.stdout)
            print(build.stderr, file=sys.stderr)
            fail("host compilation failed")
        run = subprocess.run([str(exe_path)], text=True, capture_output=True, timeout=120)
        print(run.stdout, end="")
        if run.returncode != 0:
            if run.stderr:
                print(run.stderr, file=sys.stderr)
            fail("feature parity failed")


if __name__ == "__main__":
    main()
