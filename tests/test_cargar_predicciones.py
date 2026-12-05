"""Registro del modelo y sus predicciones en SQLite, y lectura desde datos.py."""
import csv

import joblib
import pytest

from src import config
from src.backend import datos
from src.cargar_predicciones import cargar


def _paquete(version="rl_v0+abc123", entrenado_en="2026-12-06T10:00:00+00:00", fecha="2026-12-06"):
    return {"version": version, "entrenado_en": entrenado_en, "fecha_calculo": fecha,
            "snapshot_commit": "snapshots (abc123)", "horizonte_dias": 30,
            "features": ["n_alt_dcp", "generico"], "metricas": {"pr_auc": 0.12},
            "modelo": "estimador (en los tests da igual qué objeto sea)"}


def _artefactos(carpeta, paquete, filas=None, modelo_csv=None):
    ruta_modelo, ruta_riesgo = carpeta / "modelo.joblib", carpeta / "riesgo.csv"
    joblib.dump(paquete, ruta_modelo)
    filas = filas or [("917070", 0.8123, "alto"), ("100001", 0.05, "bajo")]
    with open(ruta_riesgo, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["cn", "riesgo", "nivel", "horizonte_dias", "modelo", "fecha_calculo"])
        for cn, riesgo, nivel in filas:
            w.writerow([cn, riesgo, nivel, 30, modelo_csv or paquete["version"], paquete["fecha_calculo"]])
    return str(ruta_modelo), str(ruta_riesgo)


@pytest.fixture
def bd(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", str(tmp_path / "test.db"))
    datos.recargar()
    yield tmp_path
    datos.recargar()


def test_carga_y_lectura_con_la_forma_de_siempre(bd):
    cargar(*_artefactos(bd, _paquete()))
    assert datos.cargar_riesgo()["917070"] == {
        "cn": "917070", "riesgo": 0.8123, "nivel": "alto", "horizonte_dias": 30,
        "modelo": "rl_v0+abc123", "fecha_calculo": "2026-12-06",
    }
    assert datos.info_modelo() == {
        "version": "rl_v0+abc123", "entrenado_en": "2026-12-06T10:00:00+00:00", "horizonte_dias": 30,
    }


def test_sin_predicciones(bd):
    from contextlib import closing
    from src.persistencia import conectar, inicializar
    with closing(conectar()) as conn:
        inicializar(conn)
    assert datos.cargar_riesgo() is None
    assert datos.info_modelo()["version"] == "no_disponible"


def test_repetir_la_carga_no_duplica(bd):
    artefactos = _artefactos(bd, _paquete())
    cargar(*artefactos)
    cargar(*artefactos)
    assert len(datos.cargar_riesgo()) == 2


def test_se_sirve_el_ultimo_modelo_y_se_conserva_el_historico(bd):
    cargar(*_artefactos(bd, _paquete()))
    cargar(*_artefactos(bd, _paquete("rl_v0+def456", "2026-12-10T10:00:00+00:00", "2026-12-10"),
                        filas=[("917070", 0.3, "medio")]))
    assert datos.info_modelo()["version"] == "rl_v0+def456"
    assert datos.cargar_riesgo() == {"917070": {
        "cn": "917070", "riesgo": 0.3, "nivel": "medio", "horizonte_dias": 30,
        "modelo": "rl_v0+def456", "fecha_calculo": "2026-12-10"}}

    from contextlib import closing
    from src.persistencia import conectar
    with closing(conectar()) as conn:
        assert conn.execute("SELECT COUNT(*) FROM predicciones").fetchone()[0] == 3


def test_estimador_suelto_se_rechaza(bd):
    ruta_modelo, ruta_riesgo = _artefactos(bd, _paquete())
    joblib.dump("estimador sin paquete", ruta_modelo)
    with pytest.raises(ValueError, match="estimador suelto"):
        cargar(ruta_modelo, ruta_riesgo)


def test_csv_y_joblib_de_entrenamientos_distintos_se_rechaza(bd):
    with pytest.raises(ValueError, match="mismo entrenamiento"):
        cargar(*_artefactos(bd, _paquete(), modelo_csv="regresion_logistica_v0"))


def test_misma_version_con_otro_entrenamiento_falla_sin_escribir(bd):
    cargar(*_artefactos(bd, _paquete()))
    with pytest.raises(ValueError, match="identificador de versión único"):
        cargar(*_artefactos(bd, _paquete(entrenado_en="2026-12-07T10:00:00+00:00")))
    datos.recargar()
    assert datos.info_modelo()["entrenado_en"] == "2026-12-06T10:00:00+00:00"
    
    


def test_sin_rutas_carga_el_entrenamiento_mas_reciente(bd, monkeypatch):
    from src.api import artefactos as mod

    monkeypatch.setattr(mod, "MODELS_DIR", str(bd))
    monkeypatch.setattr(mod, "DATA_CLEANED_DIR", str(bd))
    for sello, fecha in [("20261205T100000Z", "2026-12-05"), ("20261206T100000Z", "2026-12-06")]:
        a = mod.Artefactos(sello)
        ruta_modelo, ruta_riesgo = _artefactos(bd, _paquete(a.version, a.entrenado_en, fecha))
        import os
        os.replace(ruta_modelo, a.modelo)
        os.replace(ruta_riesgo, a.riesgo)

    cargar()
    assert datos.info_modelo()["version"] == "regresion_logistica_v0+20261206T100000Z"
    
    

def test_ruta_para_registro(monkeypatch):
    import os
    from src import cargar_predicciones as cp

    dentro = os.path.join(cp.BASE_DIR, "models", "m.joblib")
    assert cp.ruta_para_registro(dentro) == os.path.join("models", "m.joblib")

    fuera = os.path.abspath(os.path.join(cp.BASE_DIR, "..", "otro", "m.joblib"))
    assert cp.ruta_para_registro(fuera) == fuera

    def otra_unidad(*_):
        raise ValueError("path is on mount 'C:', start on mount 'E:'")
    monkeypatch.setattr(os.path, "relpath", otra_unidad)
    assert cp.ruta_para_registro(dentro) == os.path.abspath(dentro)