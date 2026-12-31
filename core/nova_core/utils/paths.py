# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""Where the project keeps its models, data and settings."""
from pathlib import Path

PROJECT_ROOT = Path(__file__).absolute().parents[3]
CONFIG_DIR = PROJECT_ROOT / "config"
WEB_DIR = PROJECT_ROOT / "web"


# Functions, so a caller's tests can point one module at another folder.

def get_project_root() -> Path:
    return PROJECT_ROOT


def get_models_dir() -> Path:
    return PROJECT_ROOT / "models"


def get_data_dir() -> Path:
    return PROJECT_ROOT / "data"


def get_config_dir() -> Path:
    return CONFIG_DIR
