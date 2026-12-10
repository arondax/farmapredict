# FarmaPredict

Predicción de desabastecimientos de medicamentos y recomendación de sustitutivos a partir de datos públicos de la AEMPS (CIMA).

> Proyecto del Curso de Especialización en Inteligencia Artificial y Big Data (Planeta FP) · Módulo C088 · Semestre 2609
>
> **Estado:** NF4 completada: XGBoost como modelo servido, datos 2.0, persistencia en SQLite y entorno reproducible con Docker Compose (make up).

## Objetivo

Construir una plataforma que permita estimar el riesgo de desabastecimiento de un medicamento en los próximos 30 días y recomendar sustitutivos equivalentes, para que farmacias y distribuidores anticipen sus pedidos y eviten interrumpir tratamientos.

**Criterios de éxito**

1. El clasificador supera en PR-AUC a una línea base ingenua (tasa histórica de incidencias por código ATC / VTM). **[Cumplido en NF3]**
2. El recomendador propone al menos un sustitutivo para la mayoría de los medicamentos con problema de suministro. **[Cumplido en NF3]**: de los 930 CN con problema activo (snapshot del 12/11/2026), el 77 % tiene al menos un sustituto equivalente (mismo DCP) y el 90 % tiene al menos un sustituto o una alternativa.
3. Todo el sistema se levanta con un único comando: `make up` (Docker Compose). **[Cumplido en NF4]**
4. XGBoost mejora a la regresión logística de NF3 y a la tasa ingenua. **[Cumplido en NF4]**: PR-AUC 0,0446 frente a 0,0299 (regresión logística) y 0,0231 (tasa ingenua), con `datos-v2.0`.

## Problema

La información sobre problemas de suministro de medicamentos es pública, pero está dispersa y es reactiva. Las farmacias pierden ventas y capacidad de previsión en sus pedidos, y los pacientes ven interrumpidos sus tratamientos cuando no encuentran su fármaco ni una alternativa equivalente.

## Alcance

**Dentro (MVP)**

- Ingesta programada desde la API REST de AEMPS CIMA a SQLite, con snapshots diarios para construir histórico propio.
- Clasificador XGBoost del riesgo de desabastecimiento a 30 días, comparado con una línea base.
- Recomendador de sustitutivos por reglas (principio activo, dosis y forma farmacéutica).
- API REST en FastAPI (riesgo y sustitutivos).
- Dashboard en Streamlit: alertas y comparador de sustitutivos.
- Entorno reproducible con Docker Compose y tests básicos (PyTest).

**Dentro condicionado** (solo cuando el MVP funcione de extremo a extremo)

- Previsión de demanda estacional por ATC (Prophet) con datos del Ministerio de Sanidad.
- Ordenación de sustitutivos por similitud de fichas técnicas (embeddings + Qdrant).
- PySpark, solo si el volumen de datos lo justifica.
- Simulador de pedidos con datos sintéticos.

**Fuera**

- Integración con robots de almacenamiento, ERPs o receta electrónica.
- Aplicaciones móviles nativas.
- Diagnóstico médico o prescripción clínica.
- Datos reales de farmacias, autenticación y multiusuario.
- Despliegue en la nube.
- Reentrenamiento automático y monitorización de modelos.

Los sustitutivos que recomiende el sistema son **informativos**: la decisión final corresponde siempre al farmacéutico.

## Arquitectura

