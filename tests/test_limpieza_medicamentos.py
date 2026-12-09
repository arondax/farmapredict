"""Tests de limpiar_medicamentos con datos de ejemplo (no necesitan snapshots reales)."""
from datetime import datetime

import pandas as pd
import pytest
import logging
from src.api.limpieza_medicamentos import MAPA_COLUMNAS, limpiar_medicamentos

FECHA = datetime(2026, 12, 1, 10, 0, 0)


def _fila(**cambios):
    """Fila válida con todas las columnas de origen de CIMA; se sobrescribe lo que cada test necesite."""
    fila = {col: "x" for col in MAPA_COLUMNAS}
    fila.update(
        cn="100001", nregistro="30001",
        comerc="true", receta="true", generico="false", psum="false",
        fecha_aut="2020-01-01", fecha_rev="2024-01-01",
    )
    fila.update(cambios)
    return fila


def _limpiar(*filas):
    return limpiar_medicamentos(pd.DataFrame(list(filas)), FECHA)


def test_mismo_nregistro_con_cn_distintos_se_conservan():
    """Regresión: antes se deduplicaba por nregistro y se perdían presentaciones."""
    df = _limpiar(_fila(cn="100001"), _fila(cn="100002"))
    assert sorted(df["cn"]) == ["100001", "100002"]


def test_cn_repetido_deja_una_fila():
    df = _limpiar(_fila(), _fila())
    assert len(df) == 1


def test_cn_sin_ceros_y_con_ceros_son_el_mismo():
    df = _limpiar(_fila(cn="12345"), _fila(cn="012345"))
    assert df["cn"].tolist() == ["012345"]


@pytest.mark.parametrize("columna", ["cn", "nregistro"])
def test_fila_sin_clave_se_descarta(columna):
    sin_clave = _fila(cn="100002")
    sin_clave[columna] = None
    df = _limpiar(_fila(cn="100001"), sin_clave)
    assert df["cn"].tolist() == ["100001"]


def test_cn_con_versiones_distintas_conserva_la_primera_y_lo_cuenta(caplog):
    caplog.set_level(logging.INFO, logger="src.api.limpieza_medicamentos")
    df = _limpiar(_fila(psum="true"), _fila(psum="false"))
    assert len(df) == 1
    assert bool(df.loc[0, "problema_suministro"]) is True
    assert "1 cn con versiones distintas" in caplog.text


@pytest.mark.parametrize("texto, esperado", [("true", True), ("FALSE", False), ("1", True), ("0", False)])
def test_booleano_en_texto(texto, esperado):
    df = _limpiar(_fila(comerc=texto))
    assert bool(df.loc[0, "es_comercializado"]) is esperado