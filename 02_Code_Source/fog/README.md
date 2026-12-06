# Fog – IA de Maroua (J2) : `compensate()` et `infer()`

Module de la couche Fog d'InfraSense : compensation en température de la fréquence modale, puis
classement de l'état structurel de chaque nœud (0 Normal, 1 Surveillance, 2 Danger).
Version livrée : **fog-0.2.0** (dataset v1, 4 déc. 2026). Python 3.11, dépendance d'exécution : **numpy seul**.

## 1. Interface (contrat avec le service Fog)

```python
from fog.temperature_compensation import compensate          # (t_c, f_hz, bldg) -> (f_exp_hz, resid_hz)
from fog.anomaly_detection import infer                      # message dict -> dict

f_exp, resid = compensate(20.0, 6.80, "building1")

r = infer({"node_id": "esp32-b1", "bldg": "building1", "t_c": 20.0, "f_hz": 6.80, "crack_mm": 0.30,
           "rms_g": 0.004, "peak_g": 0.018, "crest": 4.5, "ts_ms": 1790000000000})
```

Champs du message : obligatoires `bldg`, `t_c`, `f_hz`, `crack_mm` ; optionnels `rms_g`, `peak_g`, `crest`,
`shock`, `fault`, `node_id`, `seq_id`, `ts_ms`. `bldg` accepte `"b1"` ou `"building1"`.

