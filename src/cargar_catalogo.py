"""
Carga el catálogo en SQLite desde los últimos snapshots raw.  ->  python -m src.cargar_catalogo

- presentaciones_*.json      -> tabla presentaciones
- medicamentos-todos_*.json  -> tabla vias_medicamento

Cada una es una carga independiente en la tabla cargas.
"""
from contextlib import closing

from src.api.almacenamiento import fecha_de_snapshot, leer_snapshot, ultimo_snapshot
from src.persistencia import (
    conectar,
    guardar_catalogo,
    guardar_vias,
    inicializar,
    registrar_carga,
)


def resumir_presentacion(p: dict) -> dict:
    """Solo los campos que usa el backend (el raw trae docs, fotos, excipientes...)."""
    dcp = p.get("dcp") or {}
    return {
        "cn": str(p["cn"]),
        "nregistro": str(p["nregistro"]) if p.get("nregistro") is not None else None,
        "nombre": p.get("nombre"),
        "laboratorio": p.get("labtitular"),
        "comercializado": bool(p.get("comerc")),
        "dcp_id": str(dcp["id"]) if dcp.get("id") is not None else None,
        "dcp_nombre": dcp.get("nombre"),
        "principio_activo": (p.get("vtm") or {}).get("nombre"),
    }


def extraer_vias(medicamentos: list[dict]) -> list[tuple[str, str]]:
    """(nregistro, vía) para cada vía de administración de cada medicamento."""
    return [
        (str(m["nregistro"]), v["nombre"])
        for m in medicamentos
        if m.get("nregistro")
        for v in m.get("viasAdministracion") or []
        if v.get("nombre")
    ]


def cargar(
    ruta_presentaciones: str | None = None,
    ruta_medicamentos: str | None = None,
    ruta_db: str | None = None,
) -> None:
    ruta_presentaciones = ruta_presentaciones or ultimo_snapshot("presentaciones")
    ruta_medicamentos = ruta_medicamentos or ultimo_snapshot("medicamentos-todos")

    with closing(conectar(ruta_db)) as conn:
        inicializar(conn)

        with registrar_carga(
            conn, "presentaciones", ruta_presentaciones, fecha_de_snapshot(ruta_presentaciones)
        ) as carga:
            registros = leer_snapshot(ruta_presentaciones)
            guardar_catalogo(
                conn, carga, (resumir_presentacion(p) for p in registros if p.get("cn"))
            )
        print(f"presentaciones: {carga.n_registros} CN"
              + (f" ({carga.mensaje})" if carga.mensaje else ""))

        with registrar_carga(
            conn, "medicamentos", ruta_medicamentos, fecha_de_snapshot(ruta_medicamentos)
        ) as carga:
            guardar_vias(conn, carga, extraer_vias(leer_snapshot(ruta_medicamentos)))
        print(f"vías de administración: {carga.n_registros} pares (nregistro, vía)")


if __name__ == "__main__":
    cargar()