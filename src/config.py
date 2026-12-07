#Clase para HARDCODEAR las rutas de los archivos
from dotenv import load_dotenv
import os

# URL base de la API pública de CIMA (AEMPS). No requiere API key.
# Se deja hardcodeada porque no es un secreto y es igual en todos los entornos.
# TODO: si se necesita sobrescribir (p. ej. mock server en tests o cambio de
# versión de la API), pasar a configuración híbrida:
#   CIMA_BASE_URL = os.getenv("CIMA_BASE_URL", "https://cima.aemps.es/cima/rest")
# y añadir `# CIMA_BASE_URL=...` comentada en .env.example.

load_dotenv()  # lee .env si existe; las variables ya definidas (p. ej. en GitHub Actions) tienen prioridad

#RUTAS
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

DATA_DIR = os.path.join(BASE_DIR, "data")

DATA_RAW_DIR = os.getenv("FARMAPREDICT_RAW_DIR", os.path.join(DATA_DIR, "raw"))
CIMA_BASE_URL = "https://cima.aemps.es/cima/rest"
DATA_PROCESSED_DIR = os.path.join(DATA_DIR, "processed")
DATA_CLEANED_DIR = os.path.join(DATA_DIR, "cleaned")
LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO").upper()

#INFO EXTRA

# Base de datos SQLite (capa de servicio). Artefacto derivado: no se versiona.
DB_PATH = os.path.join(BASE_DIR, os.getenv("FARMAPREDICT_DB", os.path.join("data", "farmapredict.db")))

# Artefactos de entrenamiento (.joblib y métricas), versionados en git
MODELS_DIR = os.path.join(BASE_DIR, "models")