#!/usr/bin/env python3
# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Validate the checked-in Nova Avatar project contract and optional services.

The default check is offline and leaves no artifacts behind. ``--smoke`` adds
real calls to the configured OpenAI-compatible LLM endpoint and Edge TTS. Use
``--output`` only when a generated Edge TTS MP3 should be retained.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config.loader import load_config


ROOT = Path(__file__).resolve().parent.parent
OK, FAIL = "\033[32m✓\033[0m", "\033[31m✗\033[0m"
REQUIRED_FILES = {
    "LICENSE": ("Apache License",),
    "NOTICE": ("Kedreamix", "Linly-Talker-Stream", "LiveTalking"),
    "THIRD_PARTY_NOTICES.md": (
        "MuseTalk",
        "Wav2Lip",
        "Research / Non-commercial",
        "Silero VAD",
        "CWA OpenData",
        "BGE-M3",
        "Haystack",
        "Qdrant",
        "pypdf",
        "python-docx",
    ),
    "third_party/licenses/MuseTalk-LICENSE.txt": (),
    "third_party/licenses/Wav2Lip-NON-COMMERCIAL-NOTICE.txt": (),
    "docs/models.md": ("Gemma-4-E2B", "whisper-small", "Silero VAD", "BGE-M3", "Haystack", "Qdrant", "CWA OpenData"),
    "docs/software-stack.md": ("Nova Avatar Software Stack", "commercial-release-checklist.md"),
    "docs/commercial-release-checklist.md": (
        "內部 POC 試用",
        "對外商業銷售",
        "Blocking",
        "Edge TTS",
        "musetalk_1",
        "Silero VAD",
        "BGE-M3",
        "Haystack",
        "Qdrant",
        "CWA OpenData",
        "Wav2Lip",
    ),
    "docs/source-attribution-audit.md": ("Source Attribution Audit",),
    "docs/current-project-workflow.md": ("Current Project Workflow", "清除過往工作項目"),
}
REQUIRED_MODULES = ("openai", "edge_tts", "yaml")
RUNTIME_MODULES = {
    "funasr": ("funasr",),
    "musetalk": ("einops", "ffmpeg"),
    "matcha": ("sherpa_onnx",),
}


def _fail(message: str) -> None:
    raise RuntimeError(f"{FAIL} {message}")


def check_config(config_file: str | None):
    cfg = load_config(config_file)
    source = config_file or "config/config.yaml"
    print(f"{OK} 設定載入: {source}")
    print(f"    Avatar: {cfg.model.type} / {cfg.model.avatar_id}")
    print(f"    STT   : {cfg.asr.type} / {cfg.asr.model_size}")
    print(f"    VAD   : {cfg.vad.type} / {'enabled' if cfg.vad.enabled else 'disabled'}")
    print(f"    LLM   : {cfg.llm.provider} / {cfg.llm.model} @ {cfg.llm.base_url}")
    print(f"    TTS   : {cfg.tts.type} / {cfg.tts.ref_file}")
    return cfg


def check_project_contract() -> None:
    """Check stable, offline release prerequisites without contacting services."""
    for relative, required_text in REQUIRED_FILES.items():
        path = ROOT / relative
        if not path.is_file():
            _fail(f"缺少必要專案檔案: {relative}")
        text = path.read_text(encoding="utf-8") if required_text else ""
        missing = [value for value in required_text if value not in text]
        if missing:
            _fail(f"{relative} 缺少必要內容: {', '.join(missing)}")

    missing_modules = [name for name in REQUIRED_MODULES if importlib.util.find_spec(name) is None]
    if missing_modules:
        _fail(f"缺少已宣告的 Python 依賴: {', '.join(missing_modules)}")
    print(f"{OK} 品牌、授權與 release 文件契約正常")
    print(f"{OK} 核心 Python 整合依賴可匯入")


