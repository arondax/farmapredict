"""
Acceso a datos del backend.

Catálogo y vías se leen de SQLite (src.persistencia, en solo lectura). Los problemas
de suministro y el riesgo siguen leyendo raw/CSV hasta migrarlos. El resto del backend
usa estas funciones y no sabe de dónde vienen los datos.
"""

from collections import defaultdict
from contextlib import closing
import csv
from datetime import datetime
from functools import lru_cache
import os
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

import joblib

from src.api.almacenamiento import fecha_de_snapshot, leer_snapshot, ultimo_snapshot
from src.config import DATA_CLEANED_DIR
from src.persistencia import conectar

ZONA = ZoneInfo("Europe/Madrid")
RUTA_RIESGO = os.path.join(DATA_CLEANED_DIR, "riesgo_linea_base.csv")
RUTA_MODELO = os.path.join(
    DATA_CLEANED_DIR, "..", "..", "models", "regresion_logistica_v0.joblib"
)


# --- Utilidades ---


def _consultar(sql: str, parametros: tuple = ()) -> list[sqlite3.Row]:
  """Ejecuta una consulta en solo lectura y devuelve todas las filas."""
  with closing(conectar(solo_lectura=True)) as conn:
    return conn.execute(sql, parametros).fetchall()


def ms_a_fecha(ms: int | None) -> str | None:
  """Epoch en milisegundos de CIMA -> fecha ISO en hora de Madrid."""
  if ms is None:
    return None
  return datetime.fromtimestamp(ms / 1000, tz=ZONA).date().isoformat()
# --- Carga (una vez por proceso; recargar() para refrescar) ---


@lru_cache(maxsize=1)
def cargar_presentaciones() -> dict[str, dict]:
  """CN -> presentación resumida."""
  filas = _consultar(
      "SELECT cn, nregistro, nombre, laboratorio, comercializado, dcp_id,"
      " dcp_nombre, principio_activo FROM presentaciones"
  )
  if not filas:
    raise RuntimeError(
        "El catálogo está vacío. Ejecuta: python -m src.cargar_catalogo"
    )
  return {
      f["cn"]: {**dict(f), "comercializado": bool(f["comercializado"])}
      for f in filas
  }


@lru_cache(maxsize=1)
def cargar_problemas_activos() -> dict[str, dict]:
  """CN -> problema de suministro activo, con fechas ya convertidas."""
  registros = leer_snapshot(ultimo_snapshot("psuministro"))
  return {
      str(r["cn"]): {
          "tipo": r.get("tipoProblemaSuministro"),
          "fecha_inicio": ms_a_fecha(r.get("fini")),
          "fecha_fin_prevista": ms_a_fecha(r.get("ffin")),
          "observaciones": r.get("observ"),
      }
      for r in registros
      if r.get("activo", True)
  }


@lru_cache(maxsize=1)
def indice_por_dcp() -> dict[str, list[str]]:
  """dcp_id -> lista de CN con ese DCP (para el recomendador)."""
  indice: dict[str, list[str]] = defaultdict(list)
  for cn, p in cargar_presentaciones().items():
    if p["dcp_id"]:
      indice[p["dcp_id"]].append(cn)
  return dict(indice)


@lru_cache(maxsize=1)
def cargar_vias() -> dict[str, frozenset[str]]:
  """nregistro -> vías de administración."""
  vias: dict[str, set[str]] = defaultdict(set)
  for f in _consultar("SELECT nregistro, via FROM vias_medicamento"):
    vias[f["nregistro"]].add(f["via"])
  return {nregistro: frozenset(v) for nregistro, v in vias.items()}


@lru_cache(maxsize=1)
def cargar_riesgo() -> dict[str, dict] | None:
  """CN -> predicción de riesgo, o None si el modelo aún no ha generado el fichero."""
  if not os.path.exists(RUTA_RIESGO):
    return None
  with open(RUTA_RIESGO, encoding="utf-8", newline="") as f:
    return {
        fila["cn"]: {
            "cn": fila["cn"],
            "riesgo": float(fila["riesgo"]),
            "nivel": fila["nivel"],
            "horizonte_dias": int(fila["horizonte_dias"]),
            "modelo": fila["modelo"],
            "fecha_calculo": fila["fecha_calculo"],
        }
        for fila in csv.DictReader(f, delimiter=";")
    }


@lru_cache(maxsize=1)
def cargar_paquete_modelo(ruta: str | Path = RUTA_MODELO) -> dict:
  """Carga el paquete del modelo desde .joblib, manteniendo compatibilidad si es un estimador suelto."""
  ruta_path = Path(ruta)
  if not ruta_path.exists():
    return {
        "version": "no_disponible",
        "entrenado_en": None,
        "horizonte_dias": None,
        "features": None,
        "metricas": {},
        "modelo": None,
    }

  objeto = joblib.load(ruta_path)
  if isinstance(objeto, dict) and "modelo" in objeto:
    return objeto

  return {
      "version": "regresion_logistica_v0_sin_metadatos",
      "entrenado_en": None,
      "horizonte_dias": None,
      "features": None,
      "metricas": {},
      "modelo": objeto,
  }


def info_modelo() -> dict:
  """Metadatos resumidos del modelo para el endpoint /health."""
  paquete = cargar_paquete_modelo()
  return {
      "version": paquete.get("version"),
      "entrenado_en": paquete.get("entrenado_en"),
      "horizonte_dias": paquete.get("horizonte_dias"),
  }

def fechas_datos() -> dict[str, str]:
  """Fecha de los datos cargados (para /health)."""
  fila = _consultar(
      "SELECT MAX(fecha_datos) FROM cargas"
      " WHERE fuente = 'presentaciones' AND estado = 'ok'"
  )[0]
  return {
      "presentaciones": fila[0],
      # TODO: pasa a la tabla cargas cuando se migren las incidencias
      "psuministro": fecha_de_snapshot(ultimo_snapshot("psuministro")),
  }

def recargar() -> None:
  """Vacía la caché para leer los últimos snapshots sin reiniciar el servidor."""
  for funcion in (
      cargar_presentaciones,
      cargar_problemas_activos,
      indice_por_dcp,
      cargar_vias,
      cargar_riesgo,
      cargar_paquete_modelo,
  ):
    funcion.cache_clear()