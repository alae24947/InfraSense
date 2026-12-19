// IT-8 desktop half: run edge/features_edge.h on the test vectors and print JSON for check_vectors.py --results.
// Input (stdin), one vector per line:  <name> <n> <x0> <x1> ... <x(n-1)>
// Output (stdout): {"name": {"rms_g":..,"peak_g":..,"crest":..,"f_hz":..}, ...}
// n = FEAT_N: one window (compute_features). n = k * FEAT_N (k > 1): one TELEMETRY of k windows, contract v3:
// rms/peak/crest of the last window, f_hz = spectrum_f_hz() of the SpectrumAcc filled by the k windows.
// Build: g++ -O2 -std=c++17 [-DFEAT_CLAMP_DELTA=1] [-DFEAT_USE_DOUBLE=1] -I../edge it8_host.cpp -o it8_host
#include <cstdio>
#include <iostream>
#include <string>
#include <vector>
#include "features_edge.h"

int main() {
  std::string name;
  int n;
  bool first = true;
  std::printf("{\n");
  while (std::cin >> name >> n) {
    std::vector<float> x(n);
    for (int i = 0; i < n; i++) std::cin >> x[i];
    if (n < FEAT_N || (n > FEAT_N && n % FEAT_N)) { std::fprintf(stderr, "%s: %d samples is not 1 or k windows\n", name.c_str(), n); return 2; }
    EdgeFeatures f;
    if (n == FEAT_N) {
      f = compute_features(x.data());
    } else {
      static SpectrumAcc acc;
      spectrum_reset(acc);
      for (int j = 0; j < n / FEAT_N; j++) f = compute_features(x.data() + j * FEAT_N, &acc);
      f.f_hz = (f.crest == 0.0f) ? 0.0f : spectrum_f_hz(acc);
    }
    std::printf("%s  \"%s\": {\"rms_g\": %.9g, \"peak_g\": %.9g, \"crest\": %.9g, \"f_hz\": %.9g}",
                first ? "" : ",\n", name.c_str(), f.rms_g, f.peak_g, f.crest, f.f_hz);
    first = false;
  }
  std::printf("\n}\n");
  std::fprintf(stderr, "build: clamp=%d double=%d sizeof(workspace)=%u B\n", FEAT_CLAMP_DELTA, FEAT_USE_DOUBLE,
               (unsigned)sizeof(feat_detail::Workspace));
  return 0;
}
