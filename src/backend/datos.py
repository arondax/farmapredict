"""
Acceso a datos del backend: todo se lee de SQLite (src.persistencia, en solo lectura).

El resto del backend usa estas funciones y no sabe de dónde vienen los datos.
Para cargar la BD: src.cargar_catalogo, src.construir_incidencias y src.cargar_predicciones.
"""

from collections import defaultdict
from contextlib import closing
from functools import lru_cache
import sqlite3

from src.persistencia import conectar


# --- Utilidades ---


def _consultar(sql: str, parametros: tuple = ()) -> list[sqlite3.Row]:
  """Ejecuta una consulta en solo lectura y devuelve todas las filas."""
  with closing(conectar(solo_lectura=True)) as conn:
    return conn.execute(sql, parametros).fetchall()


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
  """CN -> problema de suministro activo."""
  return {
      f["cn"]: {
          "tipo": f["tipo"],
          "fecha_inicio": f["fecha_inicio"],
          "fecha_fin_prevista": f["fecha_fin_prevista"],
          "observaciones": f["observaciones"],
      }
      for f in _consultar(
          "SELECT cn, tipo, fecha_inicio, fecha_fin_prevista, observaciones"
          " FROM incidencias WHERE activa = 1 ORDER BY fecha_inicio"
      )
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


def _modelo_actual() -> sqlite3.Row | None:
  """El modelo entrenado más recientemente."""
  filas = _consultar(
      "SELECT version, entrenado_en, horizonte_dias FROM modelos"
      " ORDER BY entrenado_en DESC LIMIT 1"
  )
  return filas[0] if filas else None


@lru_cache(maxsize=1)
def cargar_riesgo() -> dict[str, dict] | None:
  """CN -> última predicción del modelo actual, o None si aún no hay predicciones."""
  modelo = _modelo_actual()
  if modelo is None:
    return None
  filas = _consultar(
      "SELECT cn, riesgo, nivel, horizonte_dias, modelo_version AS modelo, fecha_calculo"
      " FROM predicciones WHERE modelo_version = ? AND fecha_calculo = ("
      "   SELECT MAX(fecha_calculo) FROM predicciones WHERE modelo_version = ?)",
      (modelo["version"], modelo["version"]),
  )
  return {f["cn"]: dict(f) for f in filas} or None


@lru_cache(maxsize=1)
def info_modelo() -> dict:
  """Metadatos del modelo actual para el endpoint /health."""
  modelo = _modelo_actual()
  if modelo is None:
    return {"version": "no_disponible", "entrenado_en": None, "horizonte_dias": None}
  return dict(modelo)

@lru_cache(maxsize=1)
def fechas_datos() -> dict[str, str | None]:
  """Fecha de los datos de cada carga correcta más reciente (para /health)."""
  filas = _consultar(
      "SELECT fuente, MAX(fecha_datos) AS fecha FROM cargas"
      " WHERE estado = 'ok' AND fuente IN ('presentaciones', 'incidencias')"
      " GROUP BY fuente"
  )
  por_fuente = {f["fuente"]: f["fecha"] for f in filas}
  return {
      "presentaciones": por_fuente.get("presentaciones"),
      # La clave se mantiene como 'psuministro' para no cambiar la respuesta de /health
      "psuministro": por_fuente.get("incidencias"),
  }


def recargar() -> None:
  """Vacía la caché para releer la base de datos sin reiniciar el servidor."""
  for funcion in (
      cargar_presentaciones,
      cargar_problemas_activos,
      indice_por_dcp,
      cargar_vias,
      cargar_riesgo,
      info_modelo,
      fechas_datos,
  ):
    funcion.cache_clear()