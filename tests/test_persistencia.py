"""Tests de la capa SQLite con una base de datos temporal."""
from contextlib import closing
from datetime import date
import sqlite3

import pytest

from src import persistencia as db


@pytest.fixture
def conn(tmp_path):
    with closing(db.conectar(tmp_path / "test.db")) as c:
        db.inicializar(c)
        yield c


def _pres(cn, nombre="X", comerc=True):
    return {"cn": cn, "nregistro": "1", "nombre": nombre, "laboratorio": "Lab",
            "comercializado": comerc, "dcp_id": "5", "dcp_nombre": "D", "principio_activo": "pa"}


def _inc(cn, inicio, activa=True):
    return {"cn": cn, "fecha_inicio": inicio, "fecha_fin": None, "tipo": 4, "activa": activa,
            "origen": "snapshots", "fin_por_desaparicion": False}


def test_inicializar_es_idempotente(conn):
    db.inicializar(conn)
    assert conn.execute("PRAGMA user_version").fetchone()[0] == db.VERSION_ESQUEMA


def test_carga_ok_registra_y_guarda(conn):
    with db.registrar_carga(conn, "presentaciones", "/x/presentaciones_20261205_080000.json",
                            date(2026, 12, 5)) as carga:
        db.guardar_catalogo(conn, carga, [_pres("1"), _pres("2")])

    fila = conn.execute("SELECT * FROM cargas").fetchone()
    assert (fila["estado"], fila["n_registros"], fila["fecha_datos"]) == ("ok", 2, "2026-12-05")
    assert fila["fichero_origen"] == "presentaciones_20261205_080000.json"
    assert conn.execute("SELECT COUNT(*) FROM presentaciones").fetchone()[0] == 2


def test_carga_que_falla_no_toca_los_datos_previos(conn):
    with db.registrar_carga(conn, "presentaciones") as carga:
        db.guardar_catalogo(conn, carga, [_pres("1")])

    with pytest.raises(RuntimeError):
        with db.registrar_carga(conn, "presentaciones") as carga:
            db.guardar_catalogo(conn, carga, [_pres("2"), _pres("3")])
            raise RuntimeError("fallo a mitad")

    assert [r["cn"] for r in conn.execute("SELECT cn FROM presentaciones")] == ["1"]
    error = conn.execute("SELECT estado, mensaje FROM cargas WHERE id = 2").fetchone()
    assert error["estado"] == "error" and "fallo a mitad" in error["mensaje"]


def test_catalogo_cn_duplicado_gana_el_ultimo(conn):
    with db.registrar_carga(conn, "presentaciones") as carga:
        db.guardar_catalogo(conn, carga, [_pres("1", "viejo"), _pres("1", "nuevo")])

    assert conn.execute("SELECT nombre FROM presentaciones").fetchone()[0] == "nuevo"
    assert "1 CN duplicados" in conn.execute("SELECT mensaje FROM cargas").fetchone()[0]


def test_incidencias_convierte_fechas_y_booleanos(conn):
    with db.registrar_carga(conn, "incidencias") as carga:
        db.guardar_incidencias(conn, carga, [_inc("1", date(2026, 11, 4))])

    fila = conn.execute("SELECT fecha_inicio, activa FROM incidencias").fetchone()
    assert tuple(fila) == ("2026-11-04", 1)


def test_incidencias_clave_duplicada_falla(conn):
    with pytest.raises(sqlite3.IntegrityError):
        with db.registrar_carga(conn, "incidencias") as carga:
            db.guardar_incidencias(conn, carga, [_inc("1", date(2026, 11, 4))] * 2)
    assert conn.execute("SELECT COUNT(*) FROM incidencias").fetchone()[0] == 0


PAQUETE = {"version": "rl_v0+abc123", "entrenado_en": "2026-12-05T10:00:00+00:00",
           "horizonte_dias": 30, "features": ["a", "b"], "metricas": {"pr_auc": 0.12}}


def test_modelo_mismo_entrenamiento_no_duplica_y_otro_falla(conn):
    db.guardar_modelo(conn, PAQUETE)
    db.guardar_modelo(conn, PAQUETE)
    assert conn.execute("SELECT COUNT(*) FROM modelos").fetchone()[0] == 1

    with pytest.raises(ValueError):
        db.guardar_modelo(conn, {**PAQUETE, "entrenado_en": "2026-12-06T10:00:00+00:00"})


def test_predicciones_exigen_modelo_registrado(conn):
    fila = {"cn": "1", "riesgo": 0.3, "nivel": "medio", "horizonte_dias": 30,
            "fecha_calculo": date(2026, 12, 5)}
    with pytest.raises(sqlite3.IntegrityError):
        with db.registrar_carga(conn, "predicciones") as carga:
            db.guardar_predicciones(conn, carga, "no_existe", [fila])

    with db.registrar_carga(conn, "predicciones") as carga:
        db.guardar_modelo(conn, PAQUETE)
        db.guardar_predicciones(conn, carga, PAQUETE["version"], [fila, fila])
    assert conn.execute("SELECT COUNT(*) FROM predicciones").fetchone()[0] == 1


def test_solo_lectura(tmp_path, conn):
    with pytest.raises(FileNotFoundError):
        db.conectar(tmp_path / "no_existe.db", solo_lectura=True)

    with closing(db.conectar(tmp_path / "test.db", solo_lectura=True)) as ro:
        with pytest.raises(sqlite3.OperationalError):
            ro.execute("DELETE FROM cargas")