def check_no_tracked_secrets(root: Path = ROOT) -> None:
    """Reject tracked credential files or private-key/API-token secrets in Git."""
    if not (root / ".git").exists():
        return
    proc = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=root,
        capture_output=True,
        check=False,
    )
    if proc.returncode != 0:
        return
    tracked = [
        item.decode("utf-8", errors="replace")
        for item in proc.stdout.split(b"\0")
        if item
    ]
    forbidden_exact = {
        "config/runtime_overrides.yaml",
        "config/ragflow_settings.yaml",
        "config/knowledge_settings.yaml",
    }
    secret_patterns = (
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
        re.compile(r"\bAIza[0-9A-Za-z_-]{30,}\b"),
        re.compile(r"\b(?:ghp|gho|ghu|ghs)_[0-9A-Za-z]{20,}\b"),
        re.compile(r"\bgithub_pat_[0-9A-Za-z_]{20,}\b"),
        re.compile(r"\bsk-[0-9A-Za-z]{20,}\b"),
    )
    for rel in tracked:
        norm = rel.replace("\\", "/")
        name = Path(norm).name
        if norm in forbidden_exact:
            _fail(f"禁止追蹤執行期秘密或覆蓋檔案: {norm}")
        if (name == ".env" or norm.endswith(".env")) and not norm.endswith(".env.example"):
            _fail(f"禁止追蹤 .env 憑證檔案: {norm}")
        if norm.startswith("config/") and norm.endswith(".json"):
            _fail(f"禁止追蹤 config/ 下之憑證 JSON 檔案: {norm}")
        if norm.startswith("secrets/") or any(
            marker in name.lower()
            for marker in ("service-account", "service_account", "-credentials", "_credentials")
        ) and name.lower().endswith(".json"):
            _fail(f"禁止追蹤憑證檔案: {norm}")
        if norm.startswith("tests/") or norm.startswith(".scratch/"):
            continue
        file_path = root / norm
        if not file_path.is_file():
            continue
        try:
            content = file_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        for pattern in secret_patterns:
            if pattern.search(content):
                _fail(f"偵測到疑似 API key 或私鑰內容於已追蹤檔案: {norm}")
    print(f"{OK} Git 追蹤檔案無外洩憑證或 API key")


def check_selected_runtime_dependencies(cfg) -> None:
    """Ensure the engines selected by the effective config have their modules."""
    required = set(RUNTIME_MODULES.get(cfg.asr.type, ()))
    required.update(RUNTIME_MODULES.get(cfg.model.type, ()))
    required.update(RUNTIME_MODULES.get(cfg.tts.type, ()))
    missing = sorted(name for name in required if importlib.util.find_spec(name) is None)
    if missing:
        extras = []
        if cfg.asr.type == "funasr":
            extras.append("uv sync --extra funasr")
        if cfg.model.type == "musetalk":
            extras.append("uv sync --extra musetalk")
        if cfg.tts.type == "matcha":
            extras.append('uv pip install -e ".[matcha]"')
        _fail(
            "目前設定所選引擎缺少依賴: "
            f"{', '.join(missing)}。執行：{'；'.join(extras)}"
        )
    if required:
        print(f"{OK} 目前 ASR／TTS／Avatar 引擎依賴可匯入")


def check_commercial_profile() -> None:
    profile = ROOT / "config/config_commercial.yaml"
    raw = profile.read_text(encoding="utf-8").lower()
    for forbidden in ("wav2lip", "lfm2.5", "qwen3.5"):
        if forbidden in raw:
            _fail(f"commercial review profile 不得包含受限或未稽核項目: {forbidden}")

    previous_override = os.environ.get("NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED")
    os.environ["NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED"] = "0"
    try:
        cfg = load_config(str(profile))
    finally:
        if previous_override is None:
            os.environ.pop("NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED", None)
        else:
            os.environ["NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED"] = previous_override

    if cfg.model.type != "musetalk":
        _fail("commercial review profile 必須選用 musetalk")
    presentation_mode = cfg.model.presentation_modes.get(cfg.model.avatar_id)
    if presentation_mode != "prerecorded":
        _fail(
            "commercial review profile Phase A 基線必須將 "
            f"{cfg.model.avatar_id!r} 設為 prerecorded 呈現（目前為 {presentation_mode!r}）"
        )
    if cfg.asr.type != "whisper" or cfg.asr.model_size != "small":
        _fail(
            "commercial review profile 必須選用 whisper / small "
            f"（目前為 {cfg.asr.type!r} / {cfg.asr.model_size!r}）"
        )
    if cfg.llm.provider != "llamacpp" or cfg.llm.model != "gemma-4-E2B_q4_0-it":
        _fail(
            "commercial review profile 必須選用 llamacpp / gemma-4-E2B_q4_0-it "
            f"（目前為 {cfg.llm.provider!r} / {cfg.llm.model!r}）"
        )
    print(
        f"{OK} 商業審查設定檔基線正常 "
        f"({cfg.model.type}:{presentation_mode} / {cfg.asr.type}:{cfg.asr.model_size} / {cfg.llm.provider}:{cfg.llm.model})"
    )


