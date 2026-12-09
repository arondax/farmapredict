"""
Carga el catálogo limpio en SQLite.  ->  python -m src.cargar_catalogo

Lee data/cleaned/presentaciones.csv (lo genera python -m src.main), el mismo fichero
que usa el entrenamiento, para que la API y el modelo vean el mismo catálogo.

- tabla presentaciones   (una fila por CN)
- tabla vias_medicamento (pares nregistro-vía, de la columna via_administracion)

Las dos tablas se escriben en la misma carga: o se actualizan ambas o ninguna.
"""
from contextlib import closing
import os

import pandas as pd

from src.config import DATA_CLEANED_DIR
from src.persistencia import (
    conectar,
    guardar_catalogo,
    guardar_vias,
    inicializar,
    registrar_carga,
)

import logging

from src.registro import configurar_logging

logger = logging.getLogger(__name__)

RUTA_PRESENTACIONES = os.path.join(DATA_CLEANED_DIR, "presentaciones.csv")

# columna del CSV limpio -> columna de la tabla presentaciones
MAPA_CATALOGO = {
    "cn": "cn",
    "nregistro": "nregistro",
    "nombre_medicamento": "nombre",
    "laboratorio": "laboratorio",
    "es_comercializado": "comercializado",
    "dcp_id": "dcp_id",
    "dcp_nombre": "dcp_nombre",
    "principio_activo": "principio_activo",
}


def leer_presentaciones(ruta: str) -> pd.DataFrame:
    if not os.path.exists(ruta):
        raise FileNotFoundError(f"No existe {ruta}. Ejecuta primero: python -m src.main")
    df = pd.read_csv(ruta, sep=";", dtype=str)
    faltan = sorted((set(MAPA_CATALOGO) | {"via_administracion", "fecha_snapshot"}) - set(df.columns))
    if faltan:
        raise ValueError(f"Faltan columnas en {ruta}: {faltan}. Regenera con: python -m src.main")
    return df


def a_presentaciones(df: pd.DataFrame) -> list[dict]:
    """Filas del CSV -> dicts con las columnas de la tabla (NaN -> None, 'True'/'False' -> bool)."""
    catalogo = df[list(MAPA_CATALOGO)].rename(columns=MAPA_CATALOGO)
    catalogo = catalogo.astype(object).where(catalogo.notna(), None)
    catalogo["comercializado"] = catalogo["comercializado"] == "True"
    return catalogo.to_dict("records")


def a_vias(df: pd.DataFrame) -> list[tuple[str, str]]:
    """'VÍA ORAL|VÍA RECTAL' -> [(nregistro, 'VÍA ORAL'), (nregistro, 'VÍA RECTAL')]."""
    return [
        (nregistro, via.strip())
        for nregistro, vias in zip(df["nregistro"], df["via_administracion"])
        if isinstance(vias, str)
        for via in vias.split("|")
        if via.strip()
    ]


def fecha_datos(df: pd.DataFrame) -> str:
    """fecha_snapshot (UTC) -> día del snapshot en hora de Madrid."""
    return pd.Timestamp(df["fecha_snapshot"].iloc[0]).tz_convert("Europe/Madrid").date().isoformat()


def cargar(ruta_presentaciones: str = RUTA_PRESENTACIONES, ruta_db: str | None = None) -> None:
    df = leer_presentaciones(ruta_presentaciones)

    with closing(conectar(ruta_db)) as conn:
        inicializar(conn)
        with registrar_carga(conn, "presentaciones", ruta_presentaciones, fecha_datos(df)) as carga:
            n_vias = guardar_vias(conn, carga, a_vias(df))
            n_cn = guardar_catalogo(conn, carga, a_presentaciones(df))
            carga.n_registros = n_cn
            carga.mensaje = "; ".join(filter(None, [f"{n_vias} pares nregistro-vía", carga.mensaje]))

    logger.info(f"presentaciones: {n_cn} CN | vías: {n_vias} pares (nregistro, vía) | datos del {fecha_datos(df)}")


if __name__ == "__main__":
    configurar_logging()
    cargar()