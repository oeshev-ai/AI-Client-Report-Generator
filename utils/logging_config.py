"""Журнал основных этапов: консоль и файл logs/app.log."""

from __future__ import annotations

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "logs"
LOG_FILE = LOG_DIR / "app.log"


def setup_logging(level: str | None = None) -> None:
    """Настраивает журнал один раз. Повторный вызов ничего не меняет."""
    logger = logging.getLogger("report")
    if logger.handlers:
        return

    load_dotenv(ROOT / ".env", override=True)
    level_name = (level or os.getenv("LOG_LEVEL", "INFO")).strip().upper()
    log_level = getattr(logging, level_name, logging.INFO)

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    formatter = logging.Formatter(
        "%(asctime)s %(levelname)s [%(name)s] %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console = logging.StreamHandler()
    console.setFormatter(formatter)
    file_handler = logging.FileHandler(LOG_FILE, encoding="utf-8")
    file_handler.setFormatter(formatter)

    logger.setLevel(log_level)
    logger.addHandler(console)
    logger.addHandler(file_handler)
    logger.propagate = False


def get_logger(name: str) -> logging.Logger:
    setup_logging()
    return logging.getLogger(name)
