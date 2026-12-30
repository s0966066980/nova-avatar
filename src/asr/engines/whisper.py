# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Modified by HongXian0903, 2026. See LICENSE and NOTICE.

"""faster-whisper ASR adapter used by the server-side voice pipeline."""

import math
from pathlib import Path

from typing import Dict, Any

from src.utils.logging import logger
from src.asr.base import BaseASR
from src.config.locale import is_supported_locale, whisper_language_for_locale


class WhisperASR(BaseASR):
    """
    Whisper ASR 引擎
    
    The public class name remains ``WhisperASR`` for configuration compatibility,
    while inference is provided exclusively by faster-whisper/CTranslate2.
    """
    
    supports_language_options = True

    def __init__(self, config=None, model_size: str = "base"):
        """
        初始化 Whisper ASR
        
        Args:
            config: 配置物件
            model_size: 模型大小 ('tiny', 'base', 'small', 'medium', 'large')
        """
        super().__init__(config)
        
        self.model_size = model_size
        configured_device = getattr(getattr(config, "asr", None), "device", "auto")
        if configured_device == "auto":
            try:
                import torch
                configured_device = "cuda" if torch.cuda.is_available() else "cpu"
            except ImportError:
                configured_device = "cpu"
        self.device = configured_device
        self.compute_type = "float16" if self.device == "cuda" else "int8"
        self.model = None
        self.model_type = None
        
        logger.info(f'[Whisper] 模型大小: {model_size}, 裝置: {self.device}')
    
    def _load_model(self):
        """載入 Whisper 模型"""
        try:
            from faster_whisper import WhisperModel
        except ImportError as exc:
            raise ImportError('請安裝 faster-whisper：uv pip install "faster-whisper>=1.1"') from exc

        logger.info(
            f'[Whisper] 正在載入 faster-whisper: {self.model_size} '
            f'({self.device}/{self.compute_type})'
        )
        local_name = {'small': 'whisper-small', 'turbo': 'whisper-large-v3-turbo'}.get(self.model_size)
        local = Path(__file__).resolve().parents[3] / 'models' / (local_name or '')
        model_path = str(local) if local_name and (local / 'model.bin').is_file() else self.model_size
        self.model = WhisperModel(
            model_path,
            device=self.device,
            compute_type=self.compute_type,
        )
        self.model_type = "faster-whisper"
        logger.info('[Whisper] faster-whisper 模型載入成功')
    
    def _transcribe(self, audio_path: str, *, language: str | None = None) -> Dict[str, Any]:
        """
        使用 Whisper 識別音訊
        
        Args:
            audio_path: 音訊檔案路徑
            
        Returns:
            識別結果字典
        """
        selected_language = self.language if language is None else language
        if selected_language == "auto" or not selected_language:
            language = None
        elif is_supported_locale(selected_language):
            language = whisper_language_for_locale(selected_language)
        else:
            language = selected_language
        segments, info = self.model.transcribe(
            audio_path,
            language=language,
            vad_filter=False,
            beam_size=1,
            best_of=1,
            temperature=0.0,
            condition_on_previous_text=False,
        )
        segment_list = list(segments)
        response = {
            "text": "".join(segment.text for segment in segment_list).strip(),
            "language": getattr(info, "language", self.language),
            "segments": [
                {"start": segment.start, "end": segment.end, "text": segment.text}
                for segment in segment_list
            ],
        }
        logprobs = [
            float(segment.avg_logprob)
            for segment in segment_list
            if getattr(segment, "avg_logprob", None) is not None
        ]
        if logprobs:
            # Convert average token log-probability to a bounded confidence.
            response["confidence"] = math.exp(min(0.0, sum(logprobs) / len(logprobs)))
        return response

    def transcribe_pcm(
        self,
        audio,
        sample_rate: int = 16000,
        *,
        language: str | None = None,
    ) -> Dict[str, Any]:
        """Pass 16 kHz mono PCM directly to faster-whisper as float32 NumPy."""
        if sample_rate != 16000:
            return super().transcribe_pcm(audio, sample_rate, language=language)
        import numpy as np

        self.ensure_ready()
        arr = np.asarray(audio).reshape(-1)
        if np.issubdtype(arr.dtype, np.integer):
            pcm_f32 = arr.astype(np.float32) / 32768.0
        else:
            pcm_f32 = np.clip(arr.astype(np.float32, copy=False), -1.0, 1.0)
        return self._transcribe(pcm_f32, language=language)
    
    def get_info(self) -> Dict[str, Any]:
        """獲取引擎資訊"""
        info = super().get_info()
        info.update({
            "model_size": self.model_size,
            "model_type": self.model_type,
            "device": self.device,
            "compute_type": self.compute_type,
        })
        return info
