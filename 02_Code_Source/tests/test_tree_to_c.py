"""Tests de l'export arbre -> C (MAR-3) : parité exacte entre scikit-learn et le code C compilé."""
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
from sklearn.tree import DecisionTreeClassifier

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "02_Code_Source"))  # pour importer ia.quantization

from ia.quantization.tree_to_c import float32_floor, structure, tree_to_c  # noqa: E402

CC = shutil.which("cc") or shutil.which("gcc") or shutil.which("clang")
NAMES = ["rms_g", "peak_g", "crest"]


def make_data(n=600, seed=1):
    rng = np.random.default_rng(seed)
    X = rng.uniform([0.002, 0.01, 3.0], [0.03, 0.32, 12.0], size=(n, 3)).astype(np.float32)
    y = ((X[:, 1] > 0.08) | ((X[:, 2] > 7.0) & (X[:, 0] > 0.01))).astype(int)
    return X, y


def test_float32_floor_never_exceeds_threshold():
    for t in [0.0543099977, 3.5899999141693115, 1e-5, 123.456789]:
        assert float(float32_floor(t)) <= t


def test_header_has_expected_markers():
    X, y = make_data()
    clf = DecisionTreeClassifier(max_depth=3, random_state=0).fit(X, y)
    text = tree_to_c(clf, NAMES)
    assert "edge_shock_predict" in text and "x[1]" in text
    assert "#ifndef EDGE_SHOCK_MODEL_H" in text and "x[0] = rms_g" in text


def test_wrong_classes_are_rejected():
    X, _ = make_data()
    clf = DecisionTreeClassifier().fit(X, np.where(X[:, 1] > 0.1, 2, 1))
    with pytest.raises(ValueError):
        tree_to_c(clf, NAMES)


def test_useless_split_is_removed():
    X = np.array([[0.003 + i * 1e-5, 0.02, 4.0 + i * 0.01] for i in range(30)] +
                 [[0.02, 0.2, 9.0]] * 30, dtype=np.float32)
    y = np.array([0] * 30 + [1] * 30)
    clf = DecisionTreeClassifier(random_state=0).fit(X, y)
    assert structure(clf)["n_leaves"] == 2


@pytest.mark.skipif(CC is None, reason="aucun compilateur C (cc/gcc/clang)")
def test_c_code_matches_sklearn_exactly(tmp_path):
    X, y = make_data()
    clf = DecisionTreeClassifier(max_depth=4, min_samples_leaf=3, class_weight="balanced",
                                 random_state=0).fit(X, y)
    # Cas limites : valeurs exactement sur les seuils et juste autour.
    thr = clf.tree_.threshold[clf.tree_.feature >= 0]
    feat = clf.tree_.feature[clf.tree_.feature >= 0]
    edge_rows = []
    for t, f in zip(thr, feat):
        base = X[0].copy()
        t32 = np.float32(t)
        for v in (t32, np.nextafter(t32, np.float32(-np.inf)), np.nextafter(t32, np.float32(np.inf))):
            r = base.copy()
            r[f] = v
            edge_rows.append(r)
    Xt = np.vstack([X, np.array(edge_rows, dtype=np.float32)])

    (tmp_path / "model.h").write_text(tree_to_c(clf, NAMES), encoding="utf-8")
    (tmp_path / "main.c").write_text(
        '#include <stdio.h>\n#include "model.h"\n'
        "int main(void){float x[3];float s;\n"
        'while(scanf("%f %f %f",&x[0],&x[1],&x[2])==3){int c=edge_shock_predict(x,&s);'
        'printf("%d %.6f\\n",c,s);}return 0;}\n')
    exe = tmp_path / "t"
    subprocess.run([CC, "-O1", "-o", str(exe), str(tmp_path / "main.c")], check=True)
    stdin = "\n".join(f"{a:.9g} {b:.9g} {c:.9g}" for a, b, c in Xt)
    out = subprocess.run([str(exe)], input=stdin, capture_output=True, text=True, check=True).stdout.split("\n")
    got = np.array([[float(v) for v in line.split()] for line in out if line.strip()])

    assert len(got) == len(Xt)
    np.testing.assert_array_equal(got[:, 0].astype(int), clf.predict(Xt))
    np.testing.assert_allclose(got[:, 1], clf.predict_proba(Xt)[:, 1], atol=2e-6)