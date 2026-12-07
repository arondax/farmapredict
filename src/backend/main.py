"""Punto de entrada de la API. -> python -m uvicorn src.backend.main:app --reload"""
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request

from src.backend import datos, servicios
from src.backend.rutas import router
from src.registro import configurar_logging

configurar_logging()
logger = logging.getLogger(__name__)



@asynccontextmanager
async def lifespan(app: FastAPI):
  datos.cargar_presentaciones()
  datos.cargar_problemas_activos()
  datos.indice_por_dcp()
  datos.cargar_vias()
  datos.cargar_riesgo()
  datos.info_modelo()
  datos.fechas_datos()
  servicios.precargar()
  riesgo = datos.cargar_riesgo()
  logger.info("API lista: %d presentaciones | modelo %s | %d predicciones",
              len(datos.cargar_presentaciones()), datos.info_modelo()["version"],
              len(riesgo) if riesgo else 0)
  if riesgo is None:
    logger.warning("Sin predicciones cargadas: /medicamentos/{cn}/riesgo devolverá 503")
  yield

app = FastAPI(
    title="FarmaPredict API",
    version="0.3.0",
    description="Riesgo de desabastecimiento y sustitutos de medicamentos (datos de AEMPS CIMA).",
    lifespan=lifespan,
)
@app.middleware("http")
async def registrar_peticion(request: Request, call_next):
  inicio = time.perf_counter()
  try:
    respuesta = await call_next(request)
  except Exception:
    logger.exception("%s %s -> error no controlado", request.method, request.url.path)
    raise
  ms = (time.perf_counter() - inicio) * 1000
  if respuesta.status_code >= 500:
    nivel = logging.ERROR
  elif request.url.path == "/health":
    nivel = logging.DEBUG  # el healthcheck de Docker y el front lo llaman constantemente
  else:
    nivel = logging.INFO
  logger.log(nivel, "%s %s -> %d (%.1f ms)",
             request.method, request.url.path, respuesta.status_code, ms)
  return respuesta


app.include_router(router)