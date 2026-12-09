"""
Persistencia en SQLite: catálogo, incidencias, modelos, predicciones y registro de cargas.

Uso típico desde un paso del pipeline:

    with closing(conectar()) as conn:
        with registrar_carga(conn, "incidencias", fichero, fecha) as carga:
            guardar_incidencias(conn, carga, filas)

Las funciones guardar_* NO hacen commit: lo hace registrar_carga al salir, junto con
el estado 'ok'. Si algo falla, se deshacen los datos y la carga queda en 'error'.

python -m src.persistencia  -> crea la base de datos vacía (idempotente)
"""

from collections.abc import Iterable, Iterator
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import logging

from src.registro import configurar_logging
from src import config

logger = logging.getLogger(__name__)

VERSION_ESQUEMA = 1

ESQUEMA = """
CREATE TABLE IF NOT EXISTS cargas (
    id              INTEGER PRIMARY KEY,
    fuente          TEXT NOT NULL,
    fichero_origen  TEXT,
    fecha_datos     TEXT,
    iniciada_en     TEXT NOT NULL,
    terminada_en    TEXT,
    n_registros     INTEGER,
    estado          TEXT NOT NULL CHECK (estado IN ('en_curso', 'ok', 'error')),
    mensaje         TEXT
);

CREATE TABLE IF NOT EXISTS presentaciones (
    cn               TEXT PRIMARY KEY,
    nregistro        TEXT,
    nombre           TEXT,
    laboratorio      TEXT,
    comercializado   INTEGER NOT NULL CHECK (comercializado IN (0, 1)),
    dcp_id           TEXT,
    dcp_nombre       TEXT,
    principio_activo TEXT,
    carga_id         INTEGER NOT NULL REFERENCES cargas(id)
);
CREATE INDEX IF NOT EXISTS ix_presentaciones_dcp ON presentaciones(dcp_id);

CREATE TABLE IF NOT EXISTS vias_medicamento (
    nregistro TEXT NOT NULL,
    via       TEXT NOT NULL,
    carga_id  INTEGER NOT NULL REFERENCES cargas(id),
    PRIMARY KEY (nregistro, via)
);

-- Sin FK a presentaciones: hay CN con incidencias que ya no están en el catálogo
CREATE TABLE IF NOT EXISTS incidencias (
    cn                   TEXT NOT NULL,
    fecha_inicio         TEXT NOT NULL,
    fecha_fin            TEXT,
    tipo                 INTEGER,
    activa               INTEGER NOT NULL CHECK (activa IN (0, 1)),
    origen               TEXT NOT NULL CHECK (origen IN ('snapshots', 'backfill', 'ambos')),
    fin_por_desaparicion INTEGER NOT NULL CHECK (fin_por_desaparicion IN (0, 1)),
    fecha_fin_prevista   TEXT,
    observaciones        TEXT,
    carga_id             INTEGER NOT NULL REFERENCES cargas(id),
    PRIMARY KEY (cn, fecha_inicio)
);
CREATE INDEX IF NOT EXISTS ix_incidencias_activa ON incidencias(activa);

CREATE TABLE IF NOT EXISTS modelos (
    version         TEXT PRIMARY KEY,
    entrenado_en    TEXT NOT NULL,
    horizonte_dias  INTEGER NOT NULL,
    features        TEXT NOT NULL,
    metricas        TEXT,
    snapshot_commit TEXT,
    ruta_artefacto  TEXT
);

CREATE TABLE IF NOT EXISTS predicciones (
    cn             TEXT NOT NULL,
    modelo_version TEXT NOT NULL REFERENCES modelos(version),
    fecha_calculo  TEXT NOT NULL,
    riesgo         REAL NOT NULL CHECK (riesgo BETWEEN 0 AND 1),
    nivel          TEXT NOT NULL CHECK (nivel IN ('bajo', 'medio', 'alto')),
    horizonte_dias INTEGER NOT NULL,
    carga_id       INTEGER NOT NULL REFERENCES cargas(id),
    PRIMARY KEY (cn, modelo_version, fecha_calculo)
);
"""


# --- Utilidades ---


def _ahora_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _iso(valor: date | str | None) -> str | None:
    """date/datetime -> 'YYYY-MM-DD'. Explícito: el adaptador de fechas de sqlite3 está obsoleto."""
    if valor is None or isinstance(valor, str):
        return valor
    if isinstance(valor, datetime):
        valor = valor.date()
    return valor.isoformat()