| Pieza | Diseño (Fase 1) | Implementado (NF4) |
|---|---|---|
| Ingesta | Airflow + Python | Python + **GitHub Actions con cron** (el plan B de la Fase 1). Snapshot diario de problemas de suministro en la rama `snapshots`, con versiones de datos fijadas por tag (`datos-v1.0`, `datos-v2.0`) |
| Almacenamiento | PostgreSQL | **SQLite** (`src/persistencia.py`): catálogo, incidencias, modelos, predicciones y registro de cargas. Con Docker, en el volumen `farmapredict_bd`; sin Docker, en `data/farmapredict.db`. La API lee solo de la BD. Los CSV de `data/cleaned/` siguen siendo la entrada del entrenamiento. PostgreSQL no se implementa (justificado en la memoria) |
| Modelo de riesgo | XGBoost frente a una línea base | **XGBoost** servido (`xgboost_v0`), entrenado con `datos-v2.0`. La regresión logística (imputación + escalado) se entrena en cada ejecución solo como referencia |
| Recomendador | Reglas de equivalencia | Sustitutos por DCP + alternativas por principio activo y vía de administración |
| API | FastAPI | FastAPI: salud, búsqueda, ficha, sustitutos y riesgo (`src/backend/`), con logs de cada petición y su latencia |
| Dashboard | Streamlit | Streamlit: búsqueda, ficha, sustitutos y riesgo, consumiendo la API (`src/frontend/app.py`), con caché de 5 minutos |
| Tests | PyTest | Tests de la API, la persistencia, las cargas, los artefactos de entrenamiento, los cortes, las incidencias y la limpieza (`tests/`), con datos de ejemplo |
| Entorno | Docker Compose | **Docker Compose** (`compose.yaml`, `Makefile`): una imagen para tres servicios (`datos`, `api`, `dashboard`) y la BD en el volumen `farmapredict_bd`. Se levanta con `make up`. El entorno virtual de Python sigue disponible como alternativa |

Prophet, Qdrant/embeddings y PySpark forman parte de la ampliación (ver Alcance). Entorno base: Python 3.11.

### Persistencia (SQLite)

Con Docker, la BD vive en el volumen `farmapredict_bd` (`/app/data/bd/farmapredict.db` dentro del contenedor) y sobrevive a `make down`.

| Tabla | La escribe | Contenido |
|---|---|---|
| `presentaciones`, `vias_medicamento` | `src.cargar_catalogo` | Catálogo limpio (desde `data/cleaned/presentaciones.csv`, el mismo que usa el entrenamiento) |
| `incidencias` | `src.construir_incidencias` | Episodios de problemas de suministro (las mismas filas que `incidencias.csv`, más fecha de fin prevista y observaciones) |
| `modelos` | `src.cargar_predicciones` | Versión, fecha de entrenamiento, variables, métricas y commit de datos de cada modelo |
| `predicciones` | `src.cargar_predicciones` | Riesgo por CN, con versión del modelo y fecha de cálculo. Se acumulan: queda el histórico |
| `cargas` | todas las anteriores | Registro de cada carga: fuente, fichero de origen, fecha de los datos, estado (`ok` / `error`) y nº de registros |

Cada carga es atómica: si falla a mitad, la tabla se queda como estaba y la carga queda registrada como `error`. La API sirve las predicciones del modelo entrenado más recientemente.

## Modelo de riesgo

El modelo servido desde NF4 es **XGBoost** (`xgboost_v0`). La regresión logística de NF3 se sigue entrenando en cada ejecución, pero solo como referencia en la comparativa. Los dos estiman el riesgo de que un medicamento comercializado empiece un problema de suministro en los próximos 30 días (`src.api.entrenar`).

### Fechas de corte

Las observaciones se generan en cortes semanales (lunes) desde el 04/05/2026. El último corte se calcula a partir del último snapshot de psuministro: es el último lunes cuya ventana de etiqueta (los 30 días siguientes) está observada entera. Como el snapshot de cada día se toma de madrugada, ese día no cuenta: `corte + 30 días ≤ último snapshot − 1 día`. Así, cada versión de datos usa todos los cortes válidos sin tocar el código. En NF3 los cortes estaban fijos hasta el 05/10/2026.

### Evaluación y resultados (out-of-sample)

Split temporal estricto: las últimas 4 semanas de cortes se reservan para test, con un margen de 30 días entre train y test para evitar fugas de información (*data leakage*).

