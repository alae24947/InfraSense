"""Resolution re-test (README task R1): can ONE 256-sample window detect a 0.15 Hz drop?
Compares the old claim (steady sine + white noise) with a damped-oscillator + MPU noise model, and
measures the 4-spectra averaging of params.json (telemetry_every_n_windows) proposed for params v3.
Results are [M-syn] (synthetic data), not [M] on a real building.  Run: python resolution_test.py

Uses the repo features.py (after the 25-window parity check of generate_v1), so the numbers come from
the same code as the dataset. The 4-spectra estimate averages the Hann magnitude spectra of 4 windows,
then applies the SAME peak search (bins 3..51) and log-parabola as the contract. Averaging magnitudes
(not power) is an [A] until params v3 fixes it.
"""
import numpy as np
import gen_config as C
from generate_v1 import resonator, get_features   # also puts data_preprocessing on sys.path
import params_loader

P = params_loader.load()
N_AVG = int(P["raw"].get("telemetry_every_n_windows", 4))
feat = get_features("auto", np.random.default_rng(C.SEED + 1))
rng = np.random.default_rng(7); NT = 1500; DROP = 0.15
_HANN = np.hanning(C.WINDOW); _DF = C.FS_HZ / C.WINDOW
K_MIN, K_MAX = int(np.ceil(P["fmin"] / _DF)), int(np.floor(P["fmax"] / _DF))


def window(model, f, zeta):
    if model == "sine":
        t = np.arange(C.WINDOW) / C.FS_HZ
        return 0.004 * np.sin(2 * np.pi * f * t + rng.uniform(0, 6.28)) + rng.normal(0, C.MPU_NOISE_RMS_G, C.WINDOW)
    return C.SIGNAL_RMS_G * np.exp(rng.normal(0, C.SIGNAL_RMS_LOGSTD)) * resonator(rng, f, zeta=zeta) + rng.normal(0, C.MPU_NOISE_RMS_G, C.WINDOW)


def f_avg(ws):
    """f_hz from the mean of the Hann magnitude spectra of several windows (contract peak + log-parabola)."""
    mag = np.mean([np.abs(np.fft.rfft((w - w.mean()) * _HANN)) for w in ws], axis=0)
    k = K_MIN + int(np.argmax(mag[K_MIN:K_MAX + 1]))
    a, b, c = mag[k - 1], mag[k], mag[k + 1]
    delta = 0.0
    if a > 0 and b > 0 and c > 0:
        la, lb, lc = np.log(a), np.log(b), np.log(c)
        d = la - 2 * lb + lc
        if d != 0: delta = 0.5 * (la - lc) / d
    return (k + delta) * _DF


def med(v, k):
    return v if k == 1 else np.median(v[:len(v) // k * k].reshape(-1, k), axis=1)


def series(m, f, zeta):
    """NT telemetries: single-window f_hz (first window) and N_AVG-spectra f_hz, from the same windows."""
    single, avg = np.empty(NT), np.empty(NT)
    for i in range(NT):
        ws = [window(m, f, zeta) for _ in range(N_AVG)]
        single[i] = feat(ws[0])["f_hz"]; avg[i] = f_avg(ws)
    return single, avg


print(f"Spectra averaged per telemetry: {N_AVG}. Threshold = f0 - {DROP / 2} Hz.  (1w = one window, a{N_AVG} = {N_AVG}-spectra average, med6 = median of 6 telemetries)")
print(f"{'model':<16}{'f0':>6}{'std 1w':>8}{'std a' + str(N_AVG):>8}{'TPR 1w':>8}{'FPR 1w':>8}"
      f"{'TPR a' + str(N_AVG):>8}{'FPR a' + str(N_AVG):>8}{'TPR med6':>10}{'FPR med6':>10}")
saved = None
for model, zeta in (("sine", 0), ("damped z=1%", .01), ("damped z=1.5%", .015), ("damped z=2%", .02)):
    for f0 in (6.84, 9.10):
        m = "sine" if model == "sine" else "damped"
        h1, ha = series(m, f0, zeta); d1, da = series(m, f0 - DROP, zeta)
        thr = f0 - DROP / 2
        print(f"{model:<16}{f0:>6}{h1.std():>8.3f}{ha.std():>8.3f}{(d1 < thr).mean():>8.2f}{(h1 < thr).mean():>8.2f}"
              f"{(da < thr).mean():>8.2f}{(ha < thr).mean():>8.2f}{(med(d1, 6) < thr).mean():>10.2f}{(med(h1, 6) < thr).mean():>10.2f}")
        if model == "damped z=1.5%" and f0 == 6.84:
            saved = (h1, d1, ha, da, thr)

print(f"\nAggregation (f0=6.84 Hz, z=1.5%, median over K telemetries):")
print(f"{'K':>4}{'std 1w':>9}{'Det 1w':>9}{'FA 1w':>9}{'std a' + str(N_AVG):>9}{'Det a' + str(N_AVG):>9}{'FA a' + str(N_AVG):>9}")
h1, d1, ha, da, thr = saved
for k in (1, 6, 12, 36, 72):
    print(f"{k:>4}{med(h1, k).std():>9.3f}{(med(d1, k) < thr).mean():>9.2f}{(med(h1, k) < thr).mean():>9.2f}"
          f"{med(ha, k).std():>9.3f}{(med(da, k) < thr).mean():>9.2f}{(med(ha, k) < thr).mean():>9.2f}")
