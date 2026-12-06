"""MAR-4/5 : quantification int8 RÉELLE de la régression logistique de dérive + export C.

Pourquoi ce modèle ? Dans le scénario S3 (inférence sur l'Edge), c'est lui qui estime l'état
structurel sur l'ESP32 à partir des 5 indicateurs de FEATURES. Les poids (3 x 5) sont quantifiés
en int8 SYMÉTRIQUE avec une échelle par classe ; les entrées (standardisées) sont quantifiées en
int8 avec une échelle unique calibrée sur le train ; le produit scalaire se fait en entiers
(accumulateur int32), puis on remet à l'échelle en float32.

    z      = (x - mean) / scale                     (float32)
    zq     = clip(rint(z / x_scale), -127, 127)     (int8)
    acc_c  = somme_i zq_i * Wq[c][i]                (int32)
    logit_c = acc_c * (x_scale * w_scale_c) + b_c   (float32)
    état   = argmax_c logit_c

`Int8DriftModel.logits()` (numpy) et le code C généré par `to_c()` font EXACTEMENT ces opérations.
Aucune API payante, aucune dépendance autre que numpy. f_healthy_hz n'est jamais utilisée.

Honnêteté : le modèle ne fait que 28 paramètres ; le gain de taille est réel mais minuscule
(quelques centaines d'octets). Ce qui compte ici est la MÉTHODE et la perte de précision MESURÉE.
"""
from __future__ import annotations

import numpy as np

from fog.anomaly_detection.advanced import DriftModel
from fog.anomaly_detection.features import FEATURES

N_FEAT = len(FEATURES)
N_CLS = 3
QMAX = 127


def _check_x(X) -> np.ndarray:
    X = np.asarray(X, dtype=np.float32)
    if X.ndim == 1:
        X = X[None, :]
    if X.ndim != 2 or X.shape[1] != N_FEAT:
        raise ValueError(f"{N_FEAT} indicateurs attendus ({FEATURES}), reçu forme {X.shape}.")
    if not np.isfinite(X).all():
        raise ValueError("Les indicateurs contiennent des NaN ou des infinis.")
    return X


