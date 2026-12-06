"""Compensation en température de la fréquence modale (couche Fog)."""
from .compensation import (DEFAULT_MODEL_PATH, V0_MODEL_PATH, LinearCoef, TemperatureCompensator, compensate,
                           load_default, reset_default)

__all__ = ["DEFAULT_MODEL_PATH", "V0_MODEL_PATH", "LinearCoef", "TemperatureCompensator", "compensate",
           "load_default", "reset_default"]
