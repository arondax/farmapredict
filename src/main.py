import glob
import json
import os
import re
from datetime import datetime

import pandas as pd

from src.api.almacenamiento import guardar_csv
from src.api.limpieza_medicamentos import limpiar_medicamentos
from src.api.transformaciones import extraer_medicamentos, extraer_presentaciones
from src.config import DATA_CLEANED_DIR, DATA_RAW_DIR
import logging

from src.registro import configurar_logging

logger = logging.getLogger(__name__)

PATRON_RAW_PRES = os.path.join(DATA_RAW_DIR, "cima", "presentaciones_*.json")
PATRON_RAW_MEDS = os.path.join(
    DATA_RAW_DIR, "cima", "medicamentos-todos_*.json"
)
PATRON_RAW_MEDS_ALT = os.path.join(DATA_RAW_DIR, "cima", "medicamentos_*.json")
PATRON_TS = re.compile(r"_(\d{8}_\d{6})\.json$")


def _ultimo_por_patron(patron: str) -> str | None:
  archivos = sorted(glob.glob(patron))
  return archivos[-1] if archivos else None


def _leer_registros(ruta: str) -> list[dict]:
  with open(ruta, encoding="utf-8") as f:
    contenido = json.load(f)
  if isinstance(contenido, dict):
    return contenido.get(
        "resultados", contenido.get("presentaciones", [contenido])
    )
  return contenido


def main() -> None:
  ruta_pres = _ultimo_por_patron(PATRON_RAW_PRES)
  ruta_meds = _ultimo_por_patron(PATRON_RAW_MEDS) or _ultimo_por_patron(
      PATRON_RAW_MEDS_ALT
  )

  if not ruta_pres and not ruta_meds:
    raise FileNotFoundError(
        f"No hay snapshots JSON en {os.path.join(DATA_RAW_DIR, 'cima')}"
    )

  df_meds = pd.DataFrame()
  if ruta_meds:
    logger.info(f"Snapshot medicamentos: {os.path.basename(ruta_meds)}")
    df_meds = extraer_medicamentos(_leer_registros(ruta_meds))

  if ruta_pres:
    ruta_base = ruta_pres
    logger.info(f"Snapshot presentaciones: {os.path.basename(ruta_pres)}")
    df = extraer_presentaciones(
        _leer_registros(ruta_pres), df_medicamentos=df_meds
    )
  else:
    ruta_base = ruta_meds
    df = df_meds

  m = PATRON_TS.search(ruta_base)
  if not m:
    raise ValueError(f"El nombre no contiene timestamp: {ruta_base}")
  ts = m.group(1)

  df = limpiar_medicamentos(df, datetime.strptime(ts, "%Y%m%d_%H%M%S"))

  ruta_ts = guardar_csv(
      df, "medicamentos-limpios", carpeta=DATA_CLEANED_DIR, timestamp=ts
  )
  ruta_estandar = os.path.join(DATA_CLEANED_DIR, "presentaciones.csv")
  df.to_csv(ruta_estandar, sep=";", index=False)

  logger.info(f"Proceso finalizado. Generados: {ruta_ts} | {ruta_estandar}")  


if __name__ == "__main__":
  configurar_logging()
  main()