def _bool(valor) -> int:
    return 1 if valor else 0


# --- Conexión y esquema ---


def conectar(ruta: str | os.PathLike | None = None, solo_lectura: bool = False) -> sqlite3.Connection:
    """
    Abre la base de datos. La ruta se lee de config en cada llamada (no en el import)
    para que los tests puedan apuntar a otra.

    solo_lectura=True es lo que usa el backend: falla si el fichero no existe y
    cualquier escritura lanza sqlite3.OperationalError.
    """
    ruta = Path(ruta or config.DB_PATH)

    if solo_lectura:
        if not ruta.exists():
            raise FileNotFoundError(
                f"No existe la base de datos {ruta}. Ejecuta: python -m src.persistencia"
            )
        conn = sqlite3.connect(f"{ruta.resolve().as_uri()}?mode=ro", uri=True)
    else:
        ruta.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(ruta)

    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")  # va por conexión, no por base de datos
    return conn


def inicializar(conn: sqlite3.Connection) -> None:
    """Crea las tablas si no existen. Idempotente."""
    version = conn.execute("PRAGMA user_version").fetchone()[0]
    if version > VERSION_ESQUEMA:
        raise RuntimeError(
            f"La base de datos tiene esquema v{version} y este código conoce hasta v{VERSION_ESQUEMA}"
        )
    conn.execute("PRAGMA journal_mode = WAL")  # la API puede leer mientras el pipeline escribe
    conn.executescript(ESQUEMA)
    conn.execute(f"PRAGMA user_version = {VERSION_ESQUEMA}")
    conn.commit()


# --- Registro de cargas ---


@dataclass
class Carga:
    id: int
    n_registros: int = 0
    mensaje: str | None = None


@contextmanager
def registrar_carga(
    conn: sqlite3.Connection,
    fuente: str,
    fichero_origen: str | None = None,
    fecha_datos: date | str | None = None,
) -> Iterator[Carga]:
    """
    Registra una carga y hace commit de sus datos de forma atómica.

    - Al entrar: fila 'en_curso' (con commit propio, para que quede constancia aunque el proceso muera).
    - Al salir bien: commit de los datos + estado 'ok' en la misma transacción.
    - Si hay excepción: rollback de los datos, estado 'error' con el mensaje, y se relanza.
    """
    cursor = conn.execute(
        "INSERT INTO cargas (fuente, fichero_origen, fecha_datos, iniciada_en, estado)"
        " VALUES (?, ?, ?, ?, 'en_curso')",
        (fuente, fichero_origen and os.path.basename(fichero_origen), _iso(fecha_datos), _ahora_utc()),
    )
    conn.commit()
    carga = Carga(id=cursor.lastrowid)

    try:
        yield carga
    except BaseException as exc:
        conn.rollback()
        conn.execute(
            "UPDATE cargas SET estado = 'error', terminada_en = ?, mensaje = ? WHERE id = ?",
            (_ahora_utc(), f"{type(exc).__name__}: {exc}", carga.id),
        )
        conn.commit()
        raise
    else:
        conn.execute(
            "UPDATE cargas SET estado = 'ok', terminada_en = ?, n_registros = ?, mensaje = ?"
            " WHERE id = ?",
            (_ahora_utc(), carga.n_registros, carga.mensaje, carga.id),
        )
        conn.commit()


# --- Escritura (sin commit: lo hace registrar_carga) ---


def guardar_catalogo(conn: sqlite3.Connection, carga: Carga, presentaciones: Iterable[dict]) -> int:
    """
    Reemplaza el catálogo entero. Si un CN viene repetido gana el último (mismo
    comportamiento que el dict de datos.py) y se anota cuántos había en la carga.
    """
    por_cn: dict[str, dict] = {}
    total = 0
    for p in presentaciones:
        por_cn[str(p["cn"])] = p
        total += 1

    conn.execute("DELETE FROM presentaciones")
    conn.executemany(
        "INSERT INTO presentaciones (cn, nregistro, nombre, laboratorio, comercializado,"
        " dcp_id, dcp_nombre, principio_activo, carga_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            (
                cn,
                p.get("nregistro"),
                p.get("nombre"),
                p.get("laboratorio"),
                _bool(p.get("comercializado")),
                p.get("dcp_id"),
                p.get("dcp_nombre"),
                p.get("principio_activo"),
                carga.id,
            )
            for cn, p in por_cn.items()
        ),
    )

    duplicados = total - len(por_cn)
    if duplicados:
        carga.mensaje = f"{duplicados} CN duplicados en origen (se conserva el último)"
    carga.n_registros = len(por_cn)
    return carga.n_registros


