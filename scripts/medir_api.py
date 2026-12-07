"""Mide el rendimiento de la API de una versión del repositorio (nf3, main, pulido...).

Arranca uvicorn en el repo indicado, mide el tiempo de arranque, la primera llamada a cada
endpoint y las latencias en caliente (p50/p95), guarda un CSV en docs/rendimiento/ y para la API.

Uso:
    python scripts/medir_api.py --repo ..\\farmapredict-nf3 --etiqueta nf3 --puerto 8001
    python scripts/medir_api.py --repo . --etiqueta main
    python scripts/medir_api.py --repo ..\\farmapredict-nf3 --puerto 8001 --sugerir-cns
"""
import argparse
import csv
import os
import statistics
import subprocess
import sys
import time

import httpx

BUSQUEDAS = ["paracetamol", "ibuprofeno", "omeprazol", "amoxicilina", "metformina"]

# CN fijos que dan 200 en /riesgo en todas las versiones. Rellenar con --sugerir-cns.
CNS: list[str] = ['720447', '658487', '658486', '711252', '696998', '696999', '734054', '722354', '720849', '720850', '720851', '663670', '663671', '605779', '605780', '697012', '662025', '662026', '725999', '726000']

ENDPOINTS = {
    "health": "/health",
    "busqueda": "/medicamentos?q={q}",
    "ficha": "/medicamentos/{cn}",
    "sustitutos": "/medicamentos/{cn}/sustitutos",
    "riesgo": "/medicamentos/{cn}/riesgo",
}

CALENTAMIENTO = 10
TIMEOUT_ARRANQUE_S = 60
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def api_responde(url: str) -> bool:
    try:
        return httpx.get(f"{url}/health", timeout=1).status_code == 200
    except httpx.HTTPError:
        return False


def arrancar_api(repo: str, puerto: int, log_path: str) -> tuple[subprocess.Popen, float]:
    """Lanza uvicorn en el repo y espera a que /health conteste. Devuelve (proceso, segundos)."""
    url = f"http://127.0.0.1:{puerto}"
    if api_responde(url):
        sys.exit(f"Ya hay una API escuchando en el puerto {puerto}. Párala antes de medir.")

    # La salida va a un fichero: con PIPE sin leer, el buffer se llena y uvicorn se bloquea
    log = open(log_path, "w", encoding="utf-8")
    inicio = time.perf_counter()
    proceso = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "src.backend.main:app", "--port", str(puerto)],
        cwd=repo,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    while time.perf_counter() - inicio < TIMEOUT_ARRANQUE_S:
        if proceso.poll() is not None:
            sys.exit(f"La API ha terminado al arrancar (código {proceso.returncode}). Revisa {log_path}")
        if api_responde(url):
            return proceso, time.perf_counter() - inicio
        time.sleep(0.1)
    parar_api(proceso)
    sys.exit(f"La API no ha contestado en {TIMEOUT_ARRANQUE_S} s. Revisa {log_path}")


def parar_api(proceso: subprocess.Popen) -> None:
    proceso.terminate()
    try:
        proceso.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proceso.kill()


def ruta(plantilla: str, i: int) -> str:
    return plantilla.format(q=BUSQUEDAS[i % len(BUSQUEDAS)], cn=CNS[i % len(CNS)])


def llamar(cliente: httpx.Client, path: str) -> tuple[float, int]:
    t0 = time.perf_counter()
    r = cliente.get(path)
    return (time.perf_counter() - t0) * 1000, r.status_code


def medir_endpoint(cliente: httpx.Client, plantilla: str, n: int) -> dict:
    # Primera llamada aparte: es la que paga cualquier carga perezosa (p. ej. el riesgo en nf3)
    primera_ms, codigo = llamar(cliente, ruta(plantilla, 0))
    no_200 = int(codigo != 200)

    for i in range(CALENTAMIENTO):
        llamar(cliente, ruta(plantilla, i))

    tiempos = []
    for i in range(n):
        ms, codigo = llamar(cliente, ruta(plantilla, i))
        tiempos.append(ms)
        no_200 += codigo != 200

    cortes = statistics.quantiles(tiempos, n=100)
    return {
        "primera_ms": round(primera_ms, 2),
        "p50_ms": round(cortes[49], 2),
        "p95_ms": round(cortes[94], 2),
        "media_ms": round(statistics.mean(tiempos), 2),
        "n": n,
        "no_200": no_200,
    }


