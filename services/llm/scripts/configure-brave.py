#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Store the Brave Search API subscription key locally without echoing it or invoking a shell."""
from _secret_env import store_secret

store_secret(
    env_file="brave.env",
    variable="NOVA_BRAVE_API_KEY",
    prompt="Brave Search API 金鑰（隱藏輸入；留白取消）：",
    is_valid=lambda key: not any(c.isspace() or c in "\"'=" for c in key) and len(key) <= 200,
    invalid_message="金鑰格式不正確。",
    done_message="已寫入 config/brave.env（僅擁有者可讀寫，已排除 Git）。服務將於下次搜尋讀取，無需重啟。",
)
