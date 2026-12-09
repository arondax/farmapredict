from datetime import datetime, timezone
import glob
import os
from pathlib import Path
import subprocess

import joblib
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier, train
from src.api.artefactos import Artefactos, nuevos
from src.config import BASE_DIR, DATA_CLEANED_DIR, DATA_RAW_DIR

# ---------------------------------------------------------
# Configuración global y constantes
# ---------------------------------------------------------
HORIZONTE = 30
HORIZONTE = 30
# Primer corte (lunes). Los cortes van cada 7 días desde aquí hasta el último
# que permiten los datos: ver calcular_cortes().
INICIO_CORTES = pd.Timestamp("2026-05-04")
FRECUENCIA_CORTES = "7D"
SEMANAS_TEST = 4
# El snapshot del día D se toma de madrugada, así que ese día casi no está
# observado. Con 1, la ventana de la etiqueta (t, t + HORIZONTE] del último
# corte queda observada entera. Con 0 se acepta el día del snapshot.
DIAS_SIN_OBSERVAR = 1
PATRON_PSUMINISTRO = os.path.join(DATA_RAW_DIR, "cima", "psuministro_*.json")
CONTEOS = [
    "n_alt_dcp",
    "n_alt_vtm",
    "n_labs_vtm",
    "inc_lab_90d",
    "inc_vtm_90d",
    "activas_vtm_t",
    "activas_dcp_t",
]
BINARIAS = [
    "generico",
    "huerfano",
    "biosimilar",
    "receta",
    "ema",
    "envase_clinico",
    "no_sustituible",
]
FEATURES = CONTEOS + BINARIAS + ["antiguedad_anios"]

COLUMNAS_OBLIGATORIAS_PRES = [
    "cn",
    "nregistro",
    "laboratorio",
    "vtm_id",
    "dcp_id",
    "comercializado",
    "receta",
    "generico",
    "huerfano",
    "biosimilar",
    "ema",
    "envase_clinico",
    "no_sustituible",
    "vias",
    "fecha_autorizacion",
]



def _git(carpeta, *args):
  """Ejecuta git en `carpeta` y devuelve la salida, o None si falla o sale vacía."""
  try:
    res = subprocess.run(
        ["git", "-C", str(carpeta), *args],
        capture_output=True, text=True, check=True,
    )
  except (OSError, subprocess.CalledProcessError):
    return None
  return res.stdout.strip() or None


def obtener_commit_datos() -> str:
  """
  Commit del worktree de snapshots del que se leen los datos (FARMAPREDICT_RAW_DIR).

  Devuelve 'datos-v1.0 (abc1234)' si HEAD tiene tag, 'abc1234' si no, con
  '-dirty' si el worktree tiene cambios. Devuelve 'desconocido' si la carpeta
  no es un repo git o es el propio repo de código (no hay .env): nunca cae
  al commit del código.
  """
  raiz = _git(DATA_RAW_DIR, "rev-parse", "--show-toplevel")
  if raiz is None or Path(raiz).resolve() == Path(BASE_DIR).resolve():
    return "desconocido"
  sha = _git(raiz, "rev-parse", "--short", "HEAD")
  if sha is None:
    return "desconocido"
  tag = _git(raiz, "describe", "--tags", "--exact-match")
  sucio = _git(raiz, "status", "--porcelain")
  version = f"{tag} ({sha})" if tag else sha
  return f"{version}-dirty" if sucio else version


def obtener_commit_codigo() -> str:
  """Commit del repo de código, con '-dirty' si hay cambios sin commitear en src/."""
  sha = _git(BASE_DIR, "rev-parse", "--short", "HEAD")
  if sha is None:
    return "desconocido"
  sucio = _git(BASE_DIR, "status", "--porcelain", "--untracked-files=no", "--", "src")
  return f"{sha}-dirty" if sucio else sha


