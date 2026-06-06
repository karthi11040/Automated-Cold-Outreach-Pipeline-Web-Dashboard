import os
import logging
from logging.handlers import RotatingFileHandler
from app.config.settings import settings

def setup_logger() -> logging.Logger:
    """Sets up a rotating file logger and console logger."""
    log_dir = os.path.dirname(settings.LOG_FILE)
    if log_dir:
        os.makedirs(log_dir, exist_ok=True)

    logger = logging.getLogger("outreach_pipeline")
    logger.setLevel(settings.LOG_LEVEL)

    # Avoid adding duplicate handlers if already initialized
    if logger.handlers:
        return logger

    # Log Formatter
    formatter = logging.Formatter(
        "[%(asctime)s] %(levelname)s [%(name)s:%(filename)s:%(lineno)d] - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )

    # 1. Rotating File Handler (max 10MB per file, keep 5 backups)
    file_handler = RotatingFileHandler(
        settings.LOG_FILE,
        maxBytes=10 * 1024 * 1024,
        backupCount=5,
        encoding="utf-8"
    )
    file_handler.setFormatter(formatter)
    file_handler.setLevel(logging.DEBUG)  # File captures debug info
    logger.addHandler(file_handler)

    # 2. Console Handler (for CLI display context)
    console_handler = logging.StreamHandler()
    console_formatter = logging.Formatter(
        "%(levelname)s - %(message)s"
    )
    console_handler.setFormatter(console_formatter)
    console_handler.setLevel(logging.INFO)  # Console shows info and above
    logger.addHandler(console_handler)

    return logger

# Global logger instance
logger = setup_logger()
