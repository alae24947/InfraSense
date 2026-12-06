"""Vérifie que l'environnement Python est correct pour la partie IA (Maroua)."""
import platform
import sys

import joblib
import matplotlib
import numpy
import pandas
import pytest
import sklearn

print("Python      :", sys.version.split()[0])
print("Architecture:", platform.machine(), "(attendu : arm64)")
print("numpy       :", numpy.__version__)
print("pandas      :", pandas.__version__)
print("scikit-learn:", sklearn.__version__)
print("matplotlib  :", matplotlib.__version__)
print("joblib      :", joblib.__version__)
print("pytest      :", pytest.__version__)

assert sys.version_info[:2] == (3, 11), "Python 3.11 attendu (contrat d'équipe)"
assert platform.machine() == "arm64", "Python n'est pas natif Apple Silicon"
print("\nOK : environnement valide.")