def cargar_datos(
    ruta_inc: str | None = None,
    ruta_pres: str | None = None,
):
  """Carga los DataFrames mapeando separadores y columnas clave, y valida columnas obligatorias."""
  ruta_inc = ruta_inc or os.path.join(DATA_CLEANED_DIR, "incidencias.csv")
  ruta_pres = ruta_pres or os.path.join(DATA_CLEANED_DIR, "presentaciones.csv")

  if not os.path.exists(ruta_pres):
    candidatos = glob.glob(
        os.path.join(DATA_CLEANED_DIR, "medicamentos-limpios*.csv")
    ) + glob.glob(os.path.join(DATA_CLEANED_DIR, "presentaciones*.csv"))
    if candidatos:
      ruta_pres = candidatos[0]
      print(f"Cargando presentaciones desde: {ruta_pres}")
    else:
      raise FileNotFoundError(
          f"No se encontró ningún archivo de presentaciones en '{DATA_CLEANED_DIR}'. "
          "Ejecuta primero 'python -m src.main' para generar los datos limpios."
      )

  inc = pd.read_csv(
      ruta_inc,
      sep=";",
      dtype={"cn": str, "nregistro": str},
      parse_dates=["fecha_inicio", "fecha_fin"],
  )

  with open(ruta_pres, "r", encoding="utf-8") as f:
    primera_linea = f.readline()
  sep_pres = ";" if ";" in primera_linea else ","

  pres_todas = pd.read_csv(
      ruta_pres,
      sep=sep_pres,
      dtype={"cn": str, "nregistro": str, "dcp_id": str},
  )

  renombres = {
      "es_comercializado": "comercializado",
      "requiere_receta": "receta",
      "es_generico": "generico",
      "principio_activo_norm": "vtm_id",
      "envaseClinico": "envase_clinico",
      "nosustituible": "no_sustituible",
      "via_administracion": "vias",
  }
  pres_todas = pres_todas.rename(columns=renombres)

  if "cn" not in pres_todas.columns and "nregistro" in pres_todas.columns:
    pres_todas["cn"] = pres_todas["nregistro"]
  if "nregistro" not in pres_todas.columns and "cn" in pres_todas.columns:
    pres_todas["nregistro"] = pres_todas["cn"]

  faltan = sorted(set(COLUMNAS_OBLIGATORIAS_PRES) - set(pres_todas.columns))
  if faltan:
    raise ValueError(
        f"Faltan columnas obligatorias en '{ruta_pres}': {faltan}. "
        "Regenera los datos limpios antes de ejecutar el entrenamiento."
    )

  pres_todas["fecha_autorizacion"] = pd.to_datetime(
      pres_todas["fecha_autorizacion"], errors="coerce"
  )
  if pres_todas["fecha_autorizacion"].dt.tz is not None:
    pres_todas["fecha_autorizacion"] = (
        pres_todas["fecha_autorizacion"]
        .dt.tz_convert("Europe/Madrid")
        .dt.tz_localize(None)
    )

  pres_todas["comercializado"] = (
      pres_todas["comercializado"].fillna(True).astype(bool)
  )

  return inc, pres_todas


def detectar_columna_link(pres: pd.DataFrame, inc: pd.DataFrame) -> str:
  """Determina automáticamente si la unión entre tablas debe hacerse por 'cn' o por 'nregistro'."""
  if (
      "cn" in pres.columns
      and "cn" in inc.columns
      and pres["cn"].isin(inc["cn"]).any()
  ):
    return "cn"
  if (
      "nregistro" in pres.columns
      and "nregistro" in inc.columns
      and pres["nregistro"].isin(inc["nregistro"]).any()
  ):
    return "nregistro"
  return "cn" if "cn" in pres.columns else "nregistro"
def fecha_ultimo_snapshot(patron: str = PATRON_PSUMINISTRO) -> pd.Timestamp:
  """
  Fecha del último snapshot diario de psuministro (psuministro_YYYYMMDD_HHMMSS.json).

  Los backfill_psuministro_*.jsonl no cuentan: no encajan en el patrón.
  """
  rutas = sorted(glob.glob(patron))  # el sello del nombre ordena por fecha
  if not rutas:
    raise FileNotFoundError(
        f"No hay snapshots de psuministro con el patrón {patron}. "
        "Revisa FARMAPREDICT_RAW_DIR."
    )
  fecha = os.path.basename(rutas[-1]).split("_")[1]
  return pd.Timestamp(datetime.strptime(fecha, "%Y%m%d"))


