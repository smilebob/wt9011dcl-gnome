"""
Centralized Dual Logging Subsystem for WT9011DCL GNOME Application.

Provides a unified logger that outputs formatted log messages simultaneously to:
1. Standard Console Output (sys.stdout) for terminal debugging.
2. System & Project Log Files (~/.local/share/wt9011dcl-gnome/app.log & project app.log).

Author: Antigravity AI Team
License: GPLv3
"""

import logging
import os
import sys
from typing import Optional

LOG_FORMAT = "[%(asctime)s] [%(levelname)-5s] [%(name)s:%(lineno)d] %(message)s"
DATE_FORMAT = "%H:%M:%S"


def setup_logging(level: int = logging.INFO) -> logging.Logger:
    """Configures centralized root logging with StreamHandler and FileHandlers.

    Args:
        level: Logging verbosity level (default: logging.INFO).

    Returns:
        The configured root logger instance for 'wt9011dcl'.
    """
    root_logger = logging.getLogger("wt9011dcl")
    root_logger.setLevel(level)

    # Avoid duplicate handlers if setup_logging is invoked multiple times
    if root_logger.handlers:
        return root_logger

    formatter = logging.Formatter(fmt=LOG_FORMAT, datefmt=DATE_FORMAT)

    # 1. Console Output Handler (stdout)
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(level)
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    # 2. Local User Data Directory Log File (~/.local/share/wt9011dcl-gnome/app.log)
    user_data_dir = os.path.expanduser("~/.local/share/wt9011dcl-gnome")
    os.makedirs(user_data_dir, exist_ok=True)
    user_log_path = os.path.join(user_data_dir, "app.log")

    try:
        user_file_handler = logging.FileHandler(user_log_path, encoding="utf-8")
        user_file_handler.setLevel(level)
        user_file_handler.setFormatter(formatter)
        root_logger.addHandler(user_file_handler)
    except Exception as err:
        sys.stderr.write(f"Warning: Unable to open log file at {user_log_path}: {err}\n")

    # 3. Local Workspace Directory Log File (app.log in project root)
    project_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    project_log_path = os.path.join(project_dir, "app.log")
    try:
        project_file_handler = logging.FileHandler(project_log_path, encoding="utf-8")
        project_file_handler.setLevel(level)
        project_file_handler.setFormatter(formatter)
        root_logger.addHandler(project_file_handler)
    except Exception as err:
        sys.stderr.write(f"Warning: Unable to open log file at {project_log_path}: {err}\n")

    root_logger.info("=== Démarre de l'application WT9011DCL Moniteur ===")
    root_logger.info(f"Fichier de log système: {user_log_path}")
    root_logger.info(f"Fichier de log projet:  {project_log_path}")

    return root_logger


def get_logger(module_name: str) -> logging.Logger:
    """Returns a child logger tied to the parent 'wt9011dcl' namespace.

    Args:
        module_name: Name of the child module (e.g. 'protocol', 'ble', 'ui').

    Returns:
        logging.Logger instance prefixed with 'wt9011dcl.<module_name>'.
    """
    return logging.getLogger(f"wt9011dcl.{module_name}")
