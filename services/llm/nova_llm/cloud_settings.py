# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Persistent console-managed credentials and disclosure settings for listed endpoints."""
from __future__ import annotations

import json
import os
import stat
import tempfile
from threading import RLock

from nova_core.utils.paths import CONFIG_DIR

BUILTINS = {
    "anthropic-claude": ("claude", "https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
    "openai-gpt": ("openai-gpt", "https://api.openai.com/v1", "OPENAI_API_KEY"),
    "google-gemini": ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "nvidia-nim": ("nim", "https://integrate.api.nvidia.com/v1", "NVIDIA_API_KEY"),
}
CLOUD_PROVIDERS = frozenset({"openai", *(item[0] for item in BUILTINS.values())})


class CloudSettingsError(ValueError):
    pass


class CloudSettings:
    def __init__(self, path):
        self.path = path
        self.lock = RLock()
        self.records = None

    @staticmethod
    def identity(endpoint):
        return [endpoint.provider, endpoint.base_url]

    def _load(self):
        if self.records is not None:
            return self.records
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            self.records = {}
            return self.records
        except OSError:
            raise CloudSettingsError("無法安全讀取回答模型金鑰設定") from None
        try:
            with os.fdopen(fd, encoding="utf-8") as source:
                mode = os.fstat(source.fileno()).st_mode
                if not stat.S_ISREG(mode) or mode & 0o077:
                    raise CloudSettingsError("回答模型金鑰設定必須是僅限擁有者存取的檔案")
                records = json.load(source)
        except (OSError, ValueError):
            raise CloudSettingsError("無法安全讀取回答模型金鑰設定") from None
        if not isinstance(records, dict):
            raise CloudSettingsError("回答模型金鑰設定格式不正確")
        self.records = records
        return records

    def get(self, endpoint):
        with self.lock:
            record = self._load().get(endpoint.name)
            if isinstance(record, dict) and record.get("identity") == self.identity(endpoint):
                return dict(record)
            return {}

    def update(self, endpoint, **patch):
        with self.lock:
            record = {**self.get(endpoint), **patch, "identity": self.identity(endpoint)}
            records = {**self._load(), endpoint.name: record}
            temp = None
            try:
                if self.path.is_symlink():
                    raise CloudSettingsError("回答模型金鑰設定不可使用符號連結")
                fd, temp = tempfile.mkstemp(prefix=".llm-cloud-", suffix=".env", dir=self.path.parent)
                with os.fdopen(fd, "w", encoding="utf-8") as destination:
                    json.dump(records, destination, ensure_ascii=False)
                    destination.flush()
                    os.fsync(destination.fileno())
                os.replace(temp, self.path)
            except OSError:
                raise CloudSettingsError("無法儲存回答模型金鑰設定") from None
            finally:
                if temp is not None:
                    try:
                        os.unlink(temp)
                    except FileNotFoundError:
                        pass
            self.records = records
            return record


cloud_settings = CloudSettings(CONFIG_DIR / "llm_cloud.env")
