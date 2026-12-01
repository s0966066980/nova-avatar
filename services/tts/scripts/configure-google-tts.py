#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Configure server-side Google Cloud Text-to-Speech credentials into config/google_tts.env."""

from __future__ import annotations

import getpass
import os
import tempfile
from pathlib import Path

DEFAULT_ENV_PATH = Path(__file__).resolve().parents[3] / "config" / "google_tts.env"


def _validate_value(mode: str, value: str) -> str:
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("已取消，原設定未變更。")
    if mode == "credentials":
        if any(ch in cleaned for ch in ("\n", "\r", "\"", "'", "=")):
            raise ValueError("憑證路徑格式不正確。")
        candidate = Path(cleaned)
        if candidate.is_symlink():
            raise ValueError("憑證路徑不可為符號連結（symlink）。")
        return cleaned
    if mode == "api_key":
        if any(c.isspace() or c in "\"'=" for c in cleaned) or len(cleaned) > 200:
            raise ValueError("金鑰格式不正確。")
        return cleaned
    raise ValueError(f"不支援的設定模式：{mode!r}")


def write_google_tts_env(env_path: Path, *, mode: str, value: str) -> None:
    """Atomically write Google Cloud TTS credentials to env_path with chmod 600."""
    if env_path.is_symlink():
        raise ValueError("config/google_tts.env 不可為符號連結（symlink）。")
    cleaned = _validate_value(mode, value)
    env_var = "NOVA_GOOGLE_TTS_CREDENTIALS" if mode == "credentials" else "NOVA_GOOGLE_TTS_API_KEY"
    env_path.parent.mkdir(parents=True, exist_ok=True)
    temporary: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=env_path.parent,
            delete=False,
        ) as handle:
            os.fchmod(handle.fileno(), 0o600)
            handle.write(f"{env_var}={cleaned}\n")
            temporary = handle.name
        os.replace(temporary, env_path)
    except Exception:
        if temporary:
            Path(temporary).unlink(missing_ok=True)
        raise


def main(env_path: Path = DEFAULT_ENV_PATH) -> int:
    print("請選擇 Google Cloud TTS 伺服器端憑證設定方式：")
    print("  1) Service Account JSON 檔案路徑（建議，寫入 NOVA_GOOGLE_TTS_CREDENTIALS）")
    print("  2) API 金鑰（向下相容備援，寫入 NOVA_GOOGLE_TTS_API_KEY）")
    choice = input("請輸入選項 [1/2]（預設 1）：").strip() or "1"

    if choice == "1":
        raw_path = input("Service Account JSON 檔案路徑（留白取消）：").strip()
        if not raw_path:
            print("已取消，原設定未變更。")
            return 0
        try:
            write_google_tts_env(env_path, mode="credentials", value=raw_path)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    elif choice == "2":
        key = getpass.getpass("Google Cloud TTS API 金鑰（隱藏輸入；留白取消）：").strip()
        if not key:
            print("已取消，原設定未變更。")
            return 0
        try:
            write_google_tts_env(env_path, mode="api_key", value=key)
        except ValueError as exc:
            raise SystemExit(str(exc)) from exc
    else:
        raise SystemExit("無效選項，已取消。")

    print("已寫入 config/google_tts.env（僅擁有者可讀寫，已排除 Git）。服務將於下次合成讀取，無需重啟。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
