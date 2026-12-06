"""Contrôle qualité du dataset (v1) : reproduit les vérifications faites à la main.

Lancement (depuis 02_Code_Source, venv actif) :
    python ia/notebooks/03_explore_v1.py                       # lit 04_Donnees/dataset_v1.csv
    python ia/notebooks/03_explore_v1.py --data autre.csv
Aucune modélisation : on vérifie seulement les données. Les lignes PASS / WARN résument le verdict.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from ia.datasets.loader import load_dataset  # noqa: E402

D_SURV, D_DANGER = 0.02, 0.06
results: list[str] = []


def verdict(ok: bool, msg: str) -> None:
    line = f"{'PASS' if ok else 'WARN'} : {msg}"
    results.append(line)
    print(line)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=ROOT / "04_Donnees" / "dataset_v1.csv")
    df = load_dataset(ap.parse_args().data)
    pd.set_option("display.width", 200)
    print(f"Fichier {df.attrs['source']} sha256:{df.attrs['sha256']}  forme={df.shape}")
    print("Colonnes canoniques :", list(df.columns))

    print("\n1. VOLUME ET DÉCOUPAGE")
    print(df["split"].value_counts().to_string())
    seq = df.groupby("seq_id").agg(split=("split", "first"), bldg=("bldg", "first"),
                                   n=("ts_ms", "size"), smax=("state_label", "max"),
                                   crack=("crack_mm", "max"))
    print(pd.crosstab(seq["split"], seq["bldg"]).to_string())
    verdict(len(df) >= 1000, f"{len(df)} lignes (>= 1000 exigé par le cahier des charges)")
    rng = df.groupby("split")["ts_ms"].agg(["min", "max"])
    chrono = rng.loc["train", "max"] < rng.loc["val", "min"] and rng.loc["val", "max"] < rng.loc["test", "min"]
    verdict(chrono, "découpage chronologique train < val < test")
    for sp in ("val", "test"):
        b = df[df["split"] == sp]["bldg"].unique()
        verdict(set(b) <= set(df[df["split"] == "train"]["bldg"]), f"bâtiments de {sp} présents dans train")

    print("\n2. ÉTATS ET CHOCS")
    print(pd.crosstab(df["split"], df["state_label"]).to_string())
    dmg = seq[seq["smax"] > 0]
    for sp in ("val", "test"):
        s = dmg[dmg["split"] == sp]
        verdict(len(s) >= 4 and s.groupby("bldg").size().min() >= 2 and (s["smax"] == 2).all(),
                f"{sp} : {len(s)} séquences avec dommage, toutes jusqu'au Danger, >= 2 par bâtiment")
    shocks = df[df["shock_label"] == 1].groupby("split").size()
    verdict(shocks.get("val", 0) >= 40 and shocks.get("test", 0) >= 60,
            f"chocs val={shocks.get('val', 0)} (>= 40), test={shocks.get('test', 0)} (>= 60)")

    print("\n3. PANNES")
    print(pd.crosstab(df["fault_type"], df["split"]).to_string())
    for sp in ("val", "test"):
        c = df[(df["split"] == sp) & df["has_fault"]].groupby("fault_type").size()
        types = sorted(set(df.loc[df["has_fault"], "fault_type"]))
        low = {t: int(c.get(t, 0)) for t in types if c.get(t, 0) < 20}
        verdict(not low, f"{sp} : au moins 20 lignes par type de panne" + (f" (insuffisant : {low})" if low else ""))
    inside = df[df["has_fault"] & (df["state_label"] > 0)]
    verdict(len(inside) > 0, f"{len(inside)} fenêtres de panne pendant un dommage (sinon impossible de mesurer un Danger masqué)")

    print("\n4. RÈGLE DES ÉTATS (d = 1 - f_hz / f_saine)")
    ok = df[~df["oracle_flag"]]
    if "d_true" in df.columns:
        rule = np.where(df["d_true"] >= D_DANGER, 2, np.where(df["d_true"] >= D_SURV, 1, 0))
        mism = float((rule != df["state_label"]).mean())
        verdict(mism == 0.0, f"state_label == règle(d_true) : {100 * mism:.3f} % de désaccords")
    if "f_healthy_hz" in df.columns:
        d_obs = 1.0 - ok["f_hz"] / ok["f_healthy_hz"]
        print("d observé (f_hz bruité), lignes non signalées, par état :")
        print(d_obs.groupby(ok["state_label"]).describe()[["count", "25%", "50%", "75%"]].round(4).to_string())
        med = d_obs.groupby(ok["state_label"]).median()
        verdict(med.get(0, 0) < D_SURV <= med.get(1, 1) < D_DANGER <= med.get(2, 1),
                f"médianes de d cohérentes avec 2 % / 6 % : {med.round(4).to_dict()}")
        base = df[(df["state_label"] == 0) & ~df["oracle_flag"]]
        dn = 1.0 - base["f_hz"] / base["f_healthy_hz"]
        print(f"valeurs aberrantes : |d| > 10 % dans {100 * (dn.abs() > 0.10).mean():.2f} % des fenêtres saines non signalées")

    print("\n5. TEMPÉRATURE")
    print(df.groupby("split")["t_c"].agg(["min", "mean", "max"]).round(2).to_string())
    tr = df[df["split"] == "train"]["t_c"]
    out = df[(df["split"] != "train") & ((df["t_c"] < tr.min()) | (df["t_c"] > tr.max()))]
    verdict(out.empty, f"{len(out)} lignes val/test hors de la plage de température du train")

    print("\nRÉSUMÉ :", sum(r.startswith("PASS") for r in results), "PASS /",
          sum(r.startswith("WARN") for r in results), "WARN")


if __name__ == "__main__":
    main()