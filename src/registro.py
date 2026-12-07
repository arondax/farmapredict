"""Configuración común de logging: formato y nivel en un solo sitio."""
import logging

from src import config


def configurar_logging() -> None:
    logging.basicConfig(
        level=config.LOG_LEVEL,
        format="%(asctime)s %(levelname)s %(module)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )