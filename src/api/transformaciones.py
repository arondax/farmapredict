import pandas as pd

CAMPOS_BASICOS = [
    "nregistro",
    "nombre",
    "labtitular",
    "cpresc",
    "dosis",
    "comerc",
    "receta",
    "generico",
    "psum",
]

CAMPOS_PRESENTACION_BOOL = [
    "huerfano",
    "biosimilar",
    "ema",
    "envaseClinico",
]

COLUMNAS_FECHA = ["fecha_aut", "fecha_rev"]


def extraer_medicamentos(registros: list[dict]) -> pd.DataFrame:
  """Extrae la información de /medicamentos y devuelve un DataFrame."""
  filas = []

  for med in registros:
    fila = {campo: med.get(campo) for campo in CAMPOS_BASICOS}

    fila["forma_farmaceutica"] = (
        med.get("formaFarmaceuticaSimplificada") or {}
    ).get("nombre")
    fila["vtm"] = (med.get("vtm") or {}).get("nombre")
    fila["vias"] = "|".join(
        v.get("nombre", "") for v in med.get("viasAdministracion") or []
    )

    estado = med.get("estado") or {}
    fila["fecha_aut"] = estado.get("aut")
    fila["fecha_rev"] = estado.get("rev")

    filas.append(fila)

  df = pd.DataFrame(filas)
  if df.empty:
    return df

  for col in COLUMNAS_FECHA:
    df[col] = pd.to_datetime(df[col], unit="ms", utc=True)

  return df


def extraer_presentaciones(
    registros: list[dict],
    df_medicamentos: pd.DataFrame | None = None,
) -> pd.DataFrame:
  """
    Extrae las presentaciones (/presentaciones) con las 6 variables constantes
    (dcp_id sin renombrar, huerfano, biosimilar, ema, envaseClinico, nosustituible)
    y cruza 'vias' desde df_medicamentos por nregistro.
    """
  filas = []

  for pres in registros:
    fila = {campo: pres.get(campo) for campo in CAMPOS_BASICOS}
    fila["cn"] = pres.get("cn")

    # 1. dcp.id -> dcp_id (conservar nombre exacto). Como texto: con nulos, pandas
    #    lo pasaría a float ("250841000140103.0") y los ID SNOMED > 2**53 perderían dígitos.
    dcp = pres.get("dcp") or {}
    fila["dcp_id"] = str(dcp["id"]) if dcp.get("id") is not None else None
    fila["dcp_nombre"] = dcp.get("nombre")

    # 2-5. Variables booleanas constantes de /presentaciones
    for campo_bool in CAMPOS_PRESENTACION_BOOL:
      val = pres.get(campo_bool)
      fila[campo_bool] = False if val is None else bool(val)

    # 6. nosustituible (en CIMA puede venir como dict {"id": ...} o como bool)
    nosust = pres.get("nosustituible")
    if isinstance(nosust, dict):
      fila["nosustituible"] = bool(nosust.get("id"))
    elif nosust is None:
      fila["nosustituible"] = False
    else:
      fila["nosustituible"] = bool(nosust)

    fila["forma_farmaceutica"] = (
        pres.get("formaFarmaceuticaSimplificada") or {}
    ).get("nombre")
    fila["vtm"] = (pres.get("vtm") or {}).get("nombre")

    estado = pres.get("estado") or {}
    fila["fecha_aut"] = estado.get("aut")
    fila["fecha_rev"] = estado.get("rev")

    filas.append(fila)

  df = pd.DataFrame(filas)
  if df.empty:
    return df

  for col in COLUMNAS_FECHA:
    if col in df.columns:
      df[col] = pd.to_datetime(df[col], unit="ms", utc=True)

  # 7. Cruzar vías con /medicamentos
  if df_medicamentos is not None and not df_medicamentos.empty:
    df = cruzar_vias_medicamentos(df, df_medicamentos)

  return df


def cruzar_vias_medicamentos(
    df_presentaciones: pd.DataFrame,
    df_medicamentos: pd.DataFrame,
) -> pd.DataFrame:
  """Recupera 'vias' haciendo LEFT JOIN por nregistro desde /medicamentos."""
  df_pres = df_presentaciones.copy()
  df_meds = df_medicamentos.copy()

  df_pres["nregistro"] = df_pres["nregistro"].astype("string").str.strip()
  df_meds["nregistro"] = df_meds["nregistro"].astype("string").str.strip()

  vias_por_med = df_meds[["nregistro", "vias"]].drop_duplicates(
      subset=["nregistro"]
  )

  if "vias" in df_pres.columns:
    df_pres = df_pres.drop(columns=["vias"])

  return df_pres.merge(vias_por_med, on="nregistro", how="left")