# Derived from Kedreamix/Linly-Talker-Stream.
# Copyright [Linly-talker-stream@kedreamix].
# Licensed under the Apache License, Version 2.0.
#
# Modified by HongXian0903, 2026.
# See LICENSE and NOTICE for details.
# Based on LiveTalking (C) 2024 LiveTalking@lipku https://github.com/lipku/LiveTalking (Apache-2.0).

"""主啟動檔案"""
import os
import sys
sys.path.append(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

import json
import argparse
import time
from threading import Thread
import torch.multiprocessing as mp

from src.utils.logging import logger
from src.config.loader import load_config
from src.avatars.factory import prepare_avatar_model
from src.server.state import state
from src.server.server import create_app, run_server

EDGE_PREWARM_MAX_ATTEMPTS = 3
EDGE_PREWARM_RETRY_SECONDS = 1.0
ASR_PREWARM_TIMEOUT_SECONDS = 30.0


def _start_asr_prewarm(config) -> Thread | None:
    """Load the shared recognizer while avatar and LLM startup are in flight."""
    if not bool(getattr(getattr(config, "vad", None), "enabled", False)):
        return None

    def warm():
        started = time.monotonic()
        worker.prewarm_ready = False
        try:
            from src.asr.factory import get_asr_engine

            engine = get_asr_engine(
                config.asr.type, model_size=config.asr.model_size, config=config,
            )
            engine.ensure_ready()
            worker.prewarm_ready = True
            logger.info("ASR startup prewarm ready in %.3fs", time.monotonic() - started)
        except Exception as exc:
            logger.warning("ASR startup prewarm failed type=%s", type(exc).__name__)

    worker = Thread(target=warm, name="asr-prewarm", daemon=True)
    worker.start()
    return worker


def _await_asr_prewarm(worker: Thread | None) -> bool:
    if worker is None:
        return True
    worker.join(timeout=ASR_PREWARM_TIMEOUT_SECONDS)
    if worker.is_alive():
        logger.warning("ASR prewarm still running; voice sessions will await preparation")
    return bool(getattr(worker, "prewarm_ready", False))


def _start_melotts_background_locales_prewarm(config) -> Thread | None:
    """Warm remaining MeloTTS locales in background so switching stays instant."""
    if str(getattr(config.tts, "type", "")).strip().lower() != "melotts":
        return None
    from src.config.locale import LOCALE_SPECS
    from src.tts.engines.melo import prewarm_melotts, resolve_melotts_python

    if resolve_melotts_python() is None:
        return None

    def warm_rest():
        for spec in LOCALE_SPECS:
            if spec.default_melotts_voice == "ZH":
                continue
            try:
                prewarm_melotts(voice_name=spec.default_melotts_voice, config=config)
            except Exception as exc:
                logger.debug("Background MeloTTS prewarm skipped for %s: %s", spec.code, exc)

    worker = Thread(target=warm_rest, name="melotts-locales-prewarm", daemon=True)
    worker.start()
    return worker


def _start_edge_tts_prewarm(config) -> Thread | None:
    """Overlap Edge's process-cold network setup with local model loading."""
    if str(getattr(config.tts, "type", "")).strip().lower() != "edgetts":
        return None
    from src.tts.engines.edge import prewarm_edge_tts

    voice = str(getattr(config.tts, "ref_file", "") or "").strip()
    def warm():
        for attempt in range(EDGE_PREWARM_MAX_ATTEMPTS):
            worker.prewarm_ready = prewarm_edge_tts(
                voice, decode_pcm=True,
                keep_connection=bool(getattr(config.tts, "edge_connection_reuse", False)),
            )
            if worker.prewarm_ready:
                return
            if attempt + 1 < EDGE_PREWARM_MAX_ATTEMPTS:
                logger.warning("Edge TTS startup prewarm retry %d/%d", attempt + 2, EDGE_PREWARM_MAX_ATTEMPTS)
                time.sleep(EDGE_PREWARM_RETRY_SECONDS * (attempt + 1))

    worker = Thread(
        target=warm,
        name="edge-tts-prewarm",
        daemon=True,
    )
    worker.start()
    return worker


def _await_edge_tts_prewarm(worker: Thread | None) -> bool:
    if worker is None:
        return True
    from src.tts.engines.edge import EDGE_WARMUP_TIMEOUT_SECONDS

    retry_wait = EDGE_PREWARM_RETRY_SECONDS * sum(range(EDGE_PREWARM_MAX_ATTEMPTS))
    worker.join(timeout=EDGE_WARMUP_TIMEOUT_SECONDS * EDGE_PREWARM_MAX_ATTEMPTS + retry_wait + 1.0)
    if worker.is_alive():
        logger.warning("Edge TTS prewarm did not finish before server startup")
        return False
    return bool(getattr(worker, "prewarm_ready", False))


def _start_melotts_background_locales_prewarm(config) -> Thread | None:
    """Warm remaining MeloTTS locales in background so switching stays instant."""
    if str(getattr(config.tts, "type", "")).strip().lower() != "melotts":
        return None
    from src.config.locale import LOCALE_SPECS
    from src.tts.engines.melo import prewarm_melotts, resolve_melotts_python

    if resolve_melotts_python() is None:
        return None

    def warm_rest():
        for spec in LOCALE_SPECS:
            if spec.default_melotts_voice == "ZH":
                continue
            try:
                prewarm_melotts(voice_name=spec.default_melotts_voice, config=config)
            except Exception as exc:
                logger.debug("Background MeloTTS prewarm skipped for %s: %s", spec.code, exc)

    worker = Thread(target=warm_rest, name="melotts-locales-prewarm", daemon=True)
    worker.start()
    return worker


def _start_melotts_prewarm(config) -> Thread | None:
    """Overlap local MeloTTS model/BERT/CUDA warmup with server startup."""
    if str(getattr(config.tts, "type", "")).strip().lower() != "melotts":
        return None
    from src.tts.engines.melo import prewarm_melotts, resolve_melotts_python

    if resolve_melotts_python() is None:
        return None

    def warm():
        worker.prewarm_ready = prewarm_melotts(config=config)

    worker = Thread(target=warm, name="melotts-startup-prewarm", daemon=True)
    worker.prewarm_ready = False
    worker.start()
    return worker


def _await_melotts_prewarm(worker: Thread | None) -> bool:
    if worker is None:
        return True
    worker.join(timeout=30.0)
    if worker.is_alive():
        logger.warning("MeloTTS prewarm still running; first reply will finish warming")
        return False
    return bool(getattr(worker, "prewarm_ready", False))


def _start_melotts_background_locales_prewarm(config) -> Thread | None:
    """Warm remaining MeloTTS locales in background so switching stays instant."""
    if str(getattr(config.tts, "type", "")).strip().lower() != "melotts":
        return None
    from src.config.locale import LOCALE_SPECS
    from src.tts.engines.melo import prewarm_melotts, resolve_melotts_python

    if resolve_melotts_python() is None:
        return None

    def warm_rest():
        for spec in LOCALE_SPECS:
            if spec.default_melotts_voice == "ZH":
                continue
            try:
                prewarm_melotts(voice_name=spec.default_melotts_voice, config=config)
            except Exception as exc:
                logger.debug("Background MeloTTS prewarm skipped for %s: %s", spec.code, exc)

    worker = Thread(target=warm_rest, name="melotts-locales-prewarm", daemon=True)
    worker.start()
    return worker


def _start_google_voices_prewarm() -> Thread | None:
    """Pre-warm the Google Cloud TTS voice catalog cache in the background."""
    def warm():
        try:
            from src.tts import google_auth
            from src.tts.engines.google import list_google_voices

            if google_auth.credentials_status().get("ready"):
                list_google_voices(refresh=False)
        except Exception as exc:
            logger.debug("Google TTS voice prewarm skipped: %s", exc)

    worker = Thread(target=warm, name="google-voices-prewarm", daemon=True)
    worker.start()
    return worker


def _start_neural_tts_prewarm(config) -> Thread | None:
    """Pre-warm active Chatterbox / MagpieTTS workers in a non-blocking background thread."""
    tts_cfg = getattr(config, "tts", None)
    if tts_cfg is None:
        return None

    main_type = str(getattr(tts_cfg, "type", "") or "").strip().lower()
    main_variant = str(getattr(tts_cfg, "variant", "") or "").strip().lower() or None
    conv_cfg = getattr(config, "conversation", None)
    active_locale = str(getattr(conv_cfg, "locale", "") or "zh-TW").strip() or "zh-TW"
    overrides = getattr(tts_cfg, "locale_overrides", None)
    if not isinstance(overrides, dict):
        overrides = {}

    jobs: list[tuple[str, str | None, str | None, str | None]] = []
    seen_engines: set[str] = set()

    if main_type == "chatterbox":
        seen_engines.add("chatterbox")
        jobs.append(
            (
                "chatterbox",
                main_variant or "multilingual",
                "en-US" if main_variant == "turbo" else active_locale,
                None,
            )
        )
    elif main_type == "magpietts":
        seen_engines.add("magpietts")
        jobs.append(("magpietts", None, active_locale, None))

    for loc, entry in overrides.items():
        if not isinstance(entry, dict):
            continue
        ov_type = str(entry.get("type") or "").strip().lower()
        if ov_type not in {"chatterbox", "magpietts"} or ov_type in seen_engines:
            continue
        seen_engines.add(ov_type)
        ov_variant = str(entry.get("variant") or "").strip().lower() or None
        ov_voice = str(entry.get("ref_file") or entry.get("voice") or "").strip() or None
        jobs.append((ov_type, ov_variant, str(loc), ov_voice))

    if not jobs:
        return None

    from src.tts.engines.chatterbox import prewarm_chatterbox_tts, resolve_chatterbox_python
    from src.tts.engines.magpie import prewarm_magpietts, resolve_magpietts_runtime

    runnable: list[tuple[str, str | None, str | None, str | None]] = []
    for eng, var, loc, voice in jobs:
        if eng == "chatterbox" and resolve_chatterbox_python() is not None:
            runnable.append((eng, var, loc, voice))
        elif eng == "magpietts" and resolve_magpietts_runtime() is not None:
            runnable.append((eng, var, loc, voice))

    if not runnable:
        return None

    def warm():
        for eng, var, loc, voice in runnable:
            try:
                if eng == "chatterbox":
                    prewarm_chatterbox_tts(config, variant=var, locale=loc, voice=voice)
                elif eng == "magpietts":
                    prewarm_magpietts(config, locale=loc, voice=voice)
            except Exception as exc:
                logger.warning("Background neural TTS prewarm failed (%s): %s", eng, exc)

    worker = Thread(target=warm, name="neural-tts-startup-prewarm", daemon=True)
    worker.start()
    return worker


def _start_llamacpp_server_boot(config) -> tuple[Thread, dict] | None:
    """Start llama-server in parallel with avatar model preparation."""
    if getattr(config.llm, "provider", "") != "llamacpp":
        return None

    outcome: dict = {}

    def launch():
        try:
            from src.llm.llamacpp import ensure_server

            logger.info("正在啟動 llama-server: %s", config.llm.model)
            outcome["base_url"] = ensure_server(
                config.llm.model,
                extra_dir=getattr(config.llm, "llamacpp_dir", "") or "",
                host=getattr(config.llm, "llamacpp_host", "127.0.0.1") or "127.0.0.1",
                port=int(getattr(config.llm, "llamacpp_port", 8080) or 8080),
                ctx=int(getattr(config.llm, "llamacpp_ctx", 8192) or 8192),
                threads=int(getattr(config.llm, "llamacpp_threads", 0) or 0),
            )
        except Exception as exc:
            outcome["error"] = exc

    worker = Thread(target=launch, name="llamacpp-boot", daemon=True)
    worker.start()
    return worker, outcome


def main():
    """主啟動函式"""
    # 設定 multiprocessing 啟動方式
    try:
        mp.set_start_method('spawn')
    except RuntimeError:
        pass
    
    # 解析命令列引數
    parser = argparse.ArgumentParser()
    parser.add_argument(
        '--config', 
        type=str, 
        default="config/config.yaml",
        help="path to config file (e.g., config/config.yaml)"
    )
    args = parser.parse_args()
    
    # 載入配置
    state.config_path = args.config
    state.config = load_config(config_file=args.config)
    from src.server.presentation_jobs import recover_pending
    recover_pending()
    logger.info(f"已載入配置: {state.config}")
    from src.scene.service import SceneError, scene_service
    from src.avatars.presentation import mode

    try:
        scene_options = {"preview_only": True} if mode(state.config) == "prerecorded" else {}
        scene_service.select(getattr(state.config.stage, "background_id", ""), **scene_options)
    except SceneError as exc:
        logger.warning("未能載入已選舞台背景：%s", exc)
        state.config.stage.background_id = ""
    edge_tts_prewarm = _start_edge_tts_prewarm(state.config)
    melotts_prewarm = _start_melotts_prewarm(state.config)
    asr_prewarm = _start_asr_prewarm(state.config)

    # The llama.cpp child belongs to this backend when ensure_server starts it;
    # register termination cleanup before model loading so even Ctrl-C during
    # startup cannot leave the GPU process behind.
    from src.llm.llamacpp import install_shutdown_handlers

    install_shutdown_handlers()
    llamacpp_boot = _start_llamacpp_server_boot(state.config)
    _start_google_voices_prewarm()
    
    # 載入自定義影片配置
    state.config.customopt = []
    if state.config.custom_video.config_path:
        with open(state.config.custom_video.config_path, 'r') as file:
            state.config.customopt = json.load(file)
    
    # 數字人可在設定裡切換；啟動時只預載「已選且素材齊全」的角色
    from src.avatars.catalog import avatar_bootable

    engine = state.config.model.type
    avatar_id = state.config.model.avatar_id
    bootable, reason = avatar_bootable(engine, avatar_id)
    from src.avatars.presentation import mode, snapshot
    if mode(state.config) == "prerecorded":
        presentation = snapshot(state.config)
        bootable, reason = presentation["ready"], presentation["reason"]
    if bootable:
        logger.info(f"正在載入數字人: {engine} / {avatar_id}")
        try:
            state.model, state.avatar = prepare_avatar_model(state.config)
            state.model_ready = True
            logger.info("數字人載入完成")
        except Exception:
            logger.exception("啟動時載入數字人失敗，服務仍會啟動，請到設定中重新選擇")
            state.model = None
            state.avatar = None
            state.model_ready = False
    else:
        logger.warning(f"啟動時不預載數字人：{reason}。請開啟設定選擇引擎與角色。")
        state.model_ready = False
    
    # 等待背景啟動的 llama-server 就緒，避免對話 Connection refused
    if llamacpp_boot is not None:
        worker, outcome = llamacpp_boot
        worker.join()
        if "error" in outcome:
            try:
                raise outcome["error"]
            except Exception:
                logger.exception("啟動 llama-server 失敗，對話時會再試一次")
        elif outcome.get("base_url"):
            state.config.llm.base_url = outcome["base_url"]
            logger.info("llama-server 已就緒: %s", state.config.llm.base_url)

    # Do not announce readiness while the first Edge connection is still cold.
    edge_ready = _await_edge_tts_prewarm(edge_tts_prewarm)

    from src.llm.prewarm import prewarm_local_llm

    llm_ready = prewarm_local_llm(state.config)
    _await_melotts_prewarm(melotts_prewarm)
    _start_melotts_background_locales_prewarm(state.config)
    _await_asr_prewarm(asr_prewarm)
    _start_neural_tts_prewarm(state.config)
    state.reply_prewarm_ready = edge_ready and llm_ready
    if not state.reply_prewarm_ready:
        logger.warning("Reply prewarm incomplete; conversation is not ready")

    # 建立並執行應用
    app = create_app()
    run_server(app, state.config)


if __name__ == '__main__':
    main()
