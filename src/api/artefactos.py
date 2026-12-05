"""
Nombres de los artefactos de cada entrenamiento.

Cada ejecución de entrenar.py tiene un sello UTC (p. ej. 20261205T170154Z) que aparece en:
- models/regresion_logistica_v0_<sello>.joblib     (paquete del modelo)
- models/metricas_comparativa_<sello>.txt          (comparativa RL vs XGBoost)
- data/cleaned/riesgo_linea_base_<sello>.csv       (predicciones)
- la versión del modelo: regresion_logistica_v0+<sello>

Así los ficheros no se sobrescriben (queda histórico), la versión es única por
entrenamiento y los tres artefactos de una ejecución se emparejan por el sello.
Este módulo no importa sklearn ni xgboost: lo usan también la carga en la BD y los tests.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import glob
import os
import re

from src.config import DATA_CLEANED_DIR, MODELS_DIR

PREFIJO_MODELO = "regresion_logistica_v0"
FORMATO_SELLO = "%Y%m%dT%H%M%SZ"
_PATRON_MODELO = re.compile(rf"^{PREFIJO_MODELO}_(\d{{8}}T\d{{6}}Z)\.joblib$")


@dataclass(frozen=True)
class Artefactos:
    sello: str

    @property
    def version(self) -> str:
        return f"{PREFIJO_MODELO}+{self.sello}"

    @property
    def entrenado_en(self) -> str:
        """El sello como ISO-8601 UTC."""
        return datetime.strptime(self.sello, FORMATO_SELLO).replace(tzinfo=timezone.utc).isoformat()

    @property
    def modelo(self) -> str:
        return os.path.join(MODELS_DIR, f"{PREFIJO_MODELO}_{self.sello}.joblib")

    @property
    def metricas(self) -> str:
        return os.path.join(MODELS_DIR, f"metricas_comparativa_{self.sello}.txt")

    @property
    def riesgo(self) -> str:
        return os.path.join(DATA_CLEANED_DIR, f"riesgo_linea_base_{self.sello}.csv")


def nuevos() -> Artefactos:
    """Artefactos para un entrenamiento que empieza ahora."""
    return Artefactos(datetime.now(timezone.utc).strftime(FORMATO_SELLO))


def de_sello(sello: str) -> Artefactos:
    datetime.strptime(sello, FORMATO_SELLO)  # valida el formato
    return Artefactos(sello)


def ultimos(carpeta: str | None = None) -> Artefactos:
    """Artefactos del entrenamiento más reciente que hay en models/."""
    carpeta = carpeta or MODELS_DIR
    sellos = sorted(
        m.group(1)
        for ruta in glob.glob(os.path.join(carpeta, f"{PREFIJO_MODELO}_*.joblib"))
        if (m := _PATRON_MODELO.match(os.path.basename(ruta)))
    )
    if not sellos:
        raise FileNotFoundError(
            f"No hay modelos con sello en {carpeta}. Entrena primero: python -m src.api.entrenar"
        )
    return Artefactos(sellos[-1])