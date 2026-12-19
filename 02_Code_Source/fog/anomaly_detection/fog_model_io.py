"""Model file format of the Fog structural-state model (Jalon 3 D3: format; D8: versioning). Used by
ia/training/retrain.py (writer), the Cloud API GET /api/modele/latest (reads metadata.json) and the Fog (task D4).

Models folder: MODELS_DIR from the environment or 02_Code_Source/.env (relative paths are relative to 02_Code_Source/),
default 02_Code_Source/cloud/models/ (decision 14 Dec 2026). The Cloud API reads the same variable:
    fog_v1.joblib  fog_v1.json      one pair per version, never overwritten
    fog_v2.joblib  fog_v2.json
    metadata.json                   copy of the LATEST fog_vN.json (what the API and the Fog read first)
fog_vN.joblib = joblib dump of one fitted scikit-learn classifier, classes [0, 1, 2], input columns = metadata "features".
fog_vN.json / metadata.json follow contract/schemas/fog_model_metadata.schema.json (format "fog-model-1").
Writes are atomic (temporary file + rename), so a reader never sees half a model; metadata.json is written last.
"""
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE.parents[1]
DEFAULT_MODELS_DIR = SRC / "cloud" / "models"


def _models_dir():
    """MODELS_DIR: environment first, then 02_Code_Source/.env, else the default. Shared with the Cloud API (B4)."""
    v = os.environ.get("MODELS_DIR")
    env = SRC / ".env"
    if v is None and env.exists():
        for line in env.read_text(encoding="utf-8").splitlines():
            if line.strip().startswith("MODELS_DIR="):
                v = line.split("=", 1)[1].strip()
    if not v:
        return DEFAULT_MODELS_DIR
    p = Path(v)
    return p if p.is_absolute() else SRC / p


MODELS_DIR = _models_dir()
FORMAT = "fog-model-1"
CLASSES = {"0": "Normal", "1": "Surveillance", "2": "Danger"}
_NAME = re.compile(r"^fog_v(\d+)\.json$")
sys.path.insert(0, str(SRC / "scripts")); sys.path.insert(0, str(HERE))
import fog_features as ff  # noqa: E402


def check_metadata(meta):
    """Errors of a metadata dict against the contract schema (empty list = valid)."""
    import validate_contract as vc
    return [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in vc.VALIDATORS["fog_model_metadata"].iter_errors(meta)]


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def versions(models_dir=MODELS_DIR):
    d = Path(models_dir)
    return sorted(int(m.group(1)) for p in d.glob("fog_v*.json") if (m := _NAME.match(p.name))) if d.exists() else []


def latest_metadata(models_dir=MODELS_DIR):
    p = Path(models_dir) / "metadata.json"
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def _atomic_write(path, data: bytes):
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def save(estimator, meta, models_dir=MODELS_DIR):
    """Writes fog_v{N+1}.joblib, fog_v{N+1}.json and metadata.json. meta holds every field except the ones computed
    here (format, model_version, version_n, file, sha256, size_bytes, created_utc, task, classes, previous, libs).
    Returns the complete metadata dict."""
    import joblib, numpy, sklearn
    d = Path(models_dir); d.mkdir(parents=True, exist_ok=True)
    assert [int(c) for c in estimator.classes_] == [0, 1, 2], "the classifier must be fitted on the 3 states 0, 1, 2"
    prev = latest_metadata(d)
    n = (versions(d)[-1] if versions(d) else 0) + 1
    model = d / f"fog_v{n}.joblib"
    tmp = model.with_name(model.name + ".tmp")
    joblib.dump(estimator, tmp, compress=3)
    os.replace(tmp, model)
    full = {"schema": 1, "format": FORMAT, "model_version": f"fog-v{n}", "version_n": n, "file": model.name,
            "sha256": sha256(model), "size_bytes": model.stat().st_size,
            "created_utc": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "task": "fog_state",
            "classes": CLASSES, **meta,
            "libs": {"python": sys.version.split()[0], "sklearn": sklearn.__version__, "numpy": numpy.__version__,
                     "joblib": joblib.__version__},
            "previous": prev["model_version"] if prev else None}
    errs = check_metadata(full)
    if errs:
        model.unlink()
        raise ValueError("metadata does not follow fog_model_metadata.schema.json:\n  - " + "\n  - ".join(errs))
    text = (json.dumps(full, indent=2, ensure_ascii=False) + "\n").encode("utf-8")
    _atomic_write(d / f"fog_v{n}.json", text)
    _atomic_write(d / "metadata.json", text)                      # last: the new version becomes visible here
    return full


def load(models_dir=MODELS_DIR, version=None):
    """(estimator, metadata) of the latest model (or of fog_v{version}). Refuses a file whose sha256, format or
    feature-builder version does not match: the Fog must compute exactly the features the model was trained on."""
    import joblib
    d = Path(models_dir)
    meta = latest_metadata(d) if version is None else json.loads((d / f"fog_v{int(version)}.json").read_text(encoding="utf-8"))
    if meta is None:
        raise FileNotFoundError(f"no metadata.json in {d}")
    errs = check_metadata(meta)
    if errs: raise ValueError(f"{d}: invalid metadata: {errs[0]}")
    if meta["feature_builder"]["version"] != ff.FEATURES_VERSION:
        raise ValueError(f"model built with features {meta['feature_builder']['version']}, this Fog computes {ff.FEATURES_VERSION}")
    path = d / meta["file"]
    if sha256(path) != meta["sha256"]:
        raise ValueError(f"{path.name}: sha256 differs from its metadata (corrupt or replaced file)")
    return joblib.load(path), meta


def feature_builder(meta):
    """The HistoryFeatures instance that matches a model (same compensation, K, L)."""
    fb = meta["feature_builder"]
    return ff.HistoryFeatures(meta["compensation"], k=fb["k"], l_slope=fb["l_slope"])


def predict_state(estimator, meta, feats):
    """State 0/1/2 from one feature dict (HistoryFeatures.update output); None before K valid windows."""
    if feats is None or not feats["ready"]:
        return None
    return int(estimator.predict([ff.HistoryFeatures.vector(feats, meta["features"])])[0])
