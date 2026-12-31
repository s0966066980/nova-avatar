# Derived from Kedreamix/Linly-Talker-Stream.
# Copyright [Linly-talker-stream@kedreamix].
# Licensed under the Apache License, Version 2.0.
#
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE for details.
# Originally based on LiveTalking (C) 2024 LiveTalking@lipku https://github.com/lipku/LiveTalking (Apache-2.0).

"""The backend's entry point: load the services and models, then serve.

``python -m nova_core.server.app --config config/config.yaml``
"""
from __future__ import annotations

import argparse
import logging
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Thread
from typing import TYPE_CHECKING, Any

from nova_core.config.loader import load_config
from nova_core.server.server import FrontendNotBuilt, create_app, require_frontend, run_server
from nova_core.server.state import state
from nova_core.utils.logging import logger
from nova_core.utils.memory import settle_heap

if TYPE_CHECKING:
    from nova_contracts.tts import TtsService

EDGE_PREWARM_MAX_ATTEMPTS = 3
EDGE_PREWARM_RETRY_SECONDS = 1.0
# Each startup Edge warm-up attempt gives up after this long.
EDGE_PREWARM_TIMEOUT_SECONDS = 15.0


def _log_to_console() -> None:
    """Print every module's INFO records; the daily file holds only the nova logger's."""
    console = logging.StreamHandler(sys.stdout)
    console.setLevel(logging.INFO)
    logging.basicConfig(level=logging.INFO, handlers=[console], datefmt="[%d/%b/%Y %H:%M:%S]",
                        format="%(asctime)s %(levelname)s - %(message)s")


# ------------------------------------------------------------------ Edge warm-up


class _EdgePrewarm(Thread):
    """Prepares the Edge voice while the local models load; ``prewarm_ready`` is the result."""

    def __init__(self, tts: "TtsService", preparation: Any) -> None:
        super().__init__(name="edge-tts-prewarm", daemon=True)
        self._tts = tts
        self._preparation = preparation
        self.prewarm_ready = False

    def run(self) -> None:
        from nova_contracts.tts import TtsError

        for attempt in range(1, EDGE_PREWARM_MAX_ATTEMPTS + 1):
            try:
                self._tts.prepare_voice(self._preparation)
                self.prewarm_ready = True
                return
            except TtsError:
                if attempt < EDGE_PREWARM_MAX_ATTEMPTS:
                    time.sleep(EDGE_PREWARM_RETRY_SECONDS * attempt)


def _start_edge_tts_prewarm(config: Any, tts: "TtsService") -> _EdgePrewarm | None:
    """Overlap Edge's process-cold network setup with local model loading."""
    enabled = getattr(getattr(config, "app", None), "prewarm", True)
    if not enabled or str(getattr(config.tts, "type", "")).strip().lower() != "edgetts":
        return None
    from nova_contracts.tts import VoicePreparation
    from nova_tts.config_section import voice

    worker = _EdgePrewarm(tts, VoicePreparation(
        voice=voice(config.tts), timeout_seconds=EDGE_PREWARM_TIMEOUT_SECONDS))
    worker.start()
    return worker


def _await_edge_tts_prewarm(worker: _EdgePrewarm | None) -> bool:
    if worker is None:
        return True
    # Every attempt and the pauses between them, and a second to spare.
    worker.join(timeout=EDGE_PREWARM_TIMEOUT_SECONDS * EDGE_PREWARM_MAX_ATTEMPTS + EDGE_PREWARM_RETRY_SECONDS * 3 + 1.0)
    if worker.is_alive():
        logger.warning("Edge TTS prewarm did not finish before server startup")
        return False
    return worker.prewarm_ready


# ----------------------------------------------------------------------- services


def _create_services(config: Any, config_path: str) -> None:
    """Build the layers' services; none loads a model yet."""
    from nova_contracts.common import ServiceError
    from nova_contracts.stt import SttEngineSettings
    from nova_core.profiles.coordinator import adopt_saved_main_voice, profiles_path
    from nova_llm.adapter import create_llm_service
    from nova_render.adapter import create_avatar_service
    from nova_stt.adapter import create_stt_service
    from nova_tts.adapter import create_tts_service
    from nova_tts.config_section import engine_settings

    asr = config.asr
    state.stt = create_stt_service(SttEngineSettings(
        engine=asr.type, model_size=asr.model_size, device=asr.device))
    # One adapter is both the TTS service and its in-process runtime.
    state.tts = state.tts_runtime = create_tts_service(engine_settings(config))
    # Prewarm and start the main role's voice, not the configuration file's.
    adopt_saved_main_voice(config, profiles_path(config_path))
    logger.info("已載入配置: %s", config)
    state.avatar_service = create_avatar_service()
    try:
        state.avatar_service.select_background(getattr(config.stage, "background_id", ""))
    except ServiceError as exc:
        logger.warning("未能載入已選舞台背景：%s", exc)
        config.stage.background_id = ""
    # The llama.cpp child belongs to this backend when the LLM service starts
    # it; the service registers termination cleanup before model loading so
    # even Ctrl-C during startup cannot leave the GPU process behind.
    state.llm = create_llm_service()


