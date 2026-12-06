#!/bin/sh
# Rellena la BD SQLite del volumen: pasos 3 y 4 de "Cómo ejecutarlo" del README.
# Si la BD ya tiene catálogo no hace nada, salvo con FORZAR_CARGA=1 (make datos).
set -eu

if [ ! -d "$FARMAPREDICT_RAW_DIR/cima" ]; then
    echo "ERROR: no hay snapshots en $FARMAPREDICT_RAW_DIR/cima." >&2
    echo "Crea el worktree de datos desde la raíz del repo (lo hace make up):" >&2
    echo "  git fetch origin --tags && git worktree add ../farmapredict-snapshots datos-v1.0" >&2
    exit 1
fi

hay_catalogo() {
    python - <<'EOF'
import sqlite3, sys
from src import config
try:
    con = sqlite3.connect(f"file:{config.DB_PATH}?mode=ro", uri=True)
    n = con.execute("SELECT COUNT(*) FROM presentaciones").fetchone()[0]
except sqlite3.Error:
    sys.exit(1)
sys.exit(0 if n else 1)
EOF
}

if [ "${FORZAR_CARGA:-0}" != "1" ] && hay_catalogo; then
    echo "La BD ya tiene catálogo: no se recarga (make datos para forzarlo)."
else
    echo "== Paso 3: datos limpios y catálogo"
    python -m src.persistencia
    python -m src.main
    python -m src.construir_incidencias
    python -m src.cargar_catalogo
fi

echo "== Paso 3: datos limpios y catálogo"
python -m src.persistencia
python -m src.main
python -m src.construir_incidencias
python -m src.cargar_catalogo

echo "== Paso 4: predicciones"
# Solo se cargan si están los artefactos del último entrenamiento (.joblib y CSV de riesgo).
# Sin ellos la API funciona igual, pero /medicamentos/{cn}/riesgo devuelve 503.
if python - <<'EOF'
import os, sys
from src.api.artefactos import ultimos
try:
    a = ultimos()
except FileNotFoundError:
    sys.exit(1)
sys.exit(0 if os.path.exists(a.riesgo) else 1)
EOF
then
    python -m src.cargar_predicciones
else
    echo "AVISO: no hay artefactos de entrenamiento completos; la BD queda sin predicciones."
fi

echo "== BD lista"