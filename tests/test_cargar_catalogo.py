"""Carga del catálogo desde snapshots de ejemplo y lectura desde datos.py."""
import json

import pytest

from src import config
from src.backend import datos
from src.cargar_catalogo import cargar

PRESENTACIONES = [
    {"cn": 917070, "nregistro": 59377, "nombre": "BECLOFORTE 250", "labtitular": "GSK",
     "comerc": True, "dcp": {"id": 770276003, "nombre": "Beclometasona 250"},
     "vtm": {"nombre": "beclometasona"}},
    {"cn": 100001, "nregistro": 30001, "nombre": "IBUPROFENO A", "labtitular": "Lab A",
     "comerc": False, "dcp": {"id": 5, "nombre": "Ibuprofeno 600 mg"}},
    {"cn": 100001, "nregistro": 30001, "nombre": "IBUPROFENO A (repetido)", "labtitular": "Lab A",
     "comerc": True, "dcp": {"id": 5, "nombre": "Ibuprofeno 600 mg"}},
    {"nombre": "sin cn: se descarta"},
]

MEDICAMENTOS = [
    {"nregistro": "59377", "viasAdministracion": [{"id": 1, "nombre": "VÍA INHALATORIA"}]},
    {"nregistro": "30001", "viasAdministracion": [{"nombre": "VÍA ORAL"}, {"nombre": "VÍA ORAL"}]},
    {"nregistro": "99999", "viasAdministracion": None},
]


def _escribir(carpeta, nombre, datos_json):
    ruta = carpeta / nombre
    ruta.write_text(json.dumps(datos_json), encoding="utf-8")
    return str(ruta)


@pytest.fixture
def bd(tmp_path, monkeypatch):
    ruta_db = tmp_path / "test.db"
    monkeypatch.setattr(config, "DB_PATH", str(ruta_db))
    cargar(
        _escribir(tmp_path, "presentaciones_20261205_080000.json", PRESENTACIONES),
        _escribir(tmp_path, "medicamentos-todos_20261204_080000.json", MEDICAMENTOS),
    )
    datos.recargar()
    yield ruta_db
    datos.recargar()


def test_presentaciones_misma_forma_que_antes(bd):
    pres = datos.cargar_presentaciones()
    assert set(pres) == {"917070", "100001"}
    assert pres["917070"] == {
        "cn": "917070", "nregistro": "59377", "nombre": "BECLOFORTE 250", "laboratorio": "GSK",
        "comercializado": True, "dcp_id": "770276003", "dcp_nombre": "Beclometasona 250",
        "principio_activo": "beclometasona",
    }
    assert pres["100001"]["comercializado"] is True  # gana el último duplicado
    assert pres["100001"]["principio_activo"] is None


def test_vias(bd):
    assert datos.cargar_vias() == {
        "59377": frozenset({"VÍA INHALATORIA"}),
        "30001": frozenset({"VÍA ORAL"}),
    }


def test_indice_por_dcp(bd):
    assert datos.indice_por_dcp() == {"770276003": ["917070"], "5": ["100001"]}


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