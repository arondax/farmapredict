# Imagen única para los tres servicios (datos, api, dashboard): mismo código y mismas dependencias.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Usuario sin privilegios
RUN useradd --create-home --uid 1000 app

# Dependencias en una capa propia: solo se reinstalan si cambia requirements.txt
COPY requirements.txt .
RUN python -m pip install -r requirements.txt

COPY pytest.ini .
COPY src/ src/
COPY models/ models/
COPY tests/ tests/
COPY docker/ docker/

# data/bd tiene que existir en la imagen con dueño app: al montar el volumen nombrado
# por primera vez, Docker copia estos permisos y el usuario app puede escribir la BD.
RUN mkdir -p data/bd data/cleaned && chown -R app:app data

USER app

EXPOSE 8000 8501