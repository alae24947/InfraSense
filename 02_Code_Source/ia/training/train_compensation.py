"""MAR-2 : entraîne la compensation en température et l'évalue sur la validation.

Lancement (depuis 02_Code_Source, venv actif) :
    python ia/training/train_compensation.py
Le split test n'est PAS lu pour des décisions (il est réservé à l'évaluation finale).
"""
from __future__ import annotations

import argparse
import hashlib
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))  # pour importer le package fog

from fog.temperature_compensation.compensation import (  # noqa: E402
    V0_MODEL_PATH, TemperatureCompensator, make_card)

DEFAULT_DATA = ROOT / "04_Donnees" / "dataset_v0.csv"

def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()[:16]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA)
    ap.add_argument("--out", type=Path, default=V0_MODEL_PATH)   # modèle v0 (le défaut v1 vient de train_compensation_v1.py)
    a = ap.parse_args()

    df = pd.read_csv(a.data)
    train = df[(df["split"] == "train") & (df["regime"] == "healthy")]
    val = df[(df["split"] == "val") & (df["regime"] == "healthy")]

    model = TemperatureCompensator.fit(train["t_c"], train["f_hz"], train["bldg"])
    scored = model.compensate_frame(val)

    # Référence sans compensation : fréquence moyenne (train) de chaque bâtiment.
    mean_train = train.groupby("bldg")["f_hz"].mean()
    flat_resid = val["f_hz"].to_numpy() - val["bldg"].map(mean_train).to_numpy()

    # Vérité cachée : utilisée ICI uniquement pour mesurer l'erreur (évaluation).
    err = (scored["f_exp_hz"] - df.loc[val.index, "f_healthy_hz"]).abs()

    metrics = {
        "label": "[M] mesuré, données synthétiques v0, split val, régime healthy",
        "n_train": int(len(train)), "n_val": int(len(val)),
        "ratio_val_mean": round(float(scored["ratio"].mean()), 5),
        "ratio_val_std": round(float(scored["ratio"].std()), 5),
        "ratio_val_min": round(float(scored["ratio"].min()), 5),
        "resid_std_hz_compensated": round(float(scored["resid_hz"].std()), 5),
        "resid_std_hz_no_compensation": round(float(np.std(flat_resid, ddof=1)), 5),
        "mae_hz_vs_true_healthy": round(float(err.mean()), 5),
    }
    card = make_card(f"{a.data.name} sha256:{sha256(a.data)} (train, healthy)", metrics)
    card["version"] = "fog-0.1.0"                                   # modèle v0 (MODEL_VERSION désigne maintenant v1)
    model.card = card
    path = model.save(a.out)

    print("Coefficients :")
    for b, c in model.coefs.items():
        print(f"  {b}: f = {c.slope_hz_per_c:.5f}*T + {c.intercept_hz:.4f}  "
              f"(n={c.n_train}, R2={c.r2_train:.3f}, T=[{c.t_min_c:.1f};{c.t_max_c:.1f}])")
    print("Métriques val :")
    for k, v in metrics.items():
        print(f"  {k}: {v}")
    print("Modèle écrit :", path)


if __name__ == "__main__":
    main()