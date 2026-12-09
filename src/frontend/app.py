"""Front Streamlit de FarmaPredict. Ejecutar: python -m streamlit run src/frontend/app.py"""
import os

import requests
import streamlit as st
from dataclasses import dataclass

API_URL = os.getenv("API_URL", "http://127.0.0.1:8000")

st.set_page_config(page_title="FarmaPredict", layout="wide")
st.title("FarmaPredict")
st.caption("Riesgo de desabastecimiento y sustitutos. Información de apoyo: la decisión es del farmacéutico.")

@dataclass
class Respuesta:
    """Lo mínimo de requests.Response que usa el front: así no cambia ninguna llamada."""
    status_code: int
    datos: dict | list | None

    @property
    def ok(self) -> bool:
        return self.status_code < 400

    def json(self):
        return self.datos


class _NoCachear(Exception):
    def __init__(self, status_code: int):
        self.status_code = status_code


@st.cache_data(ttl=300, show_spinner=False)
def _pedir(ruta: str, params: dict) -> tuple[int, dict | list]:
    # Solo se guardan respuestas estables (200 y 404). Errores y caídas lanzan excepción,
    # y las excepciones no se cachean: el siguiente intento vuelve a preguntar a la API.
    r = requests.get(f"{API_URL}{ruta}", params=params, timeout=15)
    if r.status_code not in (200, 404):
        raise _NoCachear(r.status_code)
    return r.status_code, r.json()


def get(ruta, cachear=True, **params):
    try:
        if cachear:
            return Respuesta(*_pedir(ruta, params))
        r = requests.get(f"{API_URL}{ruta}", params=params, timeout=15)
        return Respuesta(r.status_code, r.json() if r.ok else None)
    except requests.RequestException:
        st.error(f"No se puede conectar con la API ({API_URL}). "
                 "Arráncala con: python -m uvicorn src.backend.main:app")
        st.stop()
    except _NoCachear as e:
        # El 503 lo gestiona la pestaña de riesgo (modelo no disponible); el resto de 5xx son fallos reales
        if e.status_code >= 500 and e.status_code != 503:
            st.error(f"La API ha fallado (error {e.status_code}). Inténtalo de nuevo en unos minutos.")
            st.stop()
        return Respuesta(e.status_code, None)


with st.sidebar:
    r = get("/health", cachear=False)
    if r.ok:
        d = r.json()
        st.success("API activa")
        st.write("Datos:", d["datos"])
        st.write("Modelo de riesgo:", "disponible" if d["modelo_disponible"] else "no disponible")

q = st.text_input("Buscar medicamento (mínimo 3 letras)")
if len(q) >= 3:
    r = get("/medicamentos", q=q, limite=20)
    resultados = r.json() if r.ok else []
    if not resultados:
        st.info("Sin resultados.")
    else:
        etiquetas = {
            f'{(m["nombre"] or "Sin nombre")[:90]} (CN {m["cn"]})'
            + (" ⚠ problema de suministro" if m["problema_activo"] else ""): m["cn"]
            for m in resultados
        }
        cn = etiquetas[st.selectbox("Resultados", list(etiquetas))]

        r_ficha = get(f"/medicamentos/{cn}")
        ficha = r_ficha.json() if r_ficha.ok else None

        tab1, tab2, tab3 = st.tabs(["Ficha", "Sustitutos", "Riesgo"])

        with tab1:
            if ficha is None:
                st.warning("No se ha podido cargar la ficha de este medicamento.")
            else:
                st.subheader(ficha["nombre"] or "Sin nombre")
                st.write(f'**Laboratorio:** {ficha["laboratorio"]}')
                st.write(f'**Principio activo:** {ficha["principio_activo"]}')
                st.write(f'**DCP:** {ficha["dcp"]["nombre"]}')
                st.write(f'**Comercializado:** {"Sí" if ficha["comercializado"] else "No"}')
                p = ficha["problema_suministro"]
                if p:
                    st.error(f'Problema de suministro (tipo {p["tipo"]}): {p["descripcion"]}. '
                             f'Desde {p["fecha_inicio"]}. Fin previsto: {p["fecha_fin_prevista"] or "sin fecha"}.')
                else:
                    st.success("Sin problema de suministro activo.")

        with tab2:
            r_sust = get(f"/medicamentos/{cn}/sustitutos")
            if not r_sust.ok:
                st.warning("No se han podido cargar los sustitutos de este medicamento.")
            else:
                s = r_sust.json()
                st.markdown("#### Sustitutos equivalentes")
                st.caption(s["criterio_sustitutos"])
                if s["sustitutos"]:
                    st.dataframe(s["sustitutos"], width="stretch")
                else:
                    st.info("No hay equivalentes disponibles.")
                st.markdown("#### Alternativas a valorar")
                st.warning("Otra dosis o forma: requieren valoración del farmacéutico o del médico.")
                if s["alternativas"]:
                    st.dataframe(s["alternativas"], width="stretch")
                else:
                    st.info("No hay alternativas.")

        with tab3:
            r = get(f"/medicamentos/{cn}/riesgo")
            if r.status_code == 200:
                j = r.json()
                st.metric("Nivel de riesgo (30 días)", j["nivel"].upper())
                st.write(f'Puntuación relativa: {j["riesgo"]:.2f}')
                st.caption("La puntuación es relativa, no una probabilidad: sirve para ordenar "
                           "los medicamentos por riesgo. "
                           f'Modelo {j["modelo"]} · calculado el {j["fecha_calculo"]}. '
                           "Es una ayuda a la decisión, no una certeza.")
            elif r.status_code == 503:
                st.info("El modelo de riesgo todavía no está disponible.")
            elif r.status_code == 404:
                if ficha and ficha["problema_suministro"]:
                    st.info("Este medicamento ya tiene un problema de suministro activo, "
                            "por eso no se calcula su riesgo.")
                else:
                    st.info("No hay predicción de riesgo para este medicamento. "
                            "El modelo actual no cubre todas las presentaciones.")
            else:
                st.error(f"Error {r.status_code}")