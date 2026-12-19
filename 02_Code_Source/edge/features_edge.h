// features_edge.h - Edge feature extraction (contract params.json v2, section 4.4). Header-only, no heap, no libs.
// MUST give the same numbers as 02_Code_Source/ia/data_preprocessing/features.py (IT-8: 45 test vectors).
//
//   1. keep FEAT_N samples                 4. rms_g = sqrt(mean(x^2)), peak_g = max|x|, crest = peak/rms
//   2. remove the window mean              5. f_hz: x * Hann (symmetric) -> |FFT| -> argmax in [lo, hi] Hz
//   3. no smoothing                           -> parabola through log of the 3 magnitudes around the peak
//                                          6. rms_g < FEAT_MIN_RMS_G -> crest = 0, f_hz = 0
// Contract v3 (telemetry): pass a SpectrumAcc to compute_features() for every window; at the telemetry,
// spectrum_f_hz() = the same peak search + log-parabola on the MEAN magnitude spectrum of the non-degenerate windows
// (features.py telemetry_features). Degenerate windows return before the FFT, so they are never added.
// Options (define before including):
//   FEAT_CLAMP_DELTA 1  clamp the parabola offset to [-0.5, 0.5] bin (contract v3 proposal, README P5). Default 0.
//   FEAT_USE_DOUBLE  1  compute the FFT in double (host tests). Default 0: float (ESP32 has a single-precision FPU).
#pragma once
#include <math.h>
#include <stdint.h>

#ifndef FEAT_FS_HZ
#define FEAT_FS_HZ 100.0          // [C] sampling_rate_hz
#endif
#ifndef FEAT_N
#define FEAT_N 256                // [C] window_samples (power of two)
#endif
#ifndef FEAT_BAND_LO_HZ
#define FEAT_BAND_LO_HZ 1.0       // [C] fft_band_hz
#endif
#ifndef FEAT_BAND_HI_HZ
#define FEAT_BAND_HI_HZ 20.0
#endif
#ifndef FEAT_MIN_RMS_G
#define FEAT_MIN_RMS_G 1e-6       // [C] min_rms_g
#endif
#ifndef FEAT_CLAMP_DELTA
#define FEAT_CLAMP_DELTA 0
#endif
#ifndef FEAT_USE_DOUBLE
#define FEAT_USE_DOUBLE 0
#endif
#ifndef FEAT_FLAG_PEAK_OOR
#define FEAT_FLAG_PEAK_OOR (1u << 7)   // [A] dominant peak outside [1,20] Hz: f_hz = 0 (B3/P6)
#endif

#if FEAT_USE_DOUBLE
typedef double feat_real_t;
#else
typedef float feat_real_t;
#endif

struct EdgeFeatures {
  float rms_g;
  float peak_g;
  float crest;
  float f_hz;
  uint8_t flags;   // FEAT_FLAG_PEAK_OOR when the dominant peak is outside [1,20] Hz
};

namespace feat_detail {

static_assert((FEAT_N & (FEAT_N - 1)) == 0, "FEAT_N must be a power of two");

struct Workspace {                 // ~4 KB with float; static so no task stack is used
  feat_real_t re[FEAT_N];
  feat_real_t im[FEAT_N];
  feat_real_t hann[FEAT_N];
  feat_real_t cosT[FEAT_N / 2];
  feat_real_t sinT[FEAT_N / 2];
  double mag[FEAT_N / 2 + 1];      // |FFT| of the last non-degenerate window (1 KB)
  bool ready;
};

inline Workspace& ws() {
  static Workspace w = {};
  if (!w.ready) {
    for (int i = 0; i < FEAT_N; i++)
      w.hann[i] = (feat_real_t)(0.5 * (1.0 - cos(2.0 * M_PI * i / (FEAT_N - 1))));
    for (int k = 0; k < FEAT_N / 2; k++) {
      w.cosT[k] = (feat_real_t)cos(2.0 * M_PI * k / FEAT_N);
      w.sinT[k] = (feat_real_t)sin(2.0 * M_PI * k / FEAT_N);
    }
    w.ready = true;
  }
  return w;
}

// In-place iterative radix-2 DIT FFT, forward (e^{-j...}) like numpy.
inline void fft(feat_real_t* re, feat_real_t* im, const feat_real_t* cosT, const feat_real_t* sinT) {
  for (int i = 1, j = 0; i < FEAT_N; i++) {
    int bit = FEAT_N >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) {
      feat_real_t t = re[i]; re[i] = re[j]; re[j] = t;
      t = im[i]; im[i] = im[j]; im[j] = t;
    }
  }
  for (int len = 2; len <= FEAT_N; len <<= 1) {
    const int half = len >> 1, step = FEAT_N / len;
    for (int s = 0; s < FEAT_N; s += len) {
      for (int k = 0; k < half; k++) {
        const feat_real_t wr = cosT[k * step], wi = -sinT[k * step];
        const int a = s + k, b = a + half;
        const feat_real_t tr = re[b] * wr - im[b] * wi;
        const feat_real_t ti = re[b] * wi + im[b] * wr;
        re[b] = re[a] - tr; im[b] = im[a] - ti;
        re[a] += tr;        im[a] += ti;
      }
    }
  }
}

