import pandas as pd
import pytest

from src.api.entrenar import calcular_cortes, fecha_ultimo_snapshot


@pytest.mark.parametrize(
    "fin, dias_sin_observar, n, ultimo",
    [
        ("2026-12-05", 1, 27, "2026-11-02"),  # datos-v1.0
        ("2026-12-09", 1, 27, "2026-11-02"),  # datos 2.0, sin el día del snapshot
        ("2026-12-09", 0, 28, "2026-11-09"),  # datos 2.0, aceptando el día del snapshot
    ],
)
def test_cortes_hasta_el_ultimo_con_etiqueta_completa(fin, dias_sin_observar, n, ultimo):
    cortes = calcular_cortes(pd.Timestamp(fin), dias_sin_observar=dias_sin_observar)
    assert len(cortes) == n
    assert cortes[0] == pd.Timestamp("2026-05-04")
    assert cortes[-1] == pd.Timestamp(ultimo)
    assert (cortes.day_of_week == 0).all()  # todos en lunes


def test_ninguna_etiqueta_pasa_del_ultimo_dia_observado():
    fin = pd.Timestamp("2026-12-09")
    cortes = calcular_cortes(fin)
    assert cortes[-1] + pd.Timedelta(days=30) < fin


def test_sin_cortes_para_train_falla():
    with pytest.raises(ValueError, match="train"):
        calcular_cortes(pd.Timestamp("2026-07-01"))


def test_fecha_ultimo_snapshot_ignora_backfill(tmp_path):
    for nombre in (
        "psuministro_20261104_171429.json",
        "psuministro_20261209_044756.json",
        "psuministro_20261205_050000.json",
        "backfill_psuministro_20261231.jsonl",
    ):
        (tmp_path / nombre).write_text("[]")
    assert fecha_ultimo_snapshot(str(tmp_path / "psuministro_*.json")) == pd.Timestamp("2026-12-09")


def test_fecha_ultimo_snapshot_sin_ficheros(tmp_path):
    with pytest.raises(FileNotFoundError):
        fecha_ultimo_snapshot(str(tmp_path / "psuministro_*.json"))