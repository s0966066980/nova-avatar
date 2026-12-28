# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Modified by HongXian0903, 2026. See LICENSE and NOTICE.

"""配置載入器"""
import os
import re
import yaml
from dataclasses import fields
from pathlib import Path
from typing import Optional, Dict, Any
from .schema import (
    Config, AppConfig, ModelConfig, TTSConfig, ASRConfig, VADConfig, LLMConfig,
    AudioConfig, VideoConfig, CustomVideoConfig,
    MuseTalkQualityConfig, ReplyStreamingConfig, StageConfig,
    ResponseRouterConfig, BoardConfig, ReplyRulesConfig, AssistantProfileConfig,
    ConversationConfig, WeatherConfig, ProximityConfig,
)
from ..utils.logging import logger
from ..utils.paths import MUSETALK_CACHE_PATH_FIELDS, resolve_cache_path

# STT engines removed from the product; saved settings naming one load as
# faster-whisper with the fallback model size.
REMOVED_ASR_ENGINES = frozenset({"funasr"})
REMOVED_ASR_FALLBACK_MODEL = "small"


def _merge_dicts(base: Dict, override: Dict) -> Dict:
    """
    深度合併兩個字典
    
    Args:
        base: 基礎字典
        override: 覆蓋字典
    
    Returns:
        合併後的字典
    """
    result = base.copy()
    for key, value in override.items():
        if key in result and isinstance(result[key], dict) and isinstance(value, dict):
            result[key] = _merge_dicts(result[key], value)
        else:
            result[key] = value
    return result


def load_yaml_config(config_file: Path) -> Dict:
    """載入 YAML 配置檔案，支援環境變數插值"""
    if not config_file.exists():
        return {}
    
    with open(config_file, 'r', encoding='utf-8') as f:
        content = f.read()
    
    # 替換 ${VAR_NAME} 格式的環境變數，只替換存在的環境變數
    def replace_env_var(match):
        var_name = match.group(1)
        value = os.getenv(var_name)
        # 只有環境變數存在時才替換，否則保持原樣
        return value if value is not None else match.group(0)
    
    content = re.sub(r'\$\{([^}]+)\}', replace_env_var, content)
    config_dict = yaml.safe_load(content) or {}
    
    return config_dict