| | Código previo (03/12, cortes fijos) | NF4: datos-v1.0 y datos-v2.0 |
|---|---|---|
| Cortes | 23 (04/05 → 05/10) | 27 (04/05 → 02/11) |
| Filas train / test | 298.240 / 79.181 | 376.434 / 78.897 |
| Prevalencia test | 0,0105 | 0,0115 |
| PR-AUC tasa ingenua (por VTM) | 0,0206 | 0,0231 |
| PR-AUC regresión logística | 0,0280 | 0,0299 |
| **PR-AUC XGBoost** | 0,0311 | **0,0446** |
| XGBoost frente a la tasa ingenua | ×1,51 | ×1,93 |
| Precisión Top 100 semanal (XGBoost) | 0,0650 | 0,0700 |

La primera columna sale de la comparativa del 03/12/2026 (código anterior, cortes fijos). Con el código de NF4, `datos-v1.0` (hasta el 05/12) y `datos-v2.0` (hasta el 09/12) dan los mismos 27 cortes y métricas idénticas (`models/metricas_comparativa_20261209T164953Z.txt` y `..._20261209T165219Z.txt`). Los 4 días de más no cambian ninguna etiqueta ni ninguna variable de esos cortes. `datos-v2.0` solo actualiza las predicciones servidas, calculadas con los datos del 09/12. Como la prevalencia cambia entre columnas, la fila que se puede comparar es la de XGBoost frente a la tasa ingenua.


Variables más importantes en XGBoost: historial de incidencias del laboratorio (`inc_lab_90d`), alternativas por DCP (`n_alt_dcp`), si requiere receta (`receta`), incidencias activas en el mismo VTM (`activas_vtm_t`) y número de laboratorios del VTM (`n_labs_vtm`).

**Reproducibilidad.** Métricas obtenidas con los datos `datos-v2.0` (`b79e4ad`) y el código `484d6c2`, siguiendo los pasos 2 a 4 de "Cómo ejecutarlo". Cada entrenamiento genera su `models/metricas_comparativa_<sello>.txt`, con la versión del modelo, los dos commits y los cortes usados. Las métricas oficiales son las del fichero cuya versión coincide con la que muestra `/health`. Si "Commit datos" no muestra `datos-v2.0`, o alguno de los dos commits lleva `-dirty`, las cifras no son reproducibles. XGBoost entrenado en varios hilos puede dar diferencias del orden de la tercera cifra decimal entre sistemas operativos.

### Regresión logística (referencia)

- **Empujan el riesgo al alza (coeficientes positivos):** historial de incidencias del laboratorio (`inc_lab_90d`: +0,757), incidencias activas en el mismo VTM (`activas_vtm_t`: +0,485), antigüedad en años (`antiguedad_anios`: +0,176), requerimiento de receta (`receta`: +0,162), biosimilar (`biosimilar`: +0,139) e incidencias activas en el mismo DCP (`activas_dcp_t`: +0,096).
- **Reducen el riesgo (coeficientes negativos):** número de alternativas por DCP comercializadas (`n_alt_dcp`: -0,555), número de alternativas por VTM comercializadas (`n_alt_vtm`: -0,291), número de laboratorios competidores (`n_labs_vtm`: -0,160) e indicador de no sustituible (`no_sustituible`: -0,046).

Las **15 variables** definidas en `FEATURES` aportan información al modelo tras recuperar los campos constantes de `/presentaciones` (`dcp_id`, `huerfano`, `biosimilar`, `ema`, `envase_clinico`, `no_sustituible`) y cruzar `via_administracion` con `/medicamentos`.

### Artefactos generados

Cada ejecución de `src.api.entrenar` tiene un **sello UTC** (p. ej. `20261205T171756Z`) que aparece en todos sus artefactos, así que no se sobrescriben y queda histórico:

