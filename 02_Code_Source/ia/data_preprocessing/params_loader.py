"""Single reader of contract/params.json (v2 key names, with accepted aliases).
Fails LOUDLY with the list of keys found if a contract value cannot be located: never a silent default
(except the window length, fixed to 256 by the contract decision 'numpy.hanning(256)').
"""
import json
from pathlib import Path

# 02_Code_Source/ia/data_preprocessing/params_loader.py -> parents[2] = 02_Code_Source
PARAMS_FILE = Path(__file__).resolve().parents[2] / "contract" / "params.json"
FEATURE_ORDER = ["rms_g", "peak_g", "crest", "f_hz"]          # fixed by the project lead: firmware, generator, training


def _find(d, names, label, default=None):
    """Search keys at top level, then one level down (nested sections)."""
    for n in names:
        if n in d: return d[n]
    for v in d.values():
        if isinstance(v, dict):
            for n in names:
                if n in v: return v[n]
    if default is not None:
        print(f"WARNING: '{label}' not found in params.json (looked for {names}); using {default}")
        return default
    raise KeyError(f"params.json: cannot find '{label}'. Looked for {names}. Keys present: {sorted(d)}")


def load(path=PARAMS_FILE):
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    tol = raw.get("tolerance", {})
    if "rms_peak_crest_rel" in tol: rpc = {k: float(tol["rms_peak_crest_rel"]) for k in ("rms", "peak", "crest")}
    else: rpc = {k: float(_find(tol, [k + "_rel", k + "_g_rel"], f"tolerance {k}")) for k in ("rms", "peak", "crest")}
    band = _find(raw, ["fft_band_hz", "band_hz"], "FFT band")
    return {
        "fs": float(_find(raw, ["sampling_rate_hz", "fs_hz"], "sampling rate")),
        "n": int(_find(raw, ["window_samples", "window_size", "window_len", "n_samples"], "window length", default=256)),
        "fmin": float(band[0]), "fmax": float(band[1]),
        "min_rms": float(_find(raw, ["min_rms_g", "rms_floor_g", "flat_rms_g"], "flat-window rms floor")),
        "tol_rel": rpc,
        "tol_f_hz": float(_find(tol, ["f_hz_abs", "f_hz_abs_hz", "freq_abs_hz"], "f_hz tolerance")),
        "raw": raw,
    }