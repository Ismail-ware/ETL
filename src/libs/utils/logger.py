"""Logging configuration."""
import logging
import sys
from pathlib import Path
from logging.handlers import RotatingFileHandler
from typing import Any


def setup_logging(config_obj: Any) -> logging.Logger:
    """
    Configure structured logging for the pipeline using the provided config object.
    
    Args:
        config_obj: The initialized ConfigReader instance.
        
    Returns:
        Configured logger instance
    """
    
    # 1. Access settings from the passed config object
    LOG_LEVEL_STR = config_obj.get('logging.level', 'INFO').upper()
    LOG_FILE = Path(config_obj.get('logging.file', 'pipeline.log'))
    
    # Convert string level to logging constant
    LOG_LEVEL = getattr(logging, LOG_LEVEL_STR, logging.INFO)

    # Create logger
    logger = logging.getLogger('pipeline')
    logger.setLevel(LOG_LEVEL)
    
    # Avoid duplicate handlers
    if logger.handlers:
        return logger
    
    # Console handler
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(LOG_LEVEL)
    console_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    console_handler.setFormatter(console_formatter)
    
    # File handler with rotation
    # Ensure log directory exists
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    
    file_handler = RotatingFileHandler(
        LOG_FILE,
        maxBytes=10*1024*1024,  # 10 MB
        backupCount=5
    )
    # Often, file logs are set to DEBUG to capture everything
    file_handler.setLevel(logging.DEBUG) 
    file_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s',
        datefmt='%Y-%m-%d %H:%M:%S'
    )
    file_handler.setFormatter(file_formatter)
    
    # Add handlers
    logger.addHandler(console_handler)
    logger.addHandler(file_handler)

    # Prevent logs from being propagated to the root logger (avoid duplicates)
    logger.propagate = False
    
    return logger