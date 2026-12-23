"""IT-1 contract validator: JSON schemas + semantic rules for every MQTT message of InfraSense (Team 21).

Usage (from the repo root):
  python 02_Code_Source/scripts/validate_contract.py                 # self-test: examples must pass, mutants must fail
  python 02_Code_Source/scripts/validate_contract.py --log FILE      # check a `mosquitto_sub -v` log ("<topic> <payload>" per line)
  python 02_Code_Source/scripts/validate_contract.py --log FILE --strict   # exit 1 on ANY rejected line (default: ignore
                                                                     #   rejected cmd/model lines, a stranger may publish on a public broker)
Exit code 0 = OK. Importable: validate(kind, msg) -> list of errors (used by the Fog service).
"""
import argparse
import copy
import json
import re
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

CONTRACT = Path(__file__).resolve().parents[1] / "contract"
SCHEMAS = CONTRACT / "schemas"
EXAMPLES = CONTRACT / "examples"
PREFIX = "m2i2a/equipe21/"
KINDS = {"telemetry": "telemetry", "alert": "alert", "status": "status", "cmd/model": "cmd_model", "fog/state": "fog_state"}
TOPIC_RE = re.compile(r"^m2i2a/equipe21/(building[12])/(telemetry|alert|status|cmd/model|fog/state)$")

_params = json.loads((CONTRACT / "params.json").read_text(encoding="utf-8"))
MIN_RMS = _params["min_rms_g"]
TOL_REL = _params["tolerance"]["rms_peak_crest_rel"]
BAND = _params["fft_band_hz"]
BAND_SLACK_HZ = 0.2           # P5: unclamped log-parabola can exceed the band edge (max seen 20.67 Hz on a fault)