def calcular_cortes(
    fin_datos: pd.Timestamp,
    inicio: pd.Timestamp = INICIO_CORTES,
    horizonte: int = HORIZONTE,
    dias_sin_observar: int = DIAS_SIN_OBSERVAR,
    semanas_test: int = SEMANAS_TEST,
) -> pd.DatetimeIndex:
  """
  Cortes semanales desde `inicio` hasta el último cuya etiqueta se puede observar entera.

  La etiqueta de un corte t mira las incidencias que empiezan en (t, t + horizonte],
  así que t + horizonte no puede pasar del último día observado. Si pasara, la
  ventana quedaría truncada y saldrían falsos negativos.
  """
  ultimo = pd.Timestamp(fin_datos) - pd.Timedelta(days=horizonte + dias_sin_observar)
  cortes = pd.date_range(inicio, ultimo, freq=FRECUENCIA_CORTES)

  # Misma regla que hacer_split_temporal: tiene que quedar al menos un corte de train.
  if len(cortes) < semanas_test or not (
      cortes <= cortes[-semanas_test] - pd.Timedelta(days=horizonte)
  ).any():
    raise ValueError(
        f"Con datos hasta {pd.Timestamp(fin_datos).date()} solo hay {len(cortes)} cortes"
        f" desde {pd.Timestamp(inicio).date()}: no queda ninguno para train."
    )
  return cortes

def calcular_features_estaticas(
    pres_todas: pd.DataFrame, col_link: str
) -> pd.DataFrame:
  """Calcula métricas estáticas de competencia y sustitución sobre las presentaciones comercializadas."""
  pres = pres_todas[pres_todas["comercializado"]].copy()
  pres["dcp_id"] = pres["dcp_id"].astype("string").fillna("DESCONOCIDO")
  pres["vtm_id"] = pres["vtm_id"].astype("string").fillna("DESCONOCIDO")

  pres["n_alt_dcp"] = (
      pres.groupby("dcp_id")[col_link].transform("count").fillna(0)
  )
  pres["n_alt_vtm"] = (
      pres.groupby("vtm_id")[col_link].transform("count") - 1
  ).fillna(0)
  pres["n_labs_vtm"] = (
      pres.groupby("vtm_id")["laboratorio"].transform("nunique").fillna(1)
  )

  if "no_sustituible" in pres.columns:
    pres["no_sustituible"] = (
        pres["no_sustituible"].fillna(False).astype(bool).astype(int)
    )
  elif "nosustituible" in pres.columns:
    pres["no_sustituible"] = (
        pres["nosustituible"].fillna(False).astype(bool).astype(int)
    )
  else:
    pres["no_sustituible"] = (pres["nosustituible_id"] != 0).astype(int)

  return pres


def filas_corte(
    t: pd.Timestamp,
    pres: pd.DataFrame,
    pres_todas: pd.DataFrame,
    inc: pd.DataFrame,
    col_link: str,
    horizonte: int = HORIZONTE,
) -> pd.DataFrame:
  """Genera las observaciones y etiqueta objetivo para una fecha de corte específica."""
  col_inc = (
      col_link
      if col_link in inc.columns
      else ("cn" if "cn" in inc.columns else "nregistro")
  )

  activas = inc[
      (inc.fecha_inicio <= t) & (inc.fecha_fin.isna() | (inc.fecha_fin > t))
  ]
  nuevas = inc[
      (inc.fecha_inicio > t)
      & (inc.fecha_inicio <= t + pd.Timedelta(days=horizonte))
  ]
  previas = inc[
      (inc.fecha_inicio <= t) & (inc.fecha_inicio > t - pd.Timedelta(days=90))
  ]

  df = pres[~pres[col_link].isin(activas[col_inc])].copy()
  df["fecha_corte"] = t
  df["y"] = df[col_link].isin(nuevas[col_inc]).astype(int)

  info = pres_todas[
      [col_link, "laboratorio", "vtm_id", "dcp_id"]
  ].drop_duplicates(subset=[col_link])
  prev = previas.merge(info, left_on=col_inc, right_on=col_link, how="inner")
  act = activas.merge(info, left_on=col_inc, right_on=col_link, how="inner")

  df["inc_lab_90d"] = df.laboratorio.map(prev.laboratorio.value_counts()).fillna(
      0
  )
  df["inc_vtm_90d"] = df.vtm_id.map(prev.vtm_id.value_counts()).fillna(0)
  df["activas_vtm_t"] = df.vtm_id.map(act.vtm_id.value_counts()).fillna(0)
  df["activas_dcp_t"] = df.dcp_id.map(act.dcp_id.value_counts()).fillna(0)
  df["antiguedad_anios"] = (t - df.fecha_autorizacion).dt.days / 365.25

  for c in CONTEOS:
    df[c] = np.log1p(df[c].fillna(0))

  df[BINARIAS] = df[BINARIAS].fillna(False).astype(int)
  df["antiguedad_anios"] = (
      df["antiguedad_anios"].fillna(df["antiguedad_anios"].median()).fillna(0)
  )
  return df