- `models/xgboost_v0_<sello>.joblib`: paquete con el pipeline entrenado (SimpleImputer + XGBClassifier) y sus metadatos (versión, fecha de entrenamiento, variables, métricas, commit de datos).
- `models/metricas_comparativa_<sello>.txt`: comparativa entre la regresión logística y XGBoost, con los commits de datos y código.
- `models/riesgo_<sello>.csv`: predicciones con el nivel de riesgo (`alto`, `medio`, `bajo`) asignado por percentiles. Se cargan en la BD con `src.cargar_predicciones`.

La versión del modelo es `xgboost_v0+<sello>` (p. ej. `xgboost_v0+20261209T165219Z`): única por entrenamiento.

**Solo se suben a git los artefactos de un entrenamiento cuyo "Commit código" no lleve `-dirty`, y siempre los tres juntos** (`.joblib`, métricas y CSV de riesgo): sin el CSV, `make up` no puede cargar las predicciones y `/riesgo` devuelve 503. Los entrenamientos de prueba se borran de `models/`.

## Limitaciones conocidas

Resumen. El detalle (causa, cifras, impacto y solución prevista) está en [docs/limitaciones_nf3.md](docs/limitaciones_nf3.md).

1. **La puntuación de riesgo no es una probabilidad.** El modelo se entrena con `scale_pos_weight` para compensar el desbalance de clases, así que `riesgo` es una puntuación relativa para ordenar medicamentos. Los niveles se asignan por percentiles (p95 = alto, p80 = medio).
2. **Medicamentos con problema activo.** Se excluyen de las predicciones en la fecha de corte, porque el modelo predice *nuevos* desabastecimientos. La API devuelve 404 "Sin predicción" para esos CN.
3. **Histórico corto y parcial.** El entrenamiento empieza en mayo de 2026. Antes de los snapshots diarios (desde el 04/11/2026) solo se conoce el último episodio de cada CN (backfill del 05/11), así que los CN con varios episodios están infrarrepresentados en los cortes antiguos.
4. **Variables estáticas calculadas sobre el catálogo actual.** Las alternativas por VTM, los laboratorios y el filtro de comercializados usan el catálogo de noviembre en todos los cortes, lo que introduce cierta información del futuro en los cortes antiguos.

## Datos

- **API REST de AEMPS CIMA:** medicamentos, códigos ATC, fichas técnicas y problemas de suministro. Públicos, sin datos personales.

**Etiqueta:** se considera desabastecimiento cuando existe un problema de suministro activo para el medicamento en los 30 días posteriores a la fecha de referencia (sujeto a lo que devuelva CIMA).

Los datasets **no se versionan** en el repositorio (`data/` está en `.gitignore`). Tampoco la base de datos: es un artefacto derivado que se regenera con los pasos 3 y 4 de "Sin Docker", o con `make datos`.

| Fichero en `snapshots` (`raw/cima/`) | Contenido |
|---|---|
| `psuministro_YYYYmmdd_HHMMSS.json` | Problemas de suministro activos de cada día (uno por día) |
| `backfill_psuministro_20261105.jsonl` | Último episodio de cada CN (consultado el 05/11/2026) |
| `presentaciones_20261105_173524.json` | Catálogo de presentaciones (CN de 6 dígitos) |
| `medicamentos-todos_20261019_181813.json` | Catálogo de medicamentos (nregistro) |

El Action solo descarga psuministro cada día: el catálogo de presentaciones es el del 05/11/2026 en las dos versiones de datos.

## Equipo

| Rol | Responsable | Apoyo en | Foco |
|---|---|---|---|
| Data | Alejandro Ronda  | ML | Ingesta (GitHub Actions), SQLite, EDA, recomendador|
| ML | Francisco Antonio Tortosa | Data | Variables, etiqueta, modelos y evaluación |
| Platform | Alejandro Ronda  | BI | API, Docker Compose, tests, gestión de PR |
| BI | Mohamed Ayman Oumghar Seghrouchni | Platform | Dashboard, KPIs, documentación |

## Organización del repositorio

