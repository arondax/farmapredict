"""
Nombres de los artefactos de cada entrenamiento.

Cada ejecución de entrenar.py tiene un sello UTC (p. ej. 20261205T170154Z) que aparece en:
- models/xgboost_v0_<sello>.joblib            (paquete del modelo servido)
- models/metricas_comparativa_<sello>.txt     (XGBoost frente a la regresión logística de referencia)
- models/riesgo_<sello>.csv                   (predicciones del modelo servido)
- la versión del modelo: xgboost_v0+<sello>

Así los ficheros no se sobrescriben (queda histórico), la versión es única por
entrenamiento y los tres artefactos de una ejecución se emparejan por el sello.
Este módulo no importa sklearn ni xgboost: lo usan también la carga en la BD y los tests.

Los artefactos de la regresión logística de NF3 (regresion_logistica_v0_*) no
encajan en el patrón: ultimos() los ignora.
"""
from dataclasses import dataclass
from datetime import datetime, timezone
import glob
import os
import re

from src.config import MODELS_DIR

#PREFIJO_MODELO = "regresion_logistica_v0"
PREFIJO_MODELO = "xgboost_v0"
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
        return os.path.join(MODELS_DIR, f"riesgo_{self.sello}.csv")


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