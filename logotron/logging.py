from __future__ import annotations

import logging
import logging.handlers
from pathlib import Path

from .config import Config

NAMED_LOG_LEVELS = {
    "CRITICAL": logging.CRITICAL,
    "ERROR": logging.ERROR,
    "WARNING": logging.WARNING,
    "INFO": logging.INFO,
    "DEBUG": logging.DEBUG,
}


def setup_logging(config: Config, name: str = "logotron") -> logging.Logger:
    level = NAMED_LOG_LEVELS.get(config.log_level.upper(), logging.INFO)
    handlers: list[logging.Handler] = [logging.StreamHandler()]

    if config.log_filename:
        log_path = Path(config.log_filename)
        log_path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                log_path,
                maxBytes=config.log_maxbytes,
                backupCount=config.log_backup_count,
            )
        )

    logging.basicConfig(
        handlers=handlers,
        level=level,
        format="[%(asctime)s] %(levelname)s [%(name)s.%(funcName)s:%(lineno)d] %(message)s",
        datefmt="%Y-%m-%dT%H:%M:%S",
        force=True,
    )
    return logging.getLogger(name)
