#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Store the existing CWA credential locally without echoing it or invoking a shell."""
from _secret_env import store_secret

store_secret(
    env_file="cwa.env",
    variable="NOVA_CWA_API_KEY",
    prompt="CWA 授權碼（隱藏輸入；留白取消）：",
    is_valid=lambda key: key.startswith("CWA-") and not any(c.isspace() for c in key) and len(key) <= 200,
    invalid_message="授權碼格式不正確。",
    done_message="已寫入 config/cwa.env（僅擁有者可讀寫，已排除 Git）。服務將於下次查詢讀取，無需重啟。",
)