class Int8DriftModel:
    """Modèle quantifié (poids int8 par classe, entrées int8, accumulateur int32)."""

    def __init__(self, mean, scale, w_q, w_scale, bias, x_scale):
        self.mean = np.asarray(mean, dtype=np.float32)
        self.scale = np.asarray(scale, dtype=np.float32)
        self.w_q = np.asarray(w_q, dtype=np.int8)
        self.w_scale = np.asarray(w_scale, dtype=np.float32)
        self.bias = np.asarray(bias, dtype=np.float32)
        self.x_scale = np.float32(x_scale)
        if self.mean.shape != (N_FEAT,) or self.scale.shape != (N_FEAT,):
            raise ValueError("mean/scale : dimension incorrecte.")
        if self.w_q.shape != (N_CLS, N_FEAT) or self.w_scale.shape != (N_CLS,) or self.bias.shape != (N_CLS,):
            raise ValueError("w_q / w_scale / bias : dimension incorrecte.")
        if not ((self.scale > 0).all() and (self.w_scale > 0).all() and self.x_scale > 0):
            raise ValueError("Les échelles doivent être strictement positives.")
        if int(np.abs(self.w_q.astype(np.int32)).max()) > QMAX:
            raise ValueError("Poids int8 hors de [-127, 127].")
        # produit précalculé (identique dans le code C)
        self.comb = (self.x_scale * self.w_scale).astype(np.float32)

    # ------------------------------------------------------------------ construction
    @classmethod
    def from_float(cls, model: DriftModel, X_calib) -> "Int8DriftModel":
        """Quantifie `model`. X_calib = indicateurs des fenêtres VALIDES du TRAIN uniquement."""
        Xc = _check_x(X_calib)
        z = (Xc - model.mean.astype(np.float32)) / model.scale.astype(np.float32)
        zmax = float(np.abs(z).max())
        if zmax <= 0.0:
            raise ValueError("Données de calibration dégénérées (toutes égales à la moyenne).")
        w = model.coef.astype(np.float64)
        wmax = np.abs(w).max(axis=1)
        w_scale = np.where(wmax > 0, wmax / QMAX, 1.0).astype(np.float32)
        w_q = np.clip(np.rint(w / w_scale.astype(np.float64)[:, None]), -QMAX, QMAX).astype(np.int8)
        return cls(model.mean, model.scale, w_q, w_scale, model.intercept, np.float32(zmax / QMAX))

    # ------------------------------------------------------------------ inférence
    def quantize_inputs(self, X) -> np.ndarray:
        X = _check_x(X)
        z = (X - self.mean) / self.scale
        return np.clip(np.rint(z / self.x_scale), -QMAX, QMAX).astype(np.int32)

    def n_clipped(self, X) -> int:
        """Nombre de valeurs d'entrée écrasées à ±127 (saturation de la calibration)."""
        X = _check_x(X)
        z = (X - self.mean) / self.scale
        return int((np.abs(np.rint(z / self.x_scale)) > QMAX).sum())

    def logits(self, X) -> np.ndarray:
        zq = self.quantize_inputs(X)
        acc = zq @ self.w_q.astype(np.int32).T                      # int32
        return acc.astype(np.float32) * self.comb + self.bias        # float32

    def predict(self, X) -> np.ndarray:
        return np.argmax(self.logits(X), axis=1)

    def predict_proba(self, X) -> np.ndarray:
        z = self.logits(X).astype(np.float64)
        z -= z.max(axis=1, keepdims=True)
        e = np.exp(z)
        return e / e.sum(axis=1, keepdims=True)

    # ------------------------------------------------------------------ taille
    def param_bytes(self) -> int:
        """Octets de paramètres tels qu'ils seront stockés (Flash) : poids int8 + échelles/biais float32."""
        return int(self.w_q.nbytes + self.w_scale.nbytes + self.bias.nbytes + self.mean.nbytes
                   + self.scale.nbytes + self.x_scale.nbytes)

    # ------------------------------------------------------------------ export C
    def to_c(self, prefix: str = "edge_drift", header_comment: str = "") -> str:
        P, G = prefix.upper(), f"{prefix.upper()}_Q8_MODEL_H"

        def f(v) -> str:
            return f"{float(np.float32(v)):.9g}f"

        def arr(a) -> str:
            return ", ".join(f(v) for v in a)

        w_rows = ",\n    ".join("{" + ", ".join(str(int(v)) for v in row) + "}" for row in self.w_q)
        order = "\n".join(f" *   x[{i}] = {n}" for i, n in enumerate(FEATURES))
        return (
            f"/* FICHIER GÉNÉRÉ AUTOMATIQUEMENT : ne pas modifier à la main.\n"
            f" * {header_comment}\n"
            f" * Régression logistique quantifiée int8 (poids et entrées int8, accumulateur int32).\n"
            f" * Entrées x[] : indicateurs bruts (float), dans cet ordre :\n{order}\n"
            f" * Les entrées doivent être FINIES (fenêtre valide) ; états : 0 Normal, 1 Surveillance, 2 Danger.\n"
            f" * Compiler avec -lm si lrintf n'est pas intégrée (PC) ; sur ESP32 (newlib) : rien à faire.\n"
            f" */\n"
            f"#ifndef {G}\n#define {G}\n\n#include <stdint.h>\n#include <math.h>\n\n"
            f"#define {P}_N_FEATURES {N_FEAT}\n#define {P}_N_CLASSES {N_CLS}\n\n"
            f"static const float {P}_MEAN[{N_FEAT}] = {{{arr(self.mean)}}};\n"
            f"static const float {P}_SCALE[{N_FEAT}] = {{{arr(self.scale)}}};\n"
            f"static const int8_t {P}_W[{N_CLS}][{N_FEAT}] = {{\n    {w_rows}\n}};\n"
            f"static const float {P}_COMB[{N_CLS}] = {{{arr(self.comb)}}};  /* x_scale * w_scale[c] */\n"
            f"static const float {P}_B[{N_CLS}] = {{{arr(self.bias)}}};\n"
            f"static const float {P}_XS = {f(self.x_scale)};\n\n"
            f"/* Retourne l'état (0..2). `logits` (peut être NULL) reçoit les 3 logits. */\n"
            f"static inline int {prefix}_predict(const float *x, float *logits) {{\n"
            f"    int32_t q[{N_FEAT}];\n"
            f"    for (int i = 0; i < {N_FEAT}; i++) {{\n"
            f"        float z = (x[i] - {P}_MEAN[i]) / {P}_SCALE[i];\n"
            f"        long r = lrintf(z / {P}_XS);\n"
            f"        if (r > {QMAX}) r = {QMAX};\n"
            f"        if (r < -{QMAX}) r = -{QMAX};\n"
            f"        q[i] = (int32_t)r;\n"
            f"    }}\n"
            f"    int best = 0;\n"
            f"    float best_v = 0.0f;\n"
            f"    for (int c = 0; c < {N_CLS}; c++) {{\n"
            f"        int32_t acc = 0;\n"
            f"        for (int i = 0; i < {N_FEAT}; i++) acc += q[i] * (int32_t){P}_W[c][i];\n"
            f"        float l = (float)acc * {P}_COMB[c] + {P}_B[c];\n"
            f"        if (logits) logits[c] = l;\n"
            f"        if (c == 0 || l > best_v) {{ best_v = l; best = c; }}\n"
            f"    }}\n"
            f"    return best;\n"
            f"}}\n\n#endif /* {G} */\n"
        )


# ---------------------------------------------------------------------- variantes de comparaison
def predict_float32(model: DriftModel, X) -> np.ndarray:
    """Même modèle en float32 (compression x2 sans changer l'arithmétique)."""
    X = _check_x(X)
    z = (X - model.mean.astype(np.float32)) / model.scale.astype(np.float32)
    return np.argmax(z @ model.coef.astype(np.float32).T + model.intercept.astype(np.float32), axis=1)


def predict_w8_float_activations(q: Int8DriftModel, X) -> np.ndarray:
    """Poids int8 déquantifiés, entrées en float (variante intermédiaire « W8 »)."""
    X = _check_x(X)
    z = (X - q.mean) / q.scale
    w = q.w_q.astype(np.float32) * q.w_scale[:, None]
    return np.argmax(z @ w.T + q.bias, axis=1)


def float32_bytes(model: DriftModel) -> int:
    return int(sum(np.asarray(a, dtype=np.float32).nbytes
                   for a in (model.mean, model.scale, model.coef, model.intercept)))


def float64_bytes(model: DriftModel) -> int:
    return int(sum(np.asarray(a, dtype=np.float64).nbytes
                   for a in (model.mean, model.scale, model.coef, model.intercept)))