def guardar_vias(conn: sqlite3.Connection, carga: Carga, vias: Iterable[tuple[str, str]]) -> int:
    """Reemplaza las vías de administración. Recibe pares (nregistro, via); los repetidos se ignoran."""
    pares = {(str(nreg), via) for nreg, via in vias if via}
    conn.execute("DELETE FROM vias_medicamento")
    conn.executemany(
        "INSERT INTO vias_medicamento (nregistro, via, carga_id) VALUES (?, ?, ?)",
        ((nreg, via, carga.id) for nreg, via in pares),
    )
    carga.n_registros = len(pares)
    return carga.n_registros


def guardar_incidencias(conn: sqlite3.Connection, carga: Carga, filas: Iterable[dict]) -> int:
    """Reemplaza la tabla de incidencias con la salida de construir_incidencias()."""
    conn.execute("DELETE FROM incidencias")
    cursor = conn.executemany(
        "INSERT INTO incidencias (cn, fecha_inicio, fecha_fin, tipo, activa, origen,"
        " fin_por_desaparicion, fecha_fin_prevista, observaciones, carga_id)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            (
                str(f["cn"]),
                _iso(f["fecha_inicio"]),
                _iso(f.get("fecha_fin")),
                f.get("tipo"),
                _bool(f["activa"]),
                f["origen"],
                _bool(f.get("fin_por_desaparicion")),
                _iso(f.get("fecha_fin_prevista")),
                f.get("observaciones"),
                carga.id,
            )
            for f in filas
        ),
    )
    carga.n_registros = cursor.rowcount
    return carga.n_registros


def guardar_modelo(conn: sqlite3.Connection, paquete: dict, ruta_artefacto: str | None = None) -> None:
    """
    Registra los metadatos de un modelo (el paquete que se guarda en .joblib).

    Reexportar el mismo entrenamiento no hace nada. Una versión ya registrada con
    otro entrenado_en es un error: serían dos modelos distintos con el mismo nombre.
    """
    version = paquete["version"]
    existente = conn.execute(
        "SELECT entrenado_en FROM modelos WHERE version = ?", (version,)
    ).fetchone()
    if existente is not None:
        if existente["entrenado_en"] == paquete["entrenado_en"]:
            return
        raise ValueError(
            f"La versión '{version}' ya está registrada con otro entrenamiento"
            f" ({existente['entrenado_en']}). Usa un identificador de versión único."
        )

    conn.execute(
        "INSERT INTO modelos (version, entrenado_en, horizonte_dias, features, metricas,"
        " snapshot_commit, ruta_artefacto) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            version,
            paquete["entrenado_en"],
            paquete["horizonte_dias"],
            json.dumps(list(paquete["features"]), ensure_ascii=False),
            json.dumps(paquete.get("metricas") or {}, ensure_ascii=False, default=float),
            paquete.get("snapshot_commit"),
            ruta_artefacto,
        ),
    )


def guardar_predicciones(
    conn: sqlite3.Connection, carga: Carga, version: str, filas: Iterable[dict]
) -> int:
    """
    Añade predicciones (no borra las anteriores). Cada fila: cn, riesgo, nivel,
    horizonte_dias, fecha_calculo. Repetir la misma (cn, versión, fecha) la sobrescribe.
    Desde pandas: guardar_predicciones(conn, carga, version, df.to_dict("records")).
    """
    cursor = conn.executemany(
        "INSERT OR REPLACE INTO predicciones (cn, modelo_version, fecha_calculo, riesgo,"
        " nivel, horizonte_dias, carga_id) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (
            (
                str(f["cn"]),
                version,
                _iso(f["fecha_calculo"]),
                float(f["riesgo"]),
                f["nivel"],
                int(f["horizonte_dias"]),
                carga.id,
            )
            for f in filas
        ),
    )
    carga.n_registros = cursor.rowcount
    return carga.n_registros


def main() -> None:
    with closing(conectar()) as conn:
        inicializar(conn)
    logger.info(f"Base de datos lista en {config.DB_PATH} (esquema v{VERSION_ESQUEMA})")


if __name__ == "__main__":
    configurar_logging()
    main()