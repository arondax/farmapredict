"""Incidencias: campos para el backend (fecha_fin_prevista, observaciones) y lectura desde datos.py."""
from contextlib import closing
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from src import config
from src.api.incidencias import COLUMNAS, construir_incidencias
from src.backend import datos
from src.persistencia import conectar, guardar_incidencias, inicializar, registrar_carga


def _ms(dia: date) -> int:
    """Fecha -> epoch en ms a mediodía de Madrid (como CIMA)."""
    return int(datetime(dia.year, dia.month, dia.day, 12, tzinfo=ZoneInfo("Europe/Madrid")).timestamp() * 1000)


D1, D2, D3 = date(2026, 11, 4), date(2026, 11, 5), date(2026, 11, 6)

SNAPSHOTS = {
    D1: [
        {"cn": 1, "fini": _ms(D1), "ffin": _ms(date(2026, 12, 1)), "tipoProblemaSuministro": 4, "observ": "vieja"},
        {"cn": 2, "fini": _ms(D1), "ffin": _ms(date(2026, 11, 20)), "tipoProblemaSuministro": 3, "observ": "se resuelve"},
    ],
    D2: [
        {"cn": 1, "fini": _ms(D1), "ffin": _ms(date(2026, 12, 15)), "tipoProblemaSuministro": 4, "observ": "nueva"},
    ],
    D3: [
        {"cn": 1, "fini": _ms(D1), "ffin": _ms(date(2026, 12, 20)), "tipoProblemaSuministro": 5, "observ": "ultima"},
    ],
}

BACKFILL = [
    {"cn": "3", "respuesta": {"fini": _ms(date(2026, 1, 1)), "ffin": _ms(date(2026, 2, 1)),
                              "activo": False, "tipoProblemaSuministro": 1, "observ": "resuelto"}},
    {"cn": "4", "respuesta": {}},
]


def _por_cn(filas):
    return {f["cn"]: f for f in filas}


def test_activa_toma_los_datos_del_ultimo_snapshot():
    f = _por_cn(construir_incidencias(SNAPSHOTS, BACKFILL))["1"]
    assert f["activa"] is True
    assert (f["tipo"], f["fecha_fin_prevista"], f["observaciones"]) == (5, date(2026, 12, 20), "ultima")


def test_resuelta_no_tiene_fecha_fin_prevista():
    filas = _por_cn(construir_incidencias(SNAPSHOTS, BACKFILL))
    assert filas["2"]["activa"] is False and filas["2"]["fecha_fin"] == D2
    assert filas["2"]["fecha_fin_prevista"] is None
    assert filas["3"]["fecha_fin_prevista"] is None and filas["3"]["observaciones"] == "resuelto"
    assert "4" not in filas


def test_el_csv_de_entrenamiento_no_cambia():
    assert COLUMNAS == ["cn", "fecha_inicio", "fecha_fin", "tipo", "activa", "origen", "fin_por_desaparicion"]


@pytest.fixture
def bd(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    with closing(conectar()) as conn:
        inicializar(conn)
        with registrar_carga(conn, "incidencias", "psuministro_20261106_080000.json", D3) as carga:
            guardar_incidencias(conn, carga, construir_incidencias(SNAPSHOTS, BACKFILL))
    datos.recargar()
    yield
    datos.recargar()


def test_problemas_activos_misma_forma_que_antes(bd):
    assert datos.cargar_problemas_activos() == {
        "1": {"tipo": 5, "fecha_inicio": "2026-11-04", "fecha_fin_prevista": "2026-12-20",
              "observaciones": "ultima"},
    }


def test_fechas_datos_desde_cargas(bd):
    assert datos.fechas_datos() == {"presentaciones": None, "psuministro": "2026-11-06"}