```text
farmapredict/
├── .github/workflows/
│   └── snapshot_psuministro.yml   # snapshot diario de /psuministro (cron)
├── docker/
│   └── preparar_datos.sh          # rellena la BD del volumen (pasos 3 y 4) antes de arrancar la API
├── docs/
│   ├── Fase0_Presentacion_alineacion_viabilidad_Grupo9.pdf
│   ├── Fase1_Documentacion_Diseño_Tecnico_Grupo9.pdf
│   ├── Diagrama sin título.drawio.png   # modelo entidad-relación (Fase 1)
│   ├── Screenshot 2026-11-12 *.png      # capturas del dashboard (NF3)
│   ├── ejemplos_endpoints.txt     # ejemplos de respuesta de la API
│   ├── exploracion_presentaciones.md
│   ├── exploracion_psuministro.md
│   ├── limitaciones_nf3.md        # limitaciones y deuda técnica, con su estado
│   └── rendimiento/               # mediciones de la API por versión
│       ├── nf3.csv
│       ├── main.csv
│       └── pulido.csv
├── models/                        # artefactos de entrenamiento, uno por ejecución (<sello> UTC)
│   ├── xgboost_v0_<sello>.joblib  # modelo servido
│   ├── riesgo_<sello>.csv         # predicciones del modelo servido
│   └── metricas_comparativa_<sello>.txt   # XGBoost frente a la regresión logística, con commits
├── scripts/
│   └── medir_api.py               # mide arranque y latencias de la API por versión
├── src/
│   ├── config.py                  # rutas y configuración (.env)
│   ├── registro.py                # configuración común de logging (LOG_LEVEL)
│   ├── persistencia.py            # SQLite: esquema, conexión y registro de cargas
│   ├── main.py                    # pipeline de presentaciones: raw → cleaned
│   ├── snapshot_diario.py         # descarga un endpoint paginado de CIMA (raw)
│   ├── backfill_psuministro.py    # backfill del último episodio por CN (ejecutado una vez)
│   ├── construir_incidencias.py   # genera incidencias.csv y la tabla incidencias
│   ├── cargar_catalogo.py         # presentaciones.csv → tablas presentaciones y vias_medicamento
│   ├── cargar_predicciones.py     # artefactos de un entrenamiento → tablas modelos y predicciones
│   ├── api/                       # cliente de CIMA, transformaciones y entrenamiento
│   │   ├── api.py                 # cliente HTTP con reintentos y paginación
│   │   ├── esquemas_respuesta.py  # modelos Pydantic de las respuestas de CIMA
│   │   ├── almacenamiento.py      # guardado raw (JSON) y CSV
│   │   ├── transformaciones.py    # JSON de CIMA → tabla plana
│   │   ├── limpieza_medicamentos.py
│   │   ├── incidencias.py         # une snapshots y backfill en episodios
│   │   ├── artefactos.py          # nombres con sello de los artefactos de entrenamiento
│   │   └── entrenar.py            # entrenamiento y evaluación (XGBoost + referencia)
│   ├── backend/                   # API REST (FastAPI)
│   │   ├── main.py                # punto de entrada: carga los datos al arrancar y registra cada petición
│   │   ├── rutas.py               # endpoints HTTP (sin lógica de negocio)
│   │   ├── esquemas.py            # modelos de respuesta (contrato de la API)
│   │   ├── servicios.py           # búsqueda, ficha, sustitutos y riesgo
│   │   └── datos.py               # acceso a datos: lee solo de SQLite (solo lectura)
│   └── frontend/
│       └── app.py                 # dashboard Streamlit (consume la API)
├── tests/                         # PyTest con datos de ejemplo (no necesitan snapshots ni modelo)
│   ├── test_api.py
│   ├── test_artefactos.py
│   ├── test_cargar_catalogo.py
│   ├── test_cargar_predicciones.py
│   ├── test_cortes.py
│   ├── test_incidencias.py
│   ├── test_limpieza_medicamentos.py
│   └── test_persistencia.py
├── .dockerignore
├── .env.example
├── .gitattributes                 # fuerza LF en .sh, Makefile y Dockerfile
├── .gitignore
├── Dockerfile                     # imagen única para datos, api y dashboard
├── compose.yaml                   # servicios, volumen de la BD y orden de arranque
├── Makefile                       # make up / down / datos / test / logs / ps / limpiar
├── pytest.ini
├── requirements.txt
└── README.md
```

