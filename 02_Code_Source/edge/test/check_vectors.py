#!/usr/bin/env python3
"""YAS-5 vector checker for the ESP32 Edge firmware.

Compiles the exact feature block extracted from firmware.ino with the host
g++ and compares it, vector by vector, with a JSON vector file.

Default vector file:
    02_Code_Source/ia/data_preprocessing/test_vectors.json

Examples:
    python3 02_Code_Source/edge/test/check_vectors.py --results
    python3 02_Code_Source/edge/test/check_vectors.py --results --vectors \
        02_Code_Source/ia/data_preprocessing/test_vectors_extra.json

The firmware itself is never changed here. This is a host check [M]; the
Wokwi timing/chronogram remains [I].
"""

from __future__ import annotations

import argparse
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


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--vectors",
        type=Path,
        default=None,
        help="JSON vector file (default: ia/data_preprocessing/test_vectors.json)",
    )
    parser.add_argument(
        "--results",
        action="store_true",
        help="print one detailed line per vector instead of only the summary",
    )
    parser.add_argument(
        "--json-out",
        type=Path,
        default=None,
        help="also write C++ results as JSON for Alae's check_vectors.py --results",
    )
    return parser.parse_args(argv)


def read_defines(config_path: Path) -> dict[str, str]:
    defines: dict[str, str] = {}
    pattern = re.compile(r"^#define\s+([A-Z][A-Z0-9_]*)\s+(.+?)\s*$")
    for line in config_path.read_text(encoding="utf-8").splitlines():
        match = pattern.match(line)
        if match:
            defines[match.group(1)] = match.group(2).split("//", 1)[0].strip()
    return defines


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    here = Path(__file__).resolve()
    edge = here.parents[1]
    source = here.parents[2]

    firmware_path = edge / "firmware.ino"
    config_path = edge / "config.h"
    params_path = source / "contract" / "params.json"
    vectors_path = (
        args.vectors.resolve()
        if args.vectors is not None
        else source / "ia" / "data_preprocessing" / "test_vectors.json"
    )

    for path in (firmware_path, config_path, params_path, vectors_path):
        if not path.is_file():
            fail(f"missing required file: {path}")

    params = json.loads(params_path.read_text(encoding="utf-8"))
    vectors = json.loads(vectors_path.read_text(encoding="utf-8"))
    print(f"VECTOR_FILE: {vectors_path}")

    # YAS-2: config.h must mirror the frozen contract.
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

    vector_params = vectors.get("params")
    if isinstance(vector_params, dict) and vector_params != params:
        print("NOTE: vector-file params differ from contract/params.json; "
              "using contract values for the firmware build.")
    tolerance = vectors.get("tolerance") or params["tolerance"]
    rel_tol = float(tolerance["rms_peak_crest_rel"])
    f_tol = float(tolerance["f_hz_abs"])

    # Single source of truth: extract the marked block from firmware.ino.
    firmware = firmware_path.read_text(encoding="utf-8")
    if BEGIN not in firmware or END not in firmware:
        fail("feature parity markers are missing from firmware.ino")
    block = firmware.split(BEGIN, 1)[1].split("\n", 1)[1].split(END, 1)[0]

    n = int(params["window_samples"])
    fs = float(params["sampling_rate_hz"])
    lines = [
        "#include <cmath>",
        "#include <cstdio>",
        "#define PI 3.14159265358979323846",
        f"#define WINDOW_SAMPLES {n}",
        f"#define FFT_MIN_HZ {float(params['fft_band_hz'][0])!r}",
        f"#define FFT_MAX_HZ {float(params['fft_band_hz'][1])!r}",
        f"#define MIN_RMS_G {float(params['min_rms_g'])!r}",
        f"#define JSON_PATH {json.dumps(str(args.json_out.resolve()) if args.json_out else '')}",
        "struct FeatureSet { double rms_g; double peak_g; double crest; double f_hz; };",
        "static double fftReal[WINDOW_SAMPLES];",
        "static double fftImag[WINDOW_SAMPLES];",
        block,
        "int main() {",
    ]

    for index, vector in enumerate(vectors["vectors"]):
        window = vector.get("window")
        if window is None:
            window = vector.get("x")
        if window is None:
            fail(f"{vector.get('name', index)} has no 'window' or 'x' array")
        if len(window) != n:
            fail(f"{vector.get('name', index)}: expected {n} samples, got {len(window)}")
        values = ", ".join(f"{float(x)!r}f" for x in window)
        lines.append(f"  static const float w{index}[WINDOW_SAMPLES] = {{ {values} }};")

    lines.append("  struct Test { const char *name; const float *w; double rms, peak, crest, f; int degenerate; };")
    lines.append("  Test tests[] = {")
    for index, vector in enumerate(vectors["vectors"]):
        e = vector["expected"]
        degenerate = bool(vector.get("degenerate")) or (
            float(e["crest"]) == 0.0 and float(e["f_hz"]) == 0.0
        )
        lines.append(
            f'    {{"{vector.get("name", f"vector{index}")}", w{index}, '
            f'{float(e["rms_g"])!r}, {float(e["peak_g"])!r}, '
            f'{float(e["crest"])!r}, {float(e["f_hz"])!r}, '
            f'{1 if degenerate else 0}}},'
        )
    lines.append("  };")
    lines.append(
        r"""
  const double rel_tol = REL_TOL;
  const double f_tol = F_TOL;
  const double fs_hz = FS_HZ;
  const char *json_path = JSON_PATH;
  const bool json_out = json_path[0] != '\0';
  FILE *json_file = json_out ? std::fopen(json_path, "w") : nullptr;
  if (json_out && json_file == nullptr) {
    std::fprintf(stderr, "cannot open JSON output: %s\n", json_path);
    return 2;
  }
  if (json_file != nullptr) std::fprintf(json_file, "{\n");
  int passed = 0;
  int count = (int)(sizeof(tests) / sizeof(tests[0]));
  for (int i = 0; i < count; ++i) {
    Test &t = tests[i];
    FeatureSet out = computeFeatures(t.w, WINDOW_SAMPLES, fs_hz);
    auto rel = [](double a, double b) {
      return b == 0.0 ? std::fabs(a - b) : std::fabs(a - b) / std::fabs(b);
    };
    double er = rel(out.rms_g, t.rms);
    double ep = rel(out.peak_g, t.peak);
    double ec = rel(out.crest, t.crest);
    double ef = std::fabs(out.f_hz - t.f);
    bool ok;
    if (t.degenerate) {
      // Same rule as Alae's check_vectors.py: degenerate vectors are judged
      // on crest=0, f_hz=0 and rms below the contract floor, not on a relative
      // error against a ~1e-16 expected value.
      ok = out.crest == 0.0 && out.f_hz == 0.0 && out.rms_g < MIN_RMS_G;
      if (ok) ++passed;
      std::printf("%-26s %s  degenerate rms %.9g (< %.1e) crest %.9f f %.9f\n",
                  t.name, ok ? "PASS" : "FAIL", out.rms_g, MIN_RMS_G,
                  out.crest, out.f_hz);
    } else {
      ok = er <= rel_tol && ep <= rel_tol && ec <= rel_tol && ef <= f_tol;
      if (ok) ++passed;
      std::printf("%-26s %s  rms %.9f (rel %.2e)  peak %.9f (rel %.2e)  "
                  "crest %.9f (rel %.2e)  f %.9f (df %.2e)\n",
                  t.name, ok ? "PASS" : "FAIL", out.rms_g, er, out.peak_g, ep,
                  out.crest, ec, out.f_hz, ef);
    }
    if (json_file != nullptr) {
      std::fprintf(json_file,
                   "%s  \"%s\": {\"rms_g\": %.17g, \"peak_g\": %.17g, "
                   "\"crest\": %.17g, \"f_hz\": %.17g}",
                   i == 0 ? "" : ",\n", t.name, out.rms_g, out.peak_g,
                   out.crest, out.f_hz);
    }
  }
  if (json_file != nullptr) {
    std::fprintf(json_file, "\n}\n");
    std::fclose(json_file);
    std::printf("WROTE_JSON: %s\n", json_path);
  }
  std::printf("RESULT: %d/%d vectors within contract tolerance\n", passed, count);
  return passed == count ? 0 : 1;
}"""
    )
    source_code = "\n".join(lines)
    source_code = source_code.replace("REL_TOL", repr(rel_tol))
    source_code = source_code.replace("F_TOL", repr(f_tol))
    source_code = source_code.replace("FS_HZ", repr(fs))

    compiler = shutil.which("g++")
    if compiler is None:
        fail("g++ not found; install it to run the vector check")

    with tempfile.TemporaryDirectory(prefix="infrasense-vectors-") as tmp:
        cpp_path = Path(tmp) / "check_vectors.cpp"
        exe_path = Path(tmp) / "check_vectors"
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
        output_lines = run.stdout.splitlines()
        if args.results:
            for line in output_lines:
                print(line)
        else:
            for line in output_lines:
                if line.startswith("RESULT:") or "FAIL" in line:
                    print(line)
        if run.returncode != 0:
            if run.stderr:
                print(run.stderr, file=sys.stderr)
            fail("vector check failed")


if __name__ == "__main__":
    main()
