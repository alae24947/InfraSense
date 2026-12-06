/* FICHIER GÉNÉRÉ AUTOMATIQUEMENT : ne pas modifier à la main.
 * drift-q8-0.1.0 | features=['ratio_med', 'ratio_cur', 'crack_mm', 'crack_med', 'crack_rise'] | source=drift_fog-0.1.0.json | calibration=train valide | 83 octets de paramètres
 * Régression logistique quantifiée int8 (poids et entrées int8, accumulateur int32).
 * Entrées x[] : indicateurs bruts (float), dans cet ordre :
 *   x[0] = ratio_med
 *   x[1] = ratio_cur
 *   x[2] = crack_mm
 *   x[3] = crack_med
 *   x[4] = crack_rise
 * Les entrées doivent être FINIES (fenêtre valide) ; états : 0 Normal, 1 Surveillance, 2 Danger.
 * Compiler avec -lm si lrintf n'est pas intégrée (PC) ; sur ESP32 (newlib) : rien à faire.
 */
#ifndef EDGE_DRIFT_Q8_MODEL_H
#define EDGE_DRIFT_Q8_MODEL_H

#include <stdint.h>
#include <math.h>

#define EDGE_DRIFT_N_FEATURES 5
#define EDGE_DRIFT_N_CLASSES 3

static const float EDGE_DRIFT_MEAN[5] = {0.987439692f, 0.985743105f, 0.371274829f, 0.362897158f, 0.0168546103f};
static const float EDGE_DRIFT_SCALE[5] = {0.0251889192f, 0.0277958959f, 0.138588011f, 0.125253409f, 0.0395258255f};
static const int8_t EDGE_DRIFT_W[3][5] = {
    {84, 127, -44, -4, -5},
    {19, 27, 122, 127, -2},
    {-84, -127, 13, -26, 5}
};
static const float EDGE_DRIFT_COMB[3] = {0.00110221398f, 0.000275613245f, 0.00116035901f};  /* x_scale * w_scale[c] */
static const float EDGE_DRIFT_B[3] = {3.70064068f, 3.35815477f, -7.05879545f};
static const float EDGE_DRIFT_XS = 0.0263467673f;

/* Retourne l'état (0..2). `logits` (peut être NULL) reçoit les 3 logits. */
static inline int edge_drift_predict(const float *x, float *logits) {
    int32_t q[5];
    for (int i = 0; i < 5; i++) {
        float z = (x[i] - EDGE_DRIFT_MEAN[i]) / EDGE_DRIFT_SCALE[i];
        long r = lrintf(z / EDGE_DRIFT_XS);
        if (r > 127) r = 127;
        if (r < -127) r = -127;
        q[i] = (int32_t)r;
    }
    int best = 0;
    float best_v = 0.0f;
    for (int c = 0; c < 3; c++) {
        int32_t acc = 0;
        for (int i = 0; i < 5; i++) acc += q[i] * (int32_t)EDGE_DRIFT_W[c][i];
        float l = (float)acc * EDGE_DRIFT_COMB[c] + EDGE_DRIFT_B[c];
        if (logits) logits[c] = l;
        if (c == 0 || l > best_v) { best_v = l; best = c; }
    }
    return best;
}

#endif /* EDGE_DRIFT_Q8_MODEL_H */
