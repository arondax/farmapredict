"""Nombres con sello de los artefactos de entrenamiento."""
import pytest

from src.api import artefactos
from src.api.artefactos import Artefactos, de_sello, ultimos


def test_un_sello_une_version_ficheros_y_fecha():
    a = Artefactos("20261205T170154Z")
    assert a.version == "regresion_logistica_v0+20261205T170154Z"
    assert a.entrenado_en == "2026-12-05T17:01:54+00:00"
    assert a.modelo.endswith("regresion_logistica_v0_20261205T170154Z.joblib")
    assert a.metricas.endswith("metricas_comparativa_20261205T170154Z.txt")
    assert a.riesgo.endswith("riesgo_linea_base_20261205T170154Z.csv")


def test_nuevos_tiene_formato_valido():
    assert de_sello(artefactos.nuevos().sello)


def test_sello_mal_formado_falla():
    with pytest.raises(ValueError):
        de_sello("2026-12-05")


def test_ultimos_elige_el_mas_reciente_e_ignora_otros_ficheros(tmp_path):
    for nombre in [
        "regresion_logistica_v0_20261203T092049Z.joblib",
        "regresion_logistica_v0_20261210T080000Z.joblib",
        "regresion_logistica_v0_20261205T170154Z.joblib",
        "regresion_logistica_v0.joblib",            # el antiguo, sin sello
        "metricas_comparativa_20261231T000000Z.txt",
    ]:
        (tmp_path / nombre).touch()
    assert ultimos(str(tmp_path)).sello == "20261210T080000Z"


def test_ultimos_sin_modelos_avisa(tmp_path):
    with pytest.raises(FileNotFoundError, match="entrenar"):
        ultimos(str(tmp_path))