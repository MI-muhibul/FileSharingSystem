"""Centralized logging configuration for NetBridge."""

import logging
from pathlib import Path
from config.settings import LOG_DIR


def get_logger(name: str, log_file: str = "netbridge.log") -> logging.Logger:
    """Create or retrieve a configured logger with console and file handlers."""
    logger = logging.getLogger(name)
    if logger.handlers:
        return logger

    logger.setLevel(logging.INFO)
    formatter = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-8s | %(threadName)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)

    Path(LOG_DIR).mkdir(parents=True, exist_ok=True)
    file_handler = logging.FileHandler(Path(LOG_DIR) / log_file, encoding="utf-8")
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)

    logger.propagate = False
    return logger