def check_llm_smoke(cfg) -> str:
    from openai import OpenAI

    client = OpenAI(api_key=cfg.llm.api_key, base_url=cfg.llm.base_url)
    t0 = time.perf_counter()
    stream = client.chat.completions.create(
        model=cfg.llm.model,
        messages=[{"role": "user", "content": "請只回答：Nova Avatar smoke test"}],
        stream=True,
        extra_body=cfg.llm.extra_body or None,
    )
    first, reply = None, ""
    for chunk in stream:
        if chunk.choices and chunk.choices[0].delta.content:
            if first is None:
                first = time.perf_counter() - t0
            reply += chunk.choices[0].delta.content
    if not reply.strip():
        _fail("LLM smoke test 未取得文字回覆")
    first_text = f"{first:.2f}s" if first is not None else "n/a"
    print(f"{OK} {cfg.llm.provider} LLM 串流正常  首字延遲 {first_text}")
    return reply.strip()


def check_edgetts_smoke(cfg, text: str, output: Path | None) -> None:
    import edge_tts

    async def run() -> bytes:
        voices = {voice["ShortName"] for voice in await edge_tts.list_voices()}
        if cfg.tts.ref_file not in voices:
            _fail(f"Edge TTS 找不到語音 {cfg.tts.ref_file}")
        audio = bytearray()
        async for chunk in edge_tts.Communicate(text, cfg.tts.ref_file).stream():
            if chunk["type"] == "audio":
                audio.extend(chunk["data"])
        return bytes(audio)

    audio = asyncio.run(run())
    if not audio:
        _fail("Edge TTS 未產生音訊")
    print(f"{OK} Edge TTS 合成正常  {len(audio) / 1024:.1f} KB")
    if output is not None:
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(audio)
        print(f"    音檔已寫入: {output}")


def check_matcha_smoke(cfg, text: str, output: Path | None) -> None:
    import io
    import wave
    import numpy as np
    from src.tts.factory import create_tts_engine

    frames: list[np.ndarray] = []

    class _SmokeParent:
        def put_audio_frame(self, chunk, datainfo=None):
            del datainfo
            frames.append(np.asarray(chunk, dtype=np.float32))

    engine = create_tts_engine("matcha", cfg, _SmokeParent())
    engine.txt_to_audio((text or "語音設定完成，歡迎使用 Nova Avatar。", {"smoke": True}))
    if not frames:
        _fail("Matcha TTS 未產生音訊")
    pcm = np.concatenate(frames)
    duration = pcm.size / float(engine.sample_rate)
    print(f"{OK} Matcha TTS 合成正常  {duration:.2f}s ({engine.model_paths.model_dir.name})")
    if output is not None:
        buf = io.BytesIO()
        int16_pcm = (np.clip(pcm, -1.0, 1.0) * 32767.0).astype("<i2")
        with wave.open(buf, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(engine.sample_rate)
            wf.writeframes(int16_pcm.tobytes())
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(buf.getvalue())
        print(f"    音檔已寫入: {output}")


def check_tts_smoke(cfg, text: str, output: Path | None) -> None:
    if cfg.tts.type == "edgetts":
        check_edgetts_smoke(cfg, text, output)
        return
    if cfg.tts.type == "matcha":
        check_matcha_smoke(cfg, text, output)
        return
    _fail(
        f"整合 smoke 尚無 {cfg.tts.type!r} 的無副作用 adapter；"
        "請使用該引擎的專用測試或切換到已支援的 edgetts / matcha 後重試"
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", nargs="?", help="YAML 設定檔，預設為 config/config.yaml")
    parser.add_argument("--smoke", action="store_true", help="呼叫目前設定的 LLM 與 TTS")
    parser.add_argument("--output", type=Path, help="僅在 smoke 時寫入生成的 Edge TTS MP3")
    args = parser.parse_args(argv)
    if args.output is not None and not args.smoke:
        parser.error("--output requires --smoke")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    print("=" * 54)
    cfg = check_config(args.config)
    check_project_contract()
    check_no_tracked_secrets()
    check_selected_runtime_dependencies(cfg)
    check_commercial_profile()
    if args.smoke:
        print("-" * 54)
        reply = check_llm_smoke(cfg)
        check_tts_smoke(cfg, reply, args.output)
    print("=" * 54)
    print("全部通過：Nova Avatar 專案檢查正常。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(exc, file=sys.stderr)
        raise SystemExit(1) from exc