def _load_validators():
    reg = Registry()
    docs = {}
    for p in SCHEMAS.glob("*.schema.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        Draft202012Validator.check_schema(d)
        res = Resource.from_contents(d)
        reg = reg.with_resource(d["$id"], res).with_resource(p.name, res)
        docs[p.name.replace(".schema.json", "")] = d
    return {k: Draft202012Validator(d, registry=reg) for k, d in docs.items() if k != "common"}


VALIDATORS = _load_validators()


def kind_from_topic(topic):
    m = TOPIC_RE.match(topic)
    return (KINDS[m.group(2)], m.group(1)) if m else (None, None)


def semantic(kind, msg, bldg=None):
    """Rules a JSON schema cannot express. Returns a list of errors."""
    err = []
    if bldg and "bldg" in msg and msg["bldg"] != bldg:
        err.append(f"bldg {msg['bldg']} != topic {bldg}")
    if kind == "telemetry":
        rms, peak, crest, f = msg["rms_g"], msg["peak_g"], msg["crest"], msg["f_hz"]
        fl = msg["flags"]
        if rms < MIN_RMS:
            if crest != 0 or f != 0:
                err.append("degenerate window must have crest = 0 and f_hz = 0")
        else:
            if peak + 1e-12 < rms:
                err.append("peak_g < rms_g")
            if abs(crest - peak / rms) > max(TOL_REL * crest, 2e-6):   # 6-decimal rounding on the wire
                err.append(f"crest {crest} != peak/rms {peak / rms:.6f}")
            if f == 0.0:
                if not fl & 128:                                         # P6/B3 flag bit7: peak outside [1,20] Hz
                    err.append("f_hz 0 requires flag bit 7 (frequency peak outside band)")
            elif not (BAND[0] - BAND_SLACK_HZ <= f <= BAND[1] + BAND_SLACK_HZ):
                err.append(f"f_hz {f} outside band {BAND} (+-{BAND_SLACK_HZ})")
            # bit7 is ORed over the windows (contract v3), so it may be set while the averaged f_hz is valid.
        if ("sim" in msg) != bool(fl & 32):
            err.append("sim block present iff flag bit 5 (synthetic) is set")
        if (msg["t_c"] is None) != bool(fl & 2) or (msg["rh"] is None) != bool(fl & 2):
            err.append("t_c/rh null iff flag bit 1 (DHT22 error)")
        if msg["crack_mm"] is None and not fl & 4:
            err.append("crack_mm null requires flag bit 2")
    if kind == "alert":
        trig = msg.get("trigger")
        if trig is not None and msg["type"] != "shock":
            err.append("trigger is only allowed on a shock alert")
        # Option B: a model-only shock may be below the rule threshold; the rule (absent trigger = older firmware,
        # where only the rule existed) must not fire below it.
        if msg["type"] == "shock" and trig in (None, "rule", "both") and msg["value"] < msg["threshold"]:
            err.append("shock alert below its threshold although the rule fired")
    return err


def validate(kind, msg, bldg=None):
    if kind not in VALIDATORS:
        return [f"unknown message kind {kind}"]
    if not isinstance(msg, dict):
        return ["payload is not a JSON object"]
    errs = [f"{'/'.join(map(str, e.path)) or '<root>'}: {e.message}" for e in VALIDATORS[kind].iter_errors(msg)]
    return errs or semantic(kind, msg, bldg)


# ---------------------------------------------------------------- self-test
def _mutants():
    """(name, kind, mutate(msg)) - each must be REJECTED."""
    return [
        ("telemetry missing f_hz", "telemetry", lambda d: d.pop("f_hz")),
        ("telemetry extra field", "telemetry", lambda d: d.__setitem__("pwd", "x")),
        ("telemetry wrong schema", "telemetry", lambda d: d.__setitem__("schema", 2)),
        ("telemetry bad bldg", "telemetry", lambda d: d.__setitem__("bldg", "b1")),
        ("telemetry negative rms", "telemetry", lambda d: d.__setitem__("rms_g", -0.1)),
        ("telemetry crest inconsistent", "telemetry", lambda d: d.__setitem__("crest", 3.0)),
        ("telemetry f_hz out of band", "telemetry", lambda d: d.__setitem__("f_hz", 30.0)),
        ("telemetry f_hz 0 without bit 7", "telemetry", lambda d: d.__setitem__("f_hz", 0.0)),
        ("telemetry degenerate with f_hz", "telemetry", lambda d: d.update(rms_g=0.0, peak_g=0.0, crest=0.0)),
        ("telemetry sim without bit 5", "telemetry", lambda d: d.__setitem__("flags", 0)),
        ("telemetry null t_c without bit 1", "telemetry", lambda d: d.__setitem__("t_c", None)),
        ("telemetry flags > 255", "telemetry", lambda d: d.__setitem__("flags", 256)),
        ("telemetry seq string", "telemetry", lambda d: d.__setitem__("seq", "42")),
        ("alert bad type", "alert", lambda d: d.__setitem__("type", "fire")),
        ("alert shock below threshold", "alert", lambda d: d.__setitem__("value", 0.01)),
        ("alert rule trigger below threshold", "alert", lambda d: d.update(value=0.01, trigger="rule")),
        ("alert bad trigger", "alert", lambda d: d.__setitem__("trigger", "fog")),
        ("alert trigger on a test alert", "alert", lambda d: d.update(type="test", value=0, threshold=0)),
        ("alert missing seq", "alert", lambda d: d.pop("seq")),
        ("status bad state", "status", lambda d: d.__setitem__("state", "sleeping")),
        ("cmd_model bad version", "cmd_model", lambda d: d.__setitem__("version", "1.0")),
        ("cmd_model unknown param", "cmd_model", lambda d: d["params"].__setitem__("wifi_pass", "x")),
        ("cmd_model shock_g too low", "cmd_model", lambda d: d["params"].__setitem__("shock_g", 0.0)),
        ("fog_state bad state", "fog_state", lambda d: d.__setitem__("state", 3)),
    ]


def self_test():
    ok = True
    n = 0
    examples = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in sorted(EXAMPLES.glob("*.json"))}
    for name, msg in examples.items():
        kind = "status" if name.startswith("status") else "alert" if name.startswith("alert") else name
        e = validate(kind, msg)
        n += 1
        print(f"{'PASS' if not e else 'FAIL'} example {name} accepted" + (f": {e}" if e else ""))
        ok &= not e
    # degenerate window is valid
    d = copy.deepcopy(examples["telemetry"]); d.update(rms_g=0.0, peak_g=0.0, crest=0.0, f_hz=0.0)
    e = validate("telemetry", d); n += 1
    print(f"{'PASS' if not e else 'FAIL'} degenerate telemetry accepted" + (f": {e}" if e else "")); ok &= not e
    # P6/B3: f_hz = 0 with flag bit7 (peak outside 1-20 Hz) is valid
    d = copy.deepcopy(examples["telemetry"]); d.update(f_hz=0.0, flags=d["flags"] | 128)
    e = validate("telemetry", d); n += 1
    print(f"{'PASS' if not e else 'FAIL'} out-of-band telemetry (f_hz 0, bit7) accepted" + (f": {e}" if e else "")); ok &= not e
    # option B: an alert without "trigger" (firmware before Jalon 3 option B, saved evidence logs) stays valid
    d = copy.deepcopy(examples["alert"]); d.pop("trigger")
    e = validate("alert", d); n += 1
    print(f"{'PASS' if not e else 'FAIL'} shock alert without trigger (older firmware) accepted" + (f": {e}" if e else "")); ok &= not e
    for name, kind, mut in _mutants():
        base = "status_online" if kind == "status" else kind
        d = copy.deepcopy(examples[base]); mut(d)
        e = validate(kind, d); n += 1
        print(f"{'PASS' if e else 'FAIL'} mutant '{name}' rejected" + (f" ({e[0][:70]})" if e else " -> was ACCEPTED"))
        ok &= bool(e)
    # topic parsing
    t_ok = kind_from_topic("m2i2a/equipe21/building1/cmd/model") == ("cmd_model", "building1") and \
        kind_from_topic("m2i2a/equipe99/building1/alert") == (None, None)
    n += 1
    print(f"{'PASS' if t_ok else 'FAIL'} topic parsing"); ok &= t_ok
    print(f"\nSELF-TEST: {n} checks, {'all PASS' if ok else 'FAILURES'}")
    return 0 if ok else 1