def dict_to_config(config_dict: Dict) -> Config:
    """
    將字典轉換為 Config 物件
    
    Args:
        config_dict: 配置字典
    
    Returns:
        Config 物件
    """
    app_config = AppConfig(**config_dict.get('app', {}))
    
    # 處理 model 配置
    model_dict = config_dict.get('model', {})
    musetalk_dict = dict(model_dict.get('musetalk', {}) or {})
    for cache_key in MUSETALK_CACHE_PATH_FIELDS:
        if cache_key in musetalk_dict and isinstance(musetalk_dict[cache_key], str):
            musetalk_dict[cache_key] = resolve_cache_path(musetalk_dict[cache_key])
    musetalk_config = MuseTalkQualityConfig(**musetalk_dict)

    # 建立 ModelConfig
    model_dict_for_init = {
        k: v
        for k, v in model_dict.items()
        # ernerf / talkinggaussian / wav2lip: sections of avatar engines removed
        # in 2026; presentation_modes: legacy prerecorded presentation field
        # removed in 2026. Saved settings may still carry them.
        if k not in ['ernerf', 'talkinggaussian', 'wav2lip', 'musetalk', 'presentation_modes']
    }
    model_config = ModelConfig(
        **model_dict_for_init,
        musetalk=musetalk_config,
    )
    
    tts_dict = dict(config_dict.get('tts', {}) or {})
    if tts_dict.get('variant') is None:
        tts_dict['variant'] = ""
    else:
        tts_dict['variant'] = str(tts_dict['variant'])
    raw_overrides = tts_dict.get('locale_overrides')
    if raw_overrides is None:
        tts_dict['locale_overrides'] = {}
    elif isinstance(raw_overrides, dict):
        tts_dict['locale_overrides'] = {
            str(loc): {str(k): str(v) for k, v in entry.items() if v is not None}
            for loc, entry in raw_overrides.items()
            if isinstance(entry, dict)
        }
    tts_config = TTSConfig(**tts_dict)
    asr_dict = dict(config_dict.get('asr', {}) or {})
    # FunASR and its output_script field were removed; saved settings may still
    # name them.
    asr_dict.pop('output_script', None)
    if str(asr_dict.get('type', '')).strip().lower() in REMOVED_ASR_ENGINES:
        logger.warning(
            f"STT 引擎「{asr_dict['type']}」已移除，改用 faster-whisper "
            f"{REMOVED_ASR_FALLBACK_MODEL}；請到控制台的語音辨識重新套用"
        )
        asr_dict['type'] = 'whisper'
        asr_dict['model_size'] = REMOVED_ASR_FALLBACK_MODEL
    asr_config = ASRConfig(**asr_dict)
    vad_config = VADConfig(**config_dict.get('vad', {}))
    llm_dict = dict(config_dict.get('llm', {}) or {})
    router_val = llm_dict.get('response_router')
    if isinstance(router_val, dict):
        allowed_router = {item.name for item in fields(ResponseRouterConfig)}
        llm_dict['response_router'] = ResponseRouterConfig(
            **{k: v for k, v in router_val.items() if k in allowed_router}
        )
    board_val = llm_dict.get('board')
    if isinstance(board_val, dict):
        allowed_board = {item.name for item in fields(BoardConfig)}
        llm_dict['board'] = BoardConfig(
            **{k: v for k, v in board_val.items() if k in allowed_board}
        )
    rules_val = llm_dict.get('reply_rules')
    if isinstance(rules_val, dict):
        allowed_rules = {item.name for item in fields(ReplyRulesConfig)}
        llm_dict['reply_rules'] = ReplyRulesConfig(
            **{k: v for k, v in rules_val.items() if k in allowed_rules}
        )
    profile_val = llm_dict.get('assistant_profile')
    if isinstance(profile_val, dict):
        allowed_profile = {item.name for item in fields(AssistantProfileConfig)}
        llm_dict['assistant_profile'] = AssistantProfileConfig(
            **{k: v for k, v in profile_val.items() if k in allowed_profile}
        )
    elif str(llm_dict.get('system_prompt', '') or '').strip():
        # One-way Phase-1 migration for existing runtime_overrides.yaml files.
        # The next console save persists this value under assistant_profile.
        llm_dict['assistant_profile'] = AssistantProfileConfig(
            system_prompt=str(llm_dict['system_prompt']).strip()
        )
    llm_config = LLMConfig(**llm_dict)
    audio_config = AudioConfig(**config_dict.get('audio', {}))
    video_config = VideoConfig(**config_dict.get('video', {}))
    custom_video_config = CustomVideoConfig(**config_dict.get('custom_video', {}))
    reply_streaming_dict = dict(config_dict.get('reply_streaming') or {})
    # Streaming is the only reply mode; an older file's switch is dropped.
    if reply_streaming_dict.pop('enabled', None) is not None:
        logger.info("reply_streaming.enabled 已不再使用：串流是唯一的回覆模式")
    reply_streaming_config = ReplyStreamingConfig(**reply_streaming_dict)
    stage_dict = config_dict.get('stage', {}) or {}
    if not isinstance(stage_dict, dict):
        stage_dict = {}
    allowed_stage = {item.name for item in fields(StageConfig)}
    stage_config = StageConfig(
        **{key: value for key, value in stage_dict.items() if key in allowed_stage}
    )
    weather_dict = config_dict.get('weather', {}) or {}
    if not isinstance(weather_dict, dict):
        weather_dict = {}
    allowed_weather = {item.name for item in fields(WeatherConfig)}
    weather_config = WeatherConfig(
        **{key: value for key, value in weather_dict.items() if key in allowed_weather}
    )
    proximity_dict = config_dict.get('proximity', {}) or {}
    if not isinstance(proximity_dict, dict):
        proximity_dict = {}
    else:
        proximity_dict = dict(proximity_dict)
    if proximity_dict.get('seg_model') == 'yolo26n-seg.pt':
        proximity_dict['seg_model'] = 'LibreGTRs-seg.pt'
    if proximity_dict.get('depth_model') == 'yolo26n-depth.pt':
        proximity_dict['depth_model'] = 'LibreGTRs-depth.pt'
    allowed_proximity = {item.name for item in fields(ProximityConfig)}
    proximity_config = ProximityConfig(
        **{key: value for key, value in proximity_dict.items() if key in allowed_proximity}
    )

    return Config(
        app=app_config,
        model=model_config,
        tts=tts_config,
        asr=asr_config,
        vad=vad_config,
        llm=llm_config,
        audio=audio_config,
        video=video_config,
        custom_video=custom_video_config,
        reply_streaming=reply_streaming_config,
        stage=stage_config,
        conversation=ConversationConfig(**config_dict.get('conversation', {})),
        weather=weather_config,
        proximity=proximity_config,
    )


def load_config(
    config_file: Optional[str] = None,
) -> Config:
    """
    載入配置
    
    Args:
        config_file: 指定配置檔案路徑
    
    Returns:
        Config: 最終配置物件
    """
    from ..utils.paths import get_project_root, get_config_dir
    
    # 1. 載入預設配置（起始為空，後續逐步合併）
    config_dict = {}
    
    # 2. 載入指定的配置檔案（如果有傳入 --config）
    if config_file:
        config_path = Path(config_file)
        if not config_path.is_absolute():
            config_path = get_project_root() / config_path
        
        if config_path.exists():
            file_config = load_yaml_config(config_path)
            config_dict = _merge_dicts(config_dict, file_config)
    
    # 3. 如果沒有指定配置檔案，載入預設 config.yaml
    if not config_file:
        default_config_file = get_config_dir() / "config.yaml"
        if default_config_file.exists():
            default_config = load_yaml_config(default_config_file)
            config_dict = _merge_dicts(config_dict, default_config)
    
    # 4. 合併設定面板寫入的執行時覆蓋（llm.model / 數字人引擎與角色）
    from src.config.overrides import load_runtime_overrides

    # An isolated diagnostic profile must not inherit the control panel's
    # selected local LLM or avatar. Saved preferences remain untouched.
    overrides_enabled = os.getenv("NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED", "1").strip().lower()
    if overrides_enabled not in {"0", "1", "false", "true"}:
        raise ValueError("NOVA_AVATAR_RUNTIME_OVERRIDES_ENABLED must be 0, 1, false, or true")
    overrides = load_runtime_overrides() if overrides_enabled in {"1", "true"} else {}
    if overrides:
        config_dict = _merge_dicts(config_dict, overrides)

    # The old rollout switch no longer selects a reply mode; ignore it.
    for env_name in (
        "NOVA_AVATAR_REPLY_STREAMING_ENABLED",
        "_".join(("LINLY", "REPLY", "STREAMING", "ENABLED")),
    ):
        if os.getenv(env_name) is not None:
            logger.info(f"環境變數 {env_name} 已不再使用：串流是唯一的回覆模式")

    # 5. 轉換為 Config 物件
    config = dict_to_config(config_dict)
    return config
