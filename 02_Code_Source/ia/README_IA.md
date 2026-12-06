# Partie IA (Maroua) : modèles, compensation, TinyML

Tout se lance depuis `02_Code_Source/` avec le venv actif (`source .venv/bin/activate`), Python 3.11.

## Reproduire
```bash
pip install -r requirements.txt
python ia/training/train_compensation.py     # compensation en température -> fog/temperature_compensation/model/
python ia/training/train_edge_shock.py       # arbre de choc -> ia/quantization/edge_shock/model.h
python ia/training/train_fog_drift.py        # dérive Fog (baseline vs régression logistique)
python ia/quantization/run_quantization.py   # int8 + export C -> ia/quantization/fog_drift/model_q8.h (modèle v0)
# --- J2 (dataset v1) : modèles utilisés par infer() depuis le 4 déc. ---
python ia/training/train_compensation_v1.py  # compensation robuste v1 -> compensation_v1.json (défaut)
python ia/evaluation/study_j2_selection.py   # sélection (CV train) + avant/après sur val
python ia/training/train_fog_drift_v1.py     # -> fog/anomaly_detection/model/drift_fog-0.2.0.json (défaut)
python -m pytest tests -q                    # 161 tests
```
Les scripts sans suffixe `_v1` reproduisent les résultats v0 et chargent explicitement les fichiers v0
(`V0_MODEL_PATH`, `V0_THRESHOLDS_PATH`). Documentation du Fog : `fog/README.md` ; rapport J2 :
`01_Rapport/J2_rapport_maroua.md`.

## Interface pour le Fog (Kaouther)
```python
from fog.temperature_compensation import compensate      # (t_c, f_hz, bldg) -> (f_exp_hz, resid_hz)
from fog.anomaly_detection import infer                  # message dict -> dict
r = infer({"node_id": "esp32-b1", "bldg": "building1", "t_c": 20.0, "f_hz": 6.2, "crack_mm": 0.30,
           "rms_g": 0.004, "peak_g": 0.018, "crest": 4.5, "ts_ms": 1790000000000})
# r = {"state": 2, "state_name": "Danger", "valid": True, "stale": False, "stale_count": 0, "warmup": True,
#      "ratio": 0.907, "baseline_state": ..., "proba": [p0, p1, p2], "source": "advanced",
#      "t_extrapolated": False, "model_version": "fog-0.2.0", ...}
```
- Champs obligatoires : `bldg`, `t_c`, `f_hz`, `crack_mm` ; optionnels : `rms_g`, `peak_g`, `crest`, `shock`, `fault`, `node_id`, `ts_ms`.
- Fenêtre en choc ou en panne capteur : `valid=False`, `stale=True`, le dernier état est conservé.
- Champ `null`/NaN/texte : `valid=False`, `invalid_reason="non_finite"` (pas d'exception).
- Les drapeaux `shock`/`fault` de l'Edge s'ajoutent aux contrôles du Fog, ils ne les désactivent jamais.
- Bâtiment inconnu : `KeyError` (à attraper dans le service). Un `node_id` = un historique de 24 fenêtres valides en mémoire ;
  sans `node_id` ni `seq_id`, la clé est le bâtiment.
- Les noms de champs sont ceux des datasets ; `bldg` accepte `b1` ou `building1`.

## Edge (firmware)
- Choc : `ia/quantization/edge_shock/model.h` (`edge_shock_predict`, float32, pas de int8).
- Dérive (scénario S3) : `ia/quantization/fog_drift/model_q8.h` (`edge_drift_predict`, int8). Entrées : les 5 indicateurs historiques (`features.FEATURES`) du modèle **v0** ; à régénérer pour fog-0.2.0 après J2.

## Règles
`f_healthy_hz` jamais en entrée ; split `split` tel quel ; test non lu avant l'évaluation finale ; chaque chiffre vient d'un script ; données v0 synthétiques.
