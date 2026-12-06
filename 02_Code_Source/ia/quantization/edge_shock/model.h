/* FICHIER GÉNÉRÉ AUTOMATIQUEMENT : ne pas modifier à la main.
 * edge-0.1.0 | arbre depth=1 feuilles=2 | features=['rms_g', 'peak_g', 'crest'] | donnees=dataset_v0.csv (train)
 * Ordre des features (identique au firmware) :
 *   x[0] = rms_g
 *   x[1] = peak_g
 *   x[2] = crest
 * Retour : 1 = choc, 0 = pas de choc. `score` (peut être NULL) = proportion de la
 * classe choc dans la feuille (pondérée par class_weight) : NON calibrée.
 * Seuils en float32 (PAS de quantification int8). Aucune variable globale.
 */
#ifndef EDGE_SHOCK_MODEL_H
#define EDGE_SHOCK_MODEL_H

#define EDGE_SHOCK_N_FEATURES 3

static inline int edge_shock_predict(const float *x, float *score) {
    if (x[1] <= 0.0543099977f) {  /* peak_g */
        if (score) *score = 0.000000f;
        return 0;
    } else {
        if (score) *score = 1.000000f;
        return 1;
    }
}

#endif /* EDGE_SHOCK_MODEL_H */