## Flujo de trabajo

- No se sube nada a `main` sin Pull Request aprobada por al menos otra persona del equipo.
- Todo trabajo tiene una issue asignada.
- Las decisiones se documentan (en la issue, en la PR o en `docs/`).
- Se respeta el reparto de roles, pero se ayuda cuando alguien está bloqueado.

## Cómo ejecutarlo

Todos los comandos se lanzan desde la raíz del repositorio.

### Con Docker (recomendado)

**Requisitos**

- **Docker** con Docker Compose v2 (`docker compose version`).
  - Windows/macOS: [Docker Desktop](https://docs.docker.com/desktop/). En Windows necesita WSL2 (`wsl --install`). Docker Desktop tiene que estar abierto.
  - Linux: `curl -fsSL https://get.docker.com | sudo sh`
- **make**
  - Windows: `winget install ezwinports.make`. Después hay que abrir una terminal nueva (si es la de VS Code, reiniciar VS Code). Si `make` sigue sin reconocerse, añadir `%LOCALAPPDATA%\Microsoft\WinGet\Links` al PATH de usuario.
  - Linux: `sudo apt install make` · macOS: `xcode-select --install`
- **Git**: el repo tiene que estar clonado con git, no descargado como zip, porque `make up` crea el worktree de datos.

**Arrancar**

```bash
git clone https://github.com/arondax/farmapredict.git
cd farmapredict
make up
```

- API: http://localhost:8000/docs · Dashboard: http://localhost:8501
- La primera vez tarda unos minutos: descarga la imagen base, instala las dependencias, crea el worktree de `datos-v2.0` si no existe y carga la BD. Las siguientes veces arranca en segundos y no recarga la BD.
- Si no hay un entrenamiento completo subido en `models/`, la API funciona igual pero `/medicamentos/{cn}/riesgo` devuelve 503.
- Docker solo lee `FARMAPREDICT_RAW_DIR` del `.env`; `FARMAPREDICT_DB` no se usa, porque la BD va siempre en el volumen.
- Los puertos solo escuchan en `127.0.0.1`: la API y el dashboard no son accesibles desde otras máquinas de la red.

| Comando | Qué hace |
|---|---|
| `make up` | Construye la imagen y levanta datos → api → dashboard. Tras cambiar código, basta con volver a lanzarlo |
| `make down` | Para los contenedores. La BD se conserva en el volumen |
| `make datos` | Recarga la BD aunque ya tenga datos y reinicia la API. Usar al cambiar de versión de datos (p. ej. de `datos-v1.0` a `datos-v2.0`) o si cambia el esquema de la BD |
| `make test` | Ejecuta los tests dentro de la imagen |
| `make logs` / `make ps` | Logs en vivo / estado de los contenedores |
| `make limpiar` | Borra contenedores **y el volumen de la BD** (se regenera en el siguiente `make up`) |

No pongáis el repo en una carpeta sincronizada (OneDrive, Google Drive): Docker puede leer vacíos los ficheros que el sincronizador no ha descargado.

**Cambiar de versión de datos** (p. ej. si ya teníais el worktree en `datos-v1.0`). `make up` solo crea el worktree si no existe, no lo cambia de tag:

```bash
git -C ../farmapredict-snapshots fetch --tags
git -C ../farmapredict-snapshots checkout datos-v2.0
make datos
```

`make datos` es necesario: `make up` no recarga una BD que ya tiene datos.

### Sin Docker (entorno virtual)

**Requisitos:** **Python 3.11** (obligatorio) y Git. Las versiones de `requirements.txt` están probadas con 3.11; con versiones más nuevas, pip puede intentar compilar dependencias sin wheel precompilado, y eso falla en Windows sin compilador de C. A partir de aquí, todos los comandos se lanzan con el entorno virtual activado.
### 1. Clonar e instalar

Windows (PowerShell):

```powershell
git clone https://github.com/arondax/farmapredict.git
cd farmapredict
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python --version   # debe mostrar 3.11.x
python -m pip install -r requirements.txt
```

Linux/macOS:

```bash
git clone https://github.com/arondax/farmapredict.git
cd farmapredict
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

Usad `python -m pip` en lugar de `pip`. En Windows 11 con Smart App Control activo, `pip.exe` y algunas DLL de pandas pueden bloquearse ("Una directiva de Control de aplicaciones bloqueó este archivo"). Si ocurre, hay que desactivar Smart App Control o usar WSL2.

### 2. Datos

Los datos crudos están en la rama `snapshots`, que recibe un commit nuevo cada día (cron de GitHub Actions). Para que los resultados sean reproducibles, la receta usa el tag **`datos-v2.0`** (commit `b79e4ad`, psuministro del 04/11/2026 al 09/12/2026), no la rama.

Abrir los datos como carpeta junto al repo, fijados en el tag (una sola vez):

```bash
git fetch origin --tags
git worktree add ../farmapredict-snapshots datos-v2.0
```

Configurar la ruta (una sola vez):

```bash
copy .env.example .env          # en Linux/macOS: cp .env.example .env
```
`FARMAPREDICT_DB` es opcional: por defecto la base de datos va en `data/farmapredict.db`. Si se define, las rutas relativas se resuelven contra la raíz del repositorio. No la pongáis en una carpeta sincronizada (OneDrive, Google Drive): SQLite trabaja con ficheros auxiliares (`-wal`, `-shm`) que el sincronizador puede corromper.
El worktree queda en *detached HEAD*: es lo esperado, porque está en un commit fijo y no en una rama. Por eso `git pull` ahí no trae nada.

Para trabajar con los snapshots más recientes (los resultados dejan de coincidir con las métricas publicadas):

```bash
git -C ../farmapredict-snapshots switch snapshots
git -C ../farmapredict-snapshots pull
```

Para cambiar de versión de datos fijada (o volver a ella después de usar la rama):

```bash
git -C ../farmapredict-snapshots fetch --tags
git -C ../farmapredict-snapshots checkout datos-v2.0
```

Después hay que repetir los pasos 3 y 4: los datos limpios y la BD se generan a partir del worktree.

### 3. Generar los datos limpios y cargarlos en la BD

```bash
python -m src.main                     # → data/cleaned/presentaciones.csv
python -m src.construir_incidencias   # → data/cleaned/incidencias.csv y tabla incidencias
python -m src.cargar_catalogo          # → tablas presentaciones y vias_medicamento
```

`cargar_catalogo` tiene que ir siempre después de `src.main`. La BD se crea sola la primera vez.

### 4. Entrenar el modelo y cargar sus predicciones

```bash
python -m src.api.entrenar             # → artefactos con sello en models/
python -m src.cargar_predicciones      # → tablas modelos y predicciones (entrenamiento más reciente)
```

`entrenar` muestra las métricas de evaluación y los coeficientes, y genera los tres artefactos con el mismo sello (ver "Artefactos generados"). `cargar_predicciones` los registra en la BD; comprueba antes que el `.joblib` y el CSV son del mismo entrenamiento, y ejecutarlo dos veces no duplica nada.

Para cargar un entrenamiento concreto en lugar del último: `python -m src.cargar_predicciones <sello>`.

Si no hay predicciones cargadas, la API funciona, pero `/medicamentos/{cn}/riesgo` devuelve 503 (modelo no disponible).

### 5. Arrancar la API

```bash
uvicorn src.backend.main:app --reload
```

- Al arrancar carga los datos de la base de datos; si está vacía o falta, indica qué comando ejecutar.
- **Después de cada carga (pasos 3 y 4) hay que reiniciar la API**: los datos se cargan en memoria al arrancar, y `--reload` solo reacciona a cambios de código, no de la BD.
- En Windows, si tras Ctrl+C la API sigue respondiendo con datos antiguos, ha quedado un proceso vivo en el puerto 8000. Para cerrarlo (PowerShell):

  ```powershell
  Get-NetTCPConnection -LocalPort 8000 -State Listen | ForEach-Object { Stop-Process -Id $_.OwningProcess -Force }
  ```

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/health` | Estado, fecha de los datos cargados y si el modelo está disponible |
| GET | `/medicamentos?q=texto&limite=20` | Búsqueda por nombre (mínimo 3 caracteres, sin distinguir tildes ni mayúsculas) |
| GET | `/medicamentos/{cn}` | Ficha de la presentación y su problema de suministro activo, si lo hay |
| GET | `/medicamentos/{cn}/sustitutos` | Sustitutos equivalentes (mismo DCP) y alternativas (mismo principio activo y vía) |
| GET | `/medicamentos/{cn}/riesgo` | Puntuación y nivel de riesgo a 30 días |

Ejemplos de respuesta en [docs/ejemplos_endpoints.txt](docs/ejemplos_endpoints.txt).

### 6. Arrancar el dashboard

Con la API ya arrancada, en **otra terminal** (con el entorno virtual activado):

```bash
python -m streamlit run src/frontend/app.py
```

Se abre en `http://localhost:8501`. Por defecto llama a la API en `http://127.0.0.1:8000`; para cambiarlo, definid la variable de entorno `API_URL` antes de arrancar (PowerShell: `$env:API_URL = "http://..."`; Linux/macOS: `export API_URL=http://...`).

### 7. Tests

```bash
python -m pytest
```

Los tests usan datos de ejemplo y bases de datos temporales: no necesitan los snapshots, la BD del proyecto ni el modelo entrenado. La configuración está en `pytest.ini`, así que funcionan igual con `pytest` y con `python -m pytest`.

### Publicar una versión de datos nueva (equipo)

1. Elegir el commit de la rama `snapshots` y crear un tag anotado con ese hash (no con el nombre de la rama, que avanza cada día):
   `git tag -a datos-vX.Y <hash> -m "..."` y `git push origin datos-vX.Y`.
2. Cambiar `TAG_DATOS` en el `Makefile` y las referencias del README.
3. Reentrenar con el worktree en el tag nuevo y subir los tres artefactos (ver "Artefactos generados").

## Guía de usuario (dashboard)

Con el sistema arrancado (`make up`), abrid http://localhost:8501.

1. **Comprobar el estado.** La barra lateral indica si la API está activa, la fecha de los datos y si el modelo de riesgo está disponible.
2. **Buscar.** Escribid al menos 3 letras del nombre del medicamento (por ejemplo, "ibuprofeno 600"). No importan las tildes ni las mayúsculas.
3. **Elegir una presentación.** Las que tienen un problema de suministro activo llevan la marca ⚠.
4. **Ficha.** Laboratorio, principio activo, DCP, si está comercializado y, si lo hay, el problema de suministro con su fecha de fin prevista.
5. **Sustitutos.** Primero los equivalentes (mismo DCP, intercambiables); después las alternativas (mismo principio activo y vía, pero otra dosis o forma), que requieren valoración del farmacéutico o del médico.
6. **Riesgo.** Nivel (alto, medio o bajo) y puntuación relativa a 30 días, con el modelo y la fecha de cálculo. La puntuación sirve para ordenar medicamentos por riesgo, no es una probabilidad. Si el medicamento ya tiene un problema de suministro activo, no se calcula su riesgo.

La información es de apoyo: la decisión final corresponde siempre al farmacéutico.

La documentación interactiva de la API está en http://localhost:8000/docs.