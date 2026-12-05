"""
Registra el modelo entrenado y sus predicciones en SQLite.  ->  python -m src.cargar_predicciones

Lee los dos artefactos que genera entrenar.exportar_artefactos:
- models/regresion_logistica_v0.joblib    (paquete con version, entrenado_en, métricas...)
- data/cleaned/riesgo_linea_base.csv      (una predicción por CN)

Comprueba que los dos salen del mismo entrenamiento antes de escribir nada.
Se ejecuta después de cada reentreno; repetirlo con los mismos artefactos no duplica nada.
"""
from contextlib import closing
import csv
import os

import joblib

from src.config import BASE_DIR, DATA_CLEANED_DIR
from src.persistencia import (
    conectar,
    guardar_modelo,
    guardar_predicciones,
    inicializar,
    registrar_carga,
)

RUTA_MODELO = os.path.join(BASE_DIR, "models", "regresion_logistica_v0.joblib")
RUTA_RIESGO = os.path.join(DATA_CLEANED_DIR, "riesgo_linea_base.csv")
CLAVES_PAQUETE = ("version", "entrenado_en", "fecha_calculo", "horizonte_dias", "features")


def leer_paquete(ruta: str) -> dict:
    """Paquete del modelo sin el estimador. Falla si el .joblib no trae metadatos."""
    if not os.path.exists(ruta):
        raise FileNotFoundError(f"No existe {ruta}. Entrena primero: python -m src.api.entrenar")
    objeto = joblib.load(ruta)
    if not isinstance(objeto, dict):
        raise ValueError(
            f"{os.path.basename(ruta)} es un estimador suelto, sin versión ni fecha de entrenamiento. "
            "Reentrena con entrenar.exportar_artefactos para generar el paquete con metadatos."
        )
    faltan = [c for c in CLAVES_PAQUETE if not objeto.get(c)]
    if faltan:
        raise ValueError(f"Al paquete del modelo le faltan metadatos: {faltan}")
    return {k: v for k, v in objeto.items() if k != "modelo"}


def leer_predicciones(ruta: str) -> list[dict]:
    if not os.path.exists(ruta):
        raise FileNotFoundError(f"No existe {ruta}. Entrena primero: python -m src.api.entrenar")
    with open(ruta, encoding="utf-8", newline="") as f:
        filas = list(csv.DictReader(f, delimiter=";"))
    if not filas:
        raise ValueError(f"{ruta} no tiene predicciones")
    return filas


def comprobar_coherencia(paquete: dict, filas: list[dict]) -> None:
    """El CSV y el .joblib tienen que ser del mismo entrenamiento."""
    modelos = {f["modelo"] for f in filas}
    fechas = {f["fecha_calculo"] for f in filas}
    horizontes = {int(f["horizonte_dias"]) for f in filas}
    errores = []
    if modelos != {paquete["version"]}:
        errores.append(f"modelo en el CSV {sorted(modelos)} != versión del paquete '{paquete['version']}'")
    if fechas != {str(paquete["fecha_calculo"])}:
        errores.append(f"fecha_calculo en el CSV {sorted(fechas)} != paquete '{paquete['fecha_calculo']}'")
    if horizontes != {int(paquete["horizonte_dias"])}:
        errores.append(f"horizonte en el CSV {sorted(horizontes)} != paquete {paquete['horizonte_dias']}")
    if errores:
        raise ValueError(
            "El CSV de riesgo y el .joblib no parecen del mismo entrenamiento: " + "; ".join(errores)
        )


def cargar(
    ruta_modelo: str = RUTA_MODELO,
    ruta_riesgo: str = RUTA_RIESGO,
    ruta_db: str | None = None,
) -> None:
    paquete = leer_paquete(ruta_modelo)
    filas = leer_predicciones(ruta_riesgo)
    comprobar_coherencia(paquete, filas)

    with closing(conectar(ruta_db)) as conn:
        inicializar(conn)
        with registrar_carga(conn, "predicciones", ruta_riesgo, paquete["fecha_calculo"]) as carga:
            guardar_modelo(conn, paquete, os.path.relpath(ruta_modelo, BASE_DIR))
            guardar_predicciones(conn, carga, paquete["version"], filas)

    print(
        f"modelo {paquete['version']} (entrenado {paquete['entrenado_en']}) | "
        f"{carga.n_registros} predicciones del {paquete['fecha_calculo']}"
    )


if __name__ == "__main__":
    cargar()