# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Modified by HongXian0903, 2026. See LICENSE and NOTICE.

"""路徑解析工具"""
import os
from pathlib import Path

# 專案根目錄
PROJECT_ROOT = Path(__file__).absolute().parents[3]

# 各資源目錄
MODELS_DIR = PROJECT_ROOT / "models"
DATA_DIR = PROJECT_ROOT / "data"
ASSETS_DIR = PROJECT_ROOT / "assets"
WEB_DIR = PROJECT_ROOT / "web"
CONFIG_DIR = PROJECT_ROOT / "config"


def get_project_root() -> Path:
    """獲取專案根目錄"""
    return PROJECT_ROOT


def get_models_dir() -> Path:
    """獲取模型目錄"""
    return MODELS_DIR


def get_data_dir() -> Path:
    """獲取資料目錄"""
    return DATA_DIR


def get_config_dir() -> Path:
    """獲取配置目錄"""
    return CONFIG_DIR

