# FarmaPredict: atajos de Docker Compose. Lo normal es solo: make up
#
# Las recetas son comandos sueltos (sin if/for de shell) para que funcionen igual
# con el sh de Linux/macOS y con el cmd de Windows.

COMPOSE = docker compose

# Misma variable que usa el flujo local (.env). Si no está, la ruta por defecto del README.
-include .env
FARMAPREDICT_RAW_DIR ?= ../farmapredict-snapshots/raw
export FARMAPREDICT_RAW_DIR
SNAPSHOTS := $(patsubst %/,%,$(dir $(FARMAPREDICT_RAW_DIR)))
TAG_DATOS ?= datos-v1.0

.PHONY: up down logs ps datos test limpiar snapshots

## Levanta todo: snapshots (si faltan) -> imagen -> datos -> api -> dashboard
up: snapshots
	$(COMPOSE) up -d --build --wait
	@echo API:       http://localhost:8000/docs
	@echo Dashboard: http://localhost:8501

## Crea el worktree de datos fijado en el tag si no existe (README, paso 2)
snapshots:
ifeq ($(wildcard $(FARMAPREDICT_RAW_DIR)/cima),)
	git fetch origin --tags
	git worktree add $(SNAPSHOTS) $(TAG_DATOS)
endif

## Para los contenedores (la BD del volumen se conserva)
down:
	$(COMPOSE) down

logs:
	$(COMPOSE) logs -f

ps:
	$(COMPOSE) ps -a

## Recarga la BD aunque ya tenga datos y reinicia la API (carga los datos en memoria al arrancar)
datos: snapshots
	$(COMPOSE) build
	$(COMPOSE) run --rm -e FORZAR_CARGA=1 datos
	$(COMPOSE) restart api

## Tests dentro de la imagen (usan BD temporales, no tocan el volumen)
test:
	$(COMPOSE) build
	$(COMPOSE) run --rm --no-deps api python -m pytest -q -p no:cacheprovider

## Borra contenedores Y el volumen de la BD (se regenera en el siguiente make up)
limpiar:
	$(COMPOSE) down -v