def construir_dataset(
    pres: pd.DataFrame,
    pres_todas: pd.DataFrame,
    inc: pd.DataFrame,
    col_link: str,
    cortes: pd.DatetimeIndex,
    horizonte: int = HORIZONTE,
) -> pd.DataFrame:
  """Construye y concatena la matriz de datos completa acumulando todas las fechas de corte."""
  return pd.concat(
      [filas_corte(t, pres, pres_todas, inc, col_link, horizonte) for t in cortes],
      ignore_index=True,
  )


def hacer_split_temporal(
    dataset: pd.DataFrame,
    cortes: pd.DatetimeIndex,
    horizonte: int = HORIZONTE,
    semanas_test: int = SEMANAS_TEST,
):
  """Separa el dataset en train y test manteniendo una ventana de separación de 30 días."""
  inicio_test = cortes[-semanas_test]
  limite_train = inicio_test - pd.Timedelta(days=horizonte)

  train = dataset[dataset.fecha_corte <= limite_train]
  test = dataset[dataset.fecha_corte >= inicio_test]
  return train, test


def crear_pipeline_modelo():
  """Instancia el pipeline baseline con imputador de nulos, escalado estándar y regresión logística balanceada."""
  return make_pipeline(
      SimpleImputer(strategy="median"),
      StandardScaler(),
      LogisticRegression(class_weight="balanced", max_iter=1000),
  )


def crear_pipeline_xgboost(train_y: pd.Series):
  """Instancia el pipeline de XGBoost ajustado al desbalanceo de clases en train."""
  n_pos = int((train_y == 1).sum())
  n_neg = int((train_y == 0).sum())
  scale_pos_weight = (n_neg / n_pos) if n_pos > 0 else 1.0

  return make_pipeline(
      SimpleImputer(strategy="median"),
      XGBClassifier(
          n_estimators=200,
          max_depth=4,
          learning_rate=0.05,
          subsample=0.8,
          colsample_bytree=0.8,
          scale_pos_weight=scale_pos_weight,
          eval_metric="logloss",
          random_state=42,
          n_jobs=-1,
      ),
  )


def evaluar_modelo(modelo, train: pd.DataFrame, test: pd.DataFrame):
  """Entrena en train, compara contra la tasa ingenua por principio activo y computa la precisión top 100."""
  modelo.fit(train[FEATURES], train.y)
  p_modelo = modelo.predict_proba(test[FEATURES])[:, 1]

  tasa = train.groupby("vtm_id").y.mean()
  p_ingenua = test.vtm_id.map(tasa).fillna(train.y.mean())

  pr_auc_ingenua = average_precision_score(test.y, p_ingenua)
  pr_auc_modelo = average_precision_score(test.y, p_modelo)

  test_eval = test.assign(p=p_modelo)
  top100 = (
      test_eval.sort_values("p", ascending=False)
      .groupby("fecha_corte")
      .head(100)
  )
  precision_top100 = top100.y.mean()

  print("\n--- Resultados de Evaluación (Baseline: Regresión Logística) ---")
  print(f"Prevalencia test: {test.y.mean():.4f}")
  print(f"PR-AUC Tasa ingenua: {pr_auc_ingenua:.4f}")
  print(f"PR-AUC Regresión Logística: {pr_auc_modelo:.4f}")
  print(f"Precisión Top 100: {precision_top100:.3f}")

  try:
    nombres_features = modelo.named_steps["simpleimputer"].get_feature_names_out(
        FEATURES
    )
  except Exception:
    nombres_features = FEATURES

  print("\n--- Coeficientes ---")
  print(pd.Series(modelo[-1].coef_[0], index=nombres_features).sort_values())

  return {
      "pr_auc_ingenua": float(pr_auc_ingenua),
      "pr_auc_modelo": float(pr_auc_modelo),
      "precision_top100": float(precision_top100),
  }