// Peak search in [lo, hi] Hz + parabola through the log of the 3 magnitudes around the peak (rule 5).
inline float peak_f_hz(const double* mag) {
  const double df = FEAT_FS_HZ / FEAT_N;
  // P6 (B3): if the DOMINANT peak of the whole spectrum is outside [1,20] Hz, the frequency is invalid.
  int kg = 0;
  for (int i = 1; i <= FEAT_N / 2; i++) if (mag[i] > mag[kg]) kg = i;
  const double fg = kg * df;
  if (fg < FEAT_BAND_LO_HZ || fg > FEAT_BAND_HI_HZ) return 0.0f;

  int k_lo = (int)ceil(FEAT_BAND_LO_HZ / df - 1e-9);
  int k_hi = (int)floor(FEAT_BAND_HI_HZ / df + 1e-9);
  if (k_lo < 1) k_lo = 1;
  if (k_hi > FEAT_N / 2 - 1) k_hi = FEAT_N / 2 - 1;  // need k+1 for the parabola

  int k = k_lo;
  double best = -1;
  for (int i = k_lo; i <= k_hi; i++) {               // first maximum wins, like numpy.argmax
    if (mag[i] > best) { best = mag[i]; k = i; }
  }
  const double a = mag[k - 1], b = best, c = mag[k + 1];
  double delta = 0;
  if (a > 0 && b > 0 && c > 0) {
    const double la = log(a), lb = log(b), lc = log(c);
    const double d = la - 2 * lb + lc;
    if (d != 0) delta = 0.5 * (la - lc) / d;
  }
#if FEAT_CLAMP_DELTA
  if (delta > 0.5) delta = 0.5;
  if (delta < -0.5) delta = -0.5;
#endif
  return (float)((k + delta) * df);
}

}  // namespace feat_detail

// Sum of the magnitude spectra of the windows of one telemetry (contract v3). ~1 KB; reset after each telemetry.
struct SpectrumAcc {
  double sum[FEAT_N / 2 + 1];
  int n;
};
inline void spectrum_reset(SpectrumAcc& a) {
  for (int i = 0; i <= FEAT_N / 2; i++) a.sum[i] = 0;
  a.n = 0;
}
// f_hz of the telemetry from the mean spectrum; 0 if no non-degenerate window was added.
inline float spectrum_f_hz(const SpectrumAcc& a) {
  if (a.n == 0) return 0.0f;
  static double mean[FEAT_N / 2 + 1];
  for (int i = 0; i <= FEAT_N / 2; i++) mean[i] = a.sum[i] / a.n;
  return feat_detail::peak_f_hz(mean);
}

// Not re-entrant (static workspace): call from ONE task only (the proc task).
// acc (optional): the window's magnitude spectrum is added to it if the window is not degenerate.
inline EdgeFeatures compute_features(const float* x, SpectrumAcc* acc = nullptr) {
  using namespace feat_detail;
  Workspace& w = ws();
  EdgeFeatures out = {0, 0, 0, 0, 0};

  double mean = 0;
  for (int i = 0; i < FEAT_N; i++) mean += x[i];
  mean /= FEAT_N;

  double ss = 0, peak = 0;
  for (int i = 0; i < FEAT_N; i++) {
    const double v = (double)x[i] - mean;
    ss += v * v;
    if (fabs(v) > peak) peak = fabs(v);
    w.re[i] = (feat_real_t)v * w.hann[i];
    w.im[i] = 0;
  }
  const double rms = sqrt(ss / FEAT_N);
  out.rms_g = (float)rms;
  out.peak_g = (float)peak;
  if (rms < FEAT_MIN_RMS_G) return out;            // degenerate: crest = 0, f_hz = 0
  out.crest = (float)(peak / rms);

  fft(w.re, w.im, w.cosT, w.sinT);
  for (int i = 0; i <= FEAT_N / 2; i++) w.mag[i] = sqrt((double)w.re[i] * w.re[i] + (double)w.im[i] * w.im[i]);
  if (acc) {
    for (int i = 0; i <= FEAT_N / 2; i++) acc->sum[i] += w.mag[i];
    acc->n++;
  }
  out.f_hz = peak_f_hz(w.mag);
  if (out.f_hz == 0.0f) out.flags |= FEAT_FLAG_PEAK_OOR;
  return out;
}