Sortie de `infer()` (les champs ajoutés en J2 sont marqués ★, aucun champ existant n'a été retiré) :

| champ | sens |
|---|---|
| `state`, `state_name` | état retenu (modèle avancé ; dernier état connu si la fenêtre est invalide) |
| `valid`, `invalid_reason` | `None`, `non_finite`, `sensor_fault` ou `shock` |
| `stale` | `True` si l'état n'a pas été recalculé (fenêtre invalide) |
| ★ `stale_count` | nombre de fenêtres invalides consécutives pour ce nœud (alerte « capteur muet » côté service) |
| ★ `warmup` | `True` tant que moins de 12 fenêtres valides ont été vues (historique incomplet, ex. après redémarrage) |
| `baseline_state` | état de la règle à seuils, calculé en parallèle |
| `proba` | probabilités [Normal, Surveillance, Danger] du modèle avancé |
| `ratio`, `ratio_med` | ratio courant f/f_attendue(T) et sa médiane sur 12 fenêtres |
| ★ `t_extrapolated` | température hors de la plage d'entraînement (± 2 °C) : compensation extrapolée |
| `source` | `advanced`, `baseline` (sans modèle), `stale`, ★ `baseline_fusion` (option sécurité) |
| `model_version`, `key`, ★ `bldg`, `ts` | traçabilité |

Exceptions : `KeyError` si un champ obligatoire manque ou si le bâtiment est inconnu (l'état n'est pas
modifié). Une valeur `null`, `NaN` ou du texte dans un champ ne lève **pas** d'exception : la fenêtre est
déclarée `non_finite`.

## 2. Chaîne de traitement

```
message ──► check_validity ──(invalide)──► dernier état, stale=True, stale_count+1
                │ valide
                ▼
     compensate : ratio = f_hz / (a_bldg · T + b_bldg)
                ▼
     historique causal par nœud (24 dernières fenêtres VALIDES)
       ├─ médianes 4 / 12 / 24 + tendance (med4 − med24) ─► régression logistique ─► state, proba
       └─ médiane 12 ─► règle 0,98 / 0,945 ───────────────────────────────────────► baseline_state
```

- **Compensation** : une droite f = a·T + b par bâtiment, ajustée de façon robuste (écrêtage itératif à
  3 dispersions MAD) sur les fenêtres saines et valides du split train. `ratio` = 1 + `resid_hz`/f_attendue.
- **Validité** : panne capteur (crack ≤ 0,05 mm ou ≥ 11,9 mm ; f hors [5 ; 12] Hz), choc (peak ≥ 0,05 g, ou
  crest ≥ 6,5 et rms ≥ 0,008 g). Les drapeaux `shock`/`fault` de l'Edge **s'ajoutent** à ces contrôles,
  ils ne peuvent jamais les désactiver.
- **Historique** : une clé = un nœud (`node_id`, sinon `seq_id`, sinon le bâtiment). Une fenêtre invalide
  n'entre jamais dans l'historique. L'historique est en mémoire : perdu au redémarrage (`warmup` le signale).
- **Option sécurité** : `FogInference(safety_fusion=True)` renvoie `max(modèle, baseline)`. En CV sur train :
  Danger manqué 5,3 % → 3,7 %, fausses alarmes 5,8 % → 6,0 %. Désactivée par défaut (décision d'équipe).

## 3. Modèles et versions

| fichier | version | rôle |
|---|---|---|
| `temperature_compensation/model/compensation_v1.json` | fog-0.2.0-v1 | **défaut** de `compensate()` et `infer()` |
| `anomaly_detection/model/drift_fog-0.2.0.json` | fog-0.2.0 | **défaut** de `infer()` : 4 indicateurs, C=10, `balanced`, argmax |
| `anomaly_detection/thresholds_fog-0.2.0.json` | fog-0.2.0 | **défaut** de la baseline : k=12, 0,98 / 0,945, pas de règle crack |
| `*_fog-0.1.0.json`, `thresholds.json` | v0 | conservés (`V0_*`) : reproduction v0 et export int8 Edge |

Le modèle de dérive enregistre **sa liste d'indicateurs** dans son JSON ; le vecteur d'entrée est construit
par nom. Un modèle v0 (5 indicateurs) reste chargeable : `FogInference` choisit alors le calcul historique.

## 4. Performances mesurées (dataset v1, sha256 09f59c4f86527f4d)

Sélection : validation croisée par séquence (5 plis) sur **train seul** ; évaluation **unique** sur val ;
test jamais lu. Val ne contient que 4 séquences avec dommage : les IC 95 % (bootstrap par séquence) sont larges.

| sur val (1 859 fenêtres valides) | F1 macro [IC 95 %] | fausses alarmes | Danger manqué | Danger → Normal |
|---|---|---|---|---|
| `infer()` avant J2 (modèles v0) | 0,591 [0,45 ; 0,65] | 0,193 | 0,284 | 0,000 |
| baseline avant J2 (k=6 + crack) | 0,672 [0,52 ; 0,75] | 0,295 | 0,147 | 0,000 |
| **`infer()` J2 (fog-0.2.0)** | **0,843 [0,75 ; 0,91]** | **0,061** | **0,118** | **0,000** |
| baseline J2 (k=12, 0,98/0,945) | 0,867 [0,80 ; 0,91] | 0,032 | 0,157 | 0,000 |

Gain apparié de F1 macro vs avant : IC 95 % [+0,21 ; +0,34]. Baisse du Danger manqué : non significative
sur val (IC [−0,43 ; +0,14], trop peu de séquences) ; en CV sur train elle est nette : 11,7 % avec les 5 indicateurs v0 réappris sur v1, 5,3 % en multi-échelle.
Détails : `ia/evaluation/results/j2_selection.json`, `01_Rapport/J2_rapport_maroua.md`.

## 5. Reproduire

```bash
cd 02_Code_Source && source .venv/bin/activate
python ia/training/train_compensation_v1.py        # -> compensation_v1.json
python ia/evaluation/study_j2_selection.py         # sélection + avant/après (≈ 40 s)
python ia/training/train_fog_drift_v1.py           # -> drift_fog-0.2.0.json
python -m pytest tests -q                          # 161 tests
```

## 6. Limites connues

- Pannes du capteur de fissure « drift » et « crack_stuck » et chocs faibles non détectés par les portes ;
  sans effet sur l'état v1 (fréquence seule), mais `crack_mm` transmis au Cloud peut être faux.
- Retard inhérent aux médianes : Danger détecté en médiane 2,5 fenêtres (≈ 25 min) après son début sur val.
- Données synthétiques ; deux bâtiments ; un nouveau bâtiment doit d'abord être appris (`KeyError`).
- L'export int8 Edge (`ia/quantization/fog_drift`) reste basé sur le modèle v0 à 5 indicateurs.