# ---------------------------------------------------------------- log check
def check_log(path, strict=False):
    acc, rej, rej_cmd = 0, 0, 0
    last_seq = {}
    for i, line in enumerate(Path(path).read_text(encoding="utf-8", errors="replace").splitlines(), 1):
        line = line.strip()
        if not line or not line.startswith(PREFIX):
            continue
        topic, _, payload = line.partition(" ")
        kind, bldg = kind_from_topic(topic)
        if kind is None:
            print(f"REJECT line {i}: unknown topic {topic}"); rej += 1; continue
        if payload == "":
            acc += 1; continue        # empty retained payload = clearing a retained message
        try:
            msg = json.loads(payload)
        except json.JSONDecodeError as ex:
            errs = [f"not JSON: {ex}"]
        else:
            errs = validate(kind, msg, bldg)
            if not errs and kind in ("telemetry", "alert"):
                key = (topic, msg["node"])
                if key in last_seq and msg["seq"] <= last_seq[key] and msg["seq"] != 0:
                    print(f"WARN  line {i}: {topic} seq {msg['seq']} after {last_seq[key]} (duplicate/reorder)")
                last_seq[key] = msg["seq"]
        if errs:
            rej += 1
            rej_cmd += kind == "cmd_model"
            print(f"REJECT line {i} [{kind}]: {errs[0]}")
        else:
            acc += 1
    print(f"\nLOG {path}: {acc} accepted, {rej} rejected ({rej_cmd} on cmd/model)")
    bad = rej if strict else rej - rej_cmd
    return 1 if bad else 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--log")
    ap.add_argument("--strict", action="store_true")
    a = ap.parse_args()
    sys.exit(check_log(a.log, a.strict) if a.log else self_test())