# ------------------------------------------------------------------------- models


def _start_local_llm() -> None:
    """Launch llama-server when it is the selected LLM, so turns never hit Connection refused."""
    llm = state.config.llm
    if getattr(llm, "provider", "") != "llamacpp":
        return
    try:
        from nova_llm.config_section import local_server_settings

        logger.info("正在啟動 llama-server: %s", llm.model)
        llm.base_url = state.llm.start_local_server(local_server_settings(llm)).base_url
        logger.info("llama-server 已就緒: %s", llm.base_url)
    except Exception:
        # The console must stay reachable to change the model or free VRAM.
        logger.exception("啟動 llama-server 失敗，對話時會再試一次")


def _load_startup_avatar() -> None:
    """Preload the selected avatar only when its engine and assets are complete."""
    engine, avatar_id = state.config.model.type, state.config.model.avatar_id
    state.model_ready = False
    check = state.avatar_service.bootable(engine, avatar_id)
    if not check.bootable:
        logger.warning("啟動時不預載數字人：%s。請開啟設定選擇引擎與角色。", check.reason)
        return
    logger.info("正在載入數字人: %s / %s", engine, avatar_id)
    try:
        state.model, state.avatar = state.avatar_service.prepare_model(state.config)
    except Exception:
        logger.exception("啟動時載入數字人失敗，服務仍會啟動，請到設定中重新選擇")
        state.model = state.avatar = None
        return
    state.model_ready = True
    logger.info("數字人載入完成")


def _warm_dialogue() -> dict[str, bool | None]:
    """Run the first prompt and the first recognition now, so no visitor's first turn pays for them."""
    config = state.config
    ready: dict[str, bool | None] = {"local_llm": None, "speech_input": None}
    if not config.app.prewarm:
        return ready
    if config.llm.provider == "llamacpp":
        from nova_contracts.llm import PrewarmRequest
        from nova_llm.config_section import llm_settings, reply_rules

        ready["local_llm"] = state.llm.prewarm(PrewarmRequest(
            settings=llm_settings(config), rules=reply_rules(config))).ready
    if config.vad.enabled:
        from nova_core.server.speech_prewarm import prewarm_speech_input

        ready["speech_input"] = prewarm_speech_input(config, state.stt)
    return ready


def _load_startup_models() -> dict[str, bool | None]:
    """Load every local model; whether each warm-up succeeded."""
    # llama-server sizes its GPU offload from the VRAM free at launch. Start it
    # before MuseTalk/TensorRT claim memory so every layer fits on the GPU.
    _start_local_llm()
    # The avatar takes the longest and shares nothing with the dialogue models.
    with ThreadPoolExecutor(1, thread_name_prefix="dialogue-prewarm") as pool:
        warming = pool.submit(_warm_dialogue)
        _load_startup_avatar()
        return warming.result()


def _avatar_prewarm_status(enabled: bool) -> bool | None:
    """Whether the preloaded real-time avatar is ready; None when not prewarmed."""
    return state.model_ready if enabled and state.config.model.type == "musetalk" else None


def main() -> None:
    _log_to_console()
    parser = argparse.ArgumentParser(description="Nova Avatar backend")
    parser.add_argument("--config", default="config/config.yaml", help="configuration file")
    args = parser.parse_args()
    # Fail before loading models: without web/dist there is no console or stage.
    try:
        frontend = require_frontend()
    except FrontendNotBuilt as exc:
        raise SystemExit(str(exc)) from None

    state.config_path = args.config
    state.config = load_config(config_file=args.config)
    _create_services(state.config, args.config)
    edge = _start_edge_tts_prewarm(state.config, state.tts)
    dialogue = _load_startup_models()
    edge_ready = _await_edge_tts_prewarm(edge)
    enabled = state.config.app.prewarm
    state.prewarm_status = {
        "enabled": enabled,
        "avatar": _avatar_prewarm_status(enabled),
        "edge_tts": edge_ready if edge is not None else None,
        **dialogue,
    }
    logger.info("Startup prewarm: %s", state.prewarm_status)
    app = create_app(frontend_dir=frontend)
    settle_heap()
    run_server(app, state.config)


if __name__ == "__main__":
    main()