def evaluar_comparativa_y_guardar_txt(
    train: pd.DataFrame,
    test: pd.DataFrame,
    metricas_lr: dict,
    artefactos: Artefactos,
    cortes: pd.DatetimeIndex,
    fin_datos: pd.Timestamp,
  ) -> dict:
  """Evalúa XGBoost frente a Regresión Logística y exporta el resumen a models/metricas_comparativa_<sello>.txt."""
  ruta_txt = artefactos.metricas
  os.makedirs(os.path.dirname(ruta_txt), exist_ok=True)
  hash_snapshot = obtener_commit_datos()

  modelo_xgb = crear_pipeline_xgboost(train.y)
  modelo_xgb.fit(train[FEATURES], train.y)
  p_xgb = modelo_xgb.predict_proba(test[FEATURES])[:, 1]
  pr_auc_xgb = float(average_precision_score(test.y, p_xgb))
  
  commit_codigo = obtener_commit_codigo()

  top100_xgb = (
      test.assign(p=p_xgb)
      .sort_values("p", ascending=False)
      .groupby("fecha_corte")
      .head(100)
  )
  prec_top100_xgb = float(top100_xgb.y.mean())

  metricas_xgb = {
      "pr_auc_ingenua": metricas_lr["pr_auc_ingenua"],
      "pr_auc_modelo": pr_auc_xgb,
      "precision_top100": prec_top100_xgb,
      "filas_train": len(train),
      "filas_test": len(test),
      "prevalencia_test": float(test.y.mean()),
      "ultimo_snapshot": str(fin_datos.date()),
      "n_cortes": len(cortes),
      "snapshot_commit": hash_snapshot,
      "codigo_commit": commit_codigo,
  }

  # Importancias de variables en XGBoost
  importancias = pd.Series(
      modelo_xgb[-1].feature_importances_, index=FEATURES
  ).sort_values(ascending=False)

  lineas = [
      "========================================================",
      "  EVALUACIÓN COMPARATIVA DE MODELOS - FARMAPREDICT",
      "========================================================",
      f"Fecha ejecución  : {artefactos.entrenado_en}",
      f"Versión modelo   : {artefactos.version}",
      f"Commit datos     : {hash_snapshot}",
      f"Commit código    : {commit_codigo}",
      f"Horizonte (días) : {HORIZONTE}",
      f"Último snapshot  : {fin_datos.date()}",
      f"Cortes           : {len(cortes)} ({cortes[0].date()} → {cortes[-1].date()})",
      f"Inicio test      : {cortes[-SEMANAS_TEST].date()}",      
      f"Filas train      : {len(train)} | Filas test: {len(test)}",
      f"Prevalencia test : {test.y.mean():.4f}",
      f"PR-AUC Ingenua   : {metricas_lr['pr_auc_ingenua']:.4f}",
      "--------------------------------------------------------",
      "1) Referencia: regresión logística (no se sirve)",
      f"   - PR-AUC      : {metricas_lr['pr_auc_modelo']:.4f}",
      f"   - Prec@100    : {metricas_lr['precision_top100']:.4f}",
      "--------------------------------------------------------",
      "2) Servido: xgboost_v0",
      f"   - PR-AUC      : {pr_auc_xgb:.4f}",
      f"   - Prec@100    : {prec_top100_xgb:.4f}",
      "--------------------------------------------------------",
      "Top 5 Features más importantes (XGBoost):",
  ]
  for feat, imp in importancias.head(5).items():
    lineas.append(f"   - {feat:<18}: {imp:.4f}")
  lineas.append("========================================================")

  contenido_txt = "\n".join(lineas) + "\n"
  with open(ruta_txt, "w", encoding="utf-8") as f:
    f.write(contenido_txt)

  print(f"\n{contenido_txt}")
  print(f"Reporte de métricas guardado en: {ruta_txt}")

  return {
      "snapshot_commit": hash_snapshot,
      "regresion_logistica_v0": metricas_lr,
      "xgboost_v0": metricas_xgb,
  }


