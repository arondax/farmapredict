"""Catálogo: del raw al CSV limpio (transformaciones + limpieza), a SQLite y a datos.py."""
from datetime import datetime

import pytest

from src import config
from src.api.limpieza_medicamentos import limpiar_medicamentos
from src.api.transformaciones import extraer_medicamentos, extraer_presentaciones
from src.backend import datos
from src.cargar_catalogo import cargar

DCP_GRANDE = 9007199254740993  # 2**53 + 1: como float se convertiría en ...992

PRESENTACIONES = [
    {"cn": 917070, "nregistro": "59377", "nombre": "BECLOFORTE  250\n", "labtitular": "GSK",
     "comerc": True, "dcp": {"id": 770276003, "nombre": "Beclometasona 250"},
     "vtm": {"nombre": "beclometasona"}},
    {"cn": 100001, "nregistro": "30001", "nombre": "IBUPROFENO A", "labtitular": "Lab A",
     "comerc": False, "dcp": {"id": DCP_GRANDE, "nombre": "Ibuprofeno 600 mg"}},
    {"cn": 100002, "nregistro": "30002", "nombre": "SIN DCP", "labtitular": "Lab B", "comerc": True},
]

MEDICAMENTOS = [
    {"nregistro": "59377", "viasAdministracion": [{"nombre": "VÍA INHALATORIA"}]},
    {"nregistro": "30001", "viasAdministracion": [{"nombre": "VÍA ORAL"}, {"nombre": "VÍA RECTAL"}]},
]


@pytest.fixture
def bd(tmp_path, monkeypatch):
    """Genera presentaciones.csv como src.main y lo carga en una BD temporal."""
    df = extraer_presentaciones(PRESENTACIONES, df_medicamentos=extraer_medicamentos(MEDICAMENTOS))
    df = limpiar_medicamentos(df, datetime(2026, 11, 5, 17, 35, 24))
    ruta_csv = tmp_path / "presentaciones.csv"
    df.to_csv(ruta_csv, sep=";", index=False)

    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    cargar(str(ruta_csv))
    datos.recargar()
    yield
    datos.recargar()


def test_presentaciones_misma_forma_que_antes(bd):
    pres = datos.cargar_presentaciones()
    assert set(pres) == {"917070", "100001", "100002"}
    assert pres["917070"] == {
        "cn": "917070", "nregistro": "59377", "nombre": "BECLOFORTE 250", "laboratorio": "GSK",
        "comercializado": True, "dcp_id": "770276003", "dcp_nombre": "Beclometasona 250",
        "principio_activo": "beclometasona",
    }
    assert pres["100001"]["comercializado"] is False
    assert pres["100002"]["dcp_id"] is None and pres["100002"]["principio_activo"] is None


def test_dcp_id_sin_float_ni_perdida_de_precision(bd):
    assert datos.cargar_presentaciones()["100001"]["dcp_id"] == str(DCP_GRANDE)


def test_vias(bd):
    assert datos.cargar_vias() == {
        "59377": frozenset({"VÍA INHALATORIA"}),
        "30001": frozenset({"VÍA ORAL", "VÍA RECTAL"}),
    }


def test_indice_por_dcp(bd):
    assert datos.indice_por_dcp() == {"770276003": ["917070"], str(DCP_GRANDE): ["100001"]}


def test_fecha_datos_es_el_dia_del_snapshot(bd):
    assert datos.fechas_datos()["presentaciones"] == "2026-11-05"


def test_csv_antiguo_sin_dcp_avisa(tmp_path):
    ruta = tmp_path / "presentaciones.csv"
    ruta.write_text("cn;nregistro\n1;2\n", encoding="utf-8")
    with pytest.raises(ValueError, match="dcp_id"):
        cargar(str(ruta), str(tmp_path / "x.db"))


def test_catalogo_vacio_avisa(tmp_path, monkeypatch):
    from contextlib import closing
    from src.persistencia import conectar, inicializar

    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "vacia.db"))
    with closing(conectar()) as conn:
        inicializar(conn)
    datos.recargar()
    with pytest.raises(RuntimeError, match="cargar_catalogo"):
        datos.cargar_presentaciones()
    datos.recargar()