"""Test de généralisation : le Fog LIVRÉ (fog-0.2.0, appris sur dataset v1) évalué sur dataset v2, SANS réentraînement.

Lancement (depuis 02_Code_Source, venv actif) :
    python ia/evaluation/eval_on_v2.py
v2 (Alae, 3 déc.) ajoute des variantes absentes de v1 (dataset_v2_sequences.csv, évaluation seulement) :
  benign_crack   : séquence saine dont la jauge de fissure s'ouvre (d = 0) -> ne doit PAS alarmer ;
  no_crack_gauge : dommage réel sans ouverture de la jauge              -> doit être détecté.
Seul le split val est lu (test jamais lu). infer() est rejoué message par message, comme en service.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "02_Code_Source"))

from fog.anomaly_detection.inference import FogInference  # noqa: E402
from ia.datasets.loader import load_dataset, sha256_short  # noqa: E402
from ia.evaluation.fog_metrics import evaluate_states  # noqa: E402

DATA = ROOT / "04_Donnees" / "dataset_v2.csv"
SEQS = ROOT / "04_Donnees" / "dataset_v2_sequences.csv"
OUT = ROOT / "02_Code_Source" / "ia" / "evaluation" / "results" / "v2_generalization.json"


def replay(d: pd.DataFrame, eng: FogInference):
    st, bs, ok = np.zeros(len(d), int), np.zeros(len(d), int), np.zeros(len(d), bool)
    for _, g in d.groupby("seq_id", sort=False):
        for r in g.sort_values("ts_ms").itertuples():
            o = eng.infer(int(r.seq_id), r.bldg, r.t_c, r.f_hz, r.crack_mm, rms_g=r.rms_g, peak_g=r.peak_g, crest=r.crest)
            st[r.Index], bs[r.Index], ok[r.Index] = o["state"], o["baseline_state"], o["valid"]
    return st, bs, ok


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DATA)
    ap.add_argument("--seqs", type=Path, default=SEQS)
    a = ap.parse_args()
    df = load_dataset(a.data)
    d = df[df["split"] == "val"].reset_index(drop=True)                    # test jamais lu
    variant = d["seq_id"].map(pd.read_csv(a.seqs).set_index("seq_id")["variant"]).to_numpy()
    y = d["state_label"].to_numpy()
    eng = FogInference()
    st, bs, ok = replay(d, eng)
    res = {"modele": eng.model_version, "data": f"{a.data.name} sha256:{sha256_short(a.data)} (val)",
           "n_val_sequences": int(d["seq_id"].nunique()),
           "n_val_damage_sequences": int(d.groupby("seq_id")["state_label"].max().gt(0).sum()),
           "advanced": evaluate_states(y[ok], st[ok]), "baseline": evaluate_states(y[ok], bs[ok]), "par_variante": {}}
    for v in ("none", "benign_crack", "no_crack_gauge"):
        m = ok & (variant == v)
        n0, n2 = m & (y == 0), m & (y == 2)
        res["par_variante"][v] = {"fenetres": int(m.sum()),
                                  "fausses_alarmes": round(float(np.mean(st[n0] >= 1)), 4) if n0.any() else None,
                                  "danger_manque": round(float(np.mean(st[n2] < 2)), 4) if n2.any() else None}
    print(f"{res['data']} | modèle {res['modele']} appris sur v1, SANS réentraînement | "
          f"{res['n_val_sequences']} séquences dont {res['n_val_damage_sequences']} avec dommage")
    for k in ("advanced", "baseline"):
        r = res[k]
        print(f"  {k:<9} F1 macro={r['f1_macro']:.3f}  fausses alarmes={r['false_alarm_rate']:.3f}  "
              f"Danger manqué={r['danger_missed_rate']:.3f}  Danger->Normal={r['danger_as_normal_rate']:.3f}")
    print("  par variante (modèle avancé) :")
    for v, r in res["par_variante"].items():
        print(f"    {v:<15} fenêtres={r['fenetres']:>5}  fausses alarmes={r['fausses_alarmes']}  Danger manqué={r['danger_manque']}")
    OUT.write_text(json.dumps(res, indent=2, ensure_ascii=False), encoding="utf-8")
    print("Écrit :", OUT)


if __name__ == "__main__":
    main()