def guardar_csv(etiqueta: str, arranque_s: float, resultados: dict[str, dict]) -> str:
    carpeta = os.path.join(RAIZ, "docs", "rendimiento")
    os.makedirs(carpeta, exist_ok=True)
    ruta_csv = os.path.join(carpeta, f"{etiqueta}.csv")
    columnas = ["endpoint", "primera_ms", "p50_ms", "p95_ms", "media_ms", "n", "no_200"]
    with open(ruta_csv, "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(columnas)
        w.writerow(["arranque", round(arranque_s * 1000, 2), "", "", "", 1, 0])
        for endpoint, r in resultados.items():
            w.writerow([endpoint] + [r[c] for c in columnas[1:]])
    return ruta_csv


def imprimir(etiqueta: str, arranque_s: float, resultados: dict[str, dict]) -> None:
    print(f"\n=== {etiqueta} === arranque: {arranque_s:.2f} s")
    print(f"{'endpoint':<12}{'primera':>10}{'p50':>10}{'p95':>10}{'media':>10}{'no_200':>8}")
    for endpoint, r in resultados.items():
        print(f"{endpoint:<12}{r['primera_ms']:>10}{r['p50_ms']:>10}{r['p95_ms']:>10}"
              f"{r['media_ms']:>10}{r['no_200']:>8}")


def sugerir_cns(cliente: httpx.Client, cuantos: int = 20) -> None:
    """Busca CN que den 200 en ficha, sustitutos y riesgo, para copiarlos en CNS."""
    validos = []
    for q in BUSQUEDAS:
        for m in cliente.get("/medicamentos", params={"q": q, "limite": 20}).json():
            cn = m["cn"]
            if cn in validos:
                continue
            if all(cliente.get(p.format(cn=cn)).status_code == 200
                   for p in ("/medicamentos/{cn}", "/medicamentos/{cn}/sustitutos", "/medicamentos/{cn}/riesgo")):
                validos.append(cn)
            if len(validos) >= cuantos:
                print("CNS =", validos)
                return
    print(f"Solo se han encontrado {len(validos)}:", "CNS =", validos)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--repo", required=True, help="Raíz del repositorio a medir")
    p.add_argument("--etiqueta", default="sin_etiqueta", help="nf3, main, pulido...")
    p.add_argument("--puerto", type=int, default=8000)
    p.add_argument("--n", type=int, default=200, help="Llamadas medidas por endpoint")
    p.add_argument("--sugerir-cns", action="store_true", help="Solo lista CN válidos para CNS")
    args = p.parse_args()

    repo = os.path.abspath(args.repo)
    if not args.sugerir_cns and not CNS:
        sys.exit("La lista CNS está vacía. Ejecuta antes con --sugerir-cns y cópiala en el script.")

    os.makedirs(os.path.join(RAIZ, "logs"), exist_ok=True)
    log_path = os.path.join(RAIZ, "logs", f"medir_{args.etiqueta}.log")
    proceso, arranque_s = arrancar_api(repo, args.puerto, log_path)
    try:
        # Un solo cliente para todo: reutiliza la conexión igual en todas las versiones
        with httpx.Client(base_url=f"http://127.0.0.1:{args.puerto}", timeout=30) as cliente:
            if args.sugerir_cns:
                sugerir_cns(cliente)
                return
            resultados = {nombre: medir_endpoint(cliente, plantilla, args.n)
                          for nombre, plantilla in ENDPOINTS.items()}
    finally:
        parar_api(proceso)

    imprimir(args.etiqueta, arranque_s, resultados)
    print(f"\nGuardado en: {guardar_csv(args.etiqueta, arranque_s, resultados)}")


if __name__ == "__main__":
    main()