def exportar_artefactos(
    modelo,
    dataset: pd.DataFrame,
    pres: pd.DataFrame,
    pres_todas: pd.DataFrame,
    inc: pd.DataFrame,
    col_link: str,
    artefactos: Artefactos,
    fecha_calculo: pd.Timestamp | None = None,
    metricas: dict | None = None,
    snapshot_commit: str | None = None,
):
  """Reentrena con el 100% de los datos y guarda el CSV de puntuaciones y el .joblib, con el sello en el nombre."""
  fecha_calc = (
      pd.Timestamp(fecha_calculo)
      if fecha_calculo is not None
      else pd.Timestamp.now().normalize()
  )
  ruta_csv_final = artefactos.riesgo
  ruta_modelo_final = artefactos.modelo

  os.makedirs(os.path.dirname(ruta_csv_final), exist_ok=True)
  os.makedirs(os.path.dirname(ruta_modelo_final), exist_ok=True)

  modelo.fit(dataset[FEATURES], dataset.y)

  actual = filas_corte(fecha_calc, pres, pres_todas, inc, col_link)
  actual["riesgo"] = modelo.predict_proba(actual[FEATURES])[:, 1]

  p95, p80 = actual.riesgo.quantile([0.95, 0.80])
  actual["nivel"] = np.select(
      [actual.riesgo >= p95, actual.riesgo >= p80], ["alto", "medio"], "bajo"
  )

  salida = (
      actual[[col_link, "riesgo", "nivel"]]
      .rename(columns={col_link: "cn"})
      .assign(
          horizonte_dias=HORIZONTE,
          modelo=artefactos.version,
          fecha_calculo=fecha_calc.date(),
      )
  )

  salida.round({"riesgo": 4}).to_csv(ruta_csv_final, sep=";", index=False)

  paquete = {
      "version": artefactos.version,
      "entrenado_en": artefactos.entrenado_en,
      "fecha_calculo": str(fecha_calc.date()),
      "snapshot_commit": snapshot_commit or obtener_commit_datos(),
      "horizonte_dias": HORIZONTE,
      "features": list(FEATURES),
      "metricas": metricas or {},
      "modelo": modelo,
  }
  joblib.dump(paquete, ruta_modelo_final)
  print(
      "\n¡Artefactos guardados exitosamente en:\n"
      f" - {ruta_csv_final}\n - {ruta_modelo_final}"
  )


def ejecutar_pipeline_completo():
  """Orquesta la ejecución secuencial completa del baseline y su comparativa con XGBoost."""

  artefactos = nuevos()  # un único sello para el .joblib, las métricas y el CSV de esta ejecución
  print(f"Entrenamiento {artefactos.version}")

  inc, pres_todas = cargar_datos()
  col_link = detectar_columna_link(pres_todas, inc)
  print(f"Columna de enlace identificada: '{col_link}'")

  fin_datos = fecha_ultimo_snapshot()
  cortes = calcular_cortes(fin_datos)
  print(
      f"Último snapshot: {fin_datos.date()} | {len(cortes)} cortes"
      f" ({cortes[0].date()} → {cortes[-1].date()})"
  )

  pres = calcular_features_estaticas(pres_todas, col_link)
  dataset = construir_dataset(pres, pres_todas, inc, col_link, cortes)
  print(
      f"Dataset generado: {len(dataset)} filas | Prevalencia:"
      f" {dataset.y.mean():.4f}"
  )

  train, test = hacer_split_temporal(dataset, cortes)
  # La regresión logística solo se entrena como referencia en la comparativa.
  metricas_lr = evaluar_modelo(crear_pipeline_modelo(), train, test)

  comparativa = evaluar_comparativa_y_guardar_txt(
      train, test, metricas_lr, artefactos, cortes=cortes, fin_datos=fin_datos
  )

  # Modelo servido: XGBoost nuevo, con scale_pos_weight calculado sobre el dataset
  # completo, que es con el que exportar_artefactos lo reentrena.
  exportar_artefactos(
      crear_pipeline_xgboost(dataset.y),
      dataset,
      pres,
      pres_todas,
      inc,
      col_link,
      artefactos,
      fecha_calculo=fin_datos,
      metricas=comparativa["xgboost_v0"],
      snapshot_commit=comparativa["snapshot_commit"],
  )


if __name__ == "__main__":
  ejecutar_pipeline_completo()