# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""Offline, job-scoped speech preparation for FeatherTalk training."""

import hashlib
import io
import math
import re
import subprocess
import wave
from pathlib import Path

from nova_contracts.tts import (
    FragmentEnvelope, PlayableFragment, SynthesisRequest, TtsEngineSettings,
    TtsError, TtsVoice, VoicePreparation,
)
from nova_core.utils.files import atomic_write_bytes, atomic_write_text
from nova_llm import config_section as llm_config
from nova_llm.adapter import training_passage
from nova_tts import config_section as tts_config
from nova_tts.adapter import create_tts_service

SAMPLE_RATE = 16_000
BYTES_PER_SECOND = 2 * SAMPLE_RATE


def _uploaded_pcm(path: Path, seconds: int) -> bytes:
    # Pin the demuxer so a renamed playlist cannot request URLs or local files.
    with path.open('rb') as source:
        format_name = 'wav' if source.read(4) in (b'RIFF', b'RF64') else 'mp3'
    try:
        return subprocess.run([
            'ffmpeg', '-nostdin', '-v', 'error', '-xerror', '-protocol_whitelist', 'file',
            '-f', format_name, '-i', str(path), '-vn', '-ac', '1', '-ar', str(SAMPLE_RATE),
            '-t', str(seconds + 1), '-f', 's16le', '-',
        ], check=True, capture_output=True, timeout=120).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired):
        raise ValueError('音訊無法解碼，請上傳有效的 WAV 或 MP3。') from None


def _voice(options: dict) -> TtsVoice:
    engine = options.get('tts') or 'googletts'
    language = options.get('language') or 'zh-TW'
    name = options.get('voice') or ''
    if engine == 'googletts':
        name = name or tts_config.GOOGLE_LOCALE_DEFAULT_VOICES.get(language)
        valid = tts_config.is_google_voice_for_locale(name, language)
    elif engine == 'edgetts':
        name = name or {'zh-TW': 'zh-TW-HsiaoChenNeural', 'en-US': 'en-US-JennyNeural'}.get(language)
        valid = tts_config.is_edge_voice_for_locale(name, language)
    else:
        raise ValueError('請選擇可用的語音合成引擎。')
    if not valid:
        raise ValueError('請選擇符合語系的聲線。')
    rate = options.get('rate', 1.0) if engine == 'googletts' else 1.0
    return TtsVoice(engine=engine, voice=name, speaking_rate=rate)


def check_voice(options: dict) -> None:
    service = create_tts_service(TtsEngineSettings())
    service.prepare_voice(VoicePreparation(voice=_voice(options)))


def _sentences(script: str):
    for part in re.split(r'(?<=[。！？!?])|(?<=\.)\s+|\n+', script):
        if text := part.strip():
            if len(text.encode()) > 4500:
                raise ValueError('講稿單句過長，請分句後重試。')
            yield text


def _passage(config, folder: Path, options: dict, index: int, seconds: int, control) -> str:
    if control():
        raise InterruptedError
    llm = config.llm
    endpoint = llm_config.resolve_endpoint(
        llm, options.get('endpoint_id') or llm_config.active_endpoint_name(llm)
    )
    model = options.get('model_id') or llm.model
    instruction = options.get('prompt') or '自然介紹生活、旅行、科技與四季，包含多樣發音、數字及英文。'
    english = options.get('language') == 'en-US'
    length = f'美式英文約 {seconds * 3} 個單字' if english else f'臺灣繁體中文約 {seconds * 5} 字'
    prompt = (
        f'{instruction}\n這是第 {index + 1} 段獨立口播，請寫{length}。'
        '只輸出有完整標點的自然短句，語氣多樣、有自然停頓，禁止標題、編號、格式和註解。'
    )
    identity = (endpoint.name, model, prompt, options.get('revision'))
    key = hashlib.sha256(repr(identity).encode()).hexdigest()
    draft = folder / 'speech' / f'{key}.txt'
    if not draft.exists():
        atomic_write_text(draft, training_passage(endpoint, model, prompt))
    return draft.read_text(encoding='utf-8')


def generate_script(config, folder: Path, options: dict, control=lambda: "") -> str:
    """Materialize the editable script independently of paid speech requests."""
    script = (options.get('script') or '').strip()
    if not script and not (folder / 'upload.audio').exists():
        seconds = math.ceil(options.get('seconds', 180) * _voice(options).speaking_rate)
        script = '\n'.join(
            _passage(config, folder, options, i, min(120, seconds - offset), control)
            for i, offset in enumerate(range(0, seconds, 120))
        )
    atomic_write_text(folder / 'script.txt', script)
    return script


def _speech(folder: Path, options: dict, sentences, target: int, *, manual: bool, control):
    voice = _voice(options)
    service = create_tts_service(TtsEngineSettings())
    prepared = False
    result = bytearray()
    used = []
    for index, text in enumerate(sentences):
        if control():
            raise InterruptedError
        key = hashlib.sha256((voice.model_dump_json() + text).encode()).hexdigest()
        path = folder / 'speech' / f'{key}.pcm'
        if path.exists():
            chunk = path.read_bytes()
        else:
            if not prepared:
                service.prepare_voice(VoicePreparation(voice=voice))
                prepared = True
            fragment = PlayableFragment(
                envelope=FragmentEnvelope(turn_id='training', generation=0, sequence=index),
                text=text, estimated_seconds=len(text) / 5,
            )
            chunk = b''.join(service.synthesize(SynthesisRequest(voice=voice, fragment=fragment)))
            if not chunk:
                raise TtsError('語音合成失敗，請檢查語音服務後重試。', status=502)
            atomic_write_bytes(path, chunk)
        if len(result) + len(chunk) > target:
            if manual:
                raise ValueError('講稿超過指定秒數，請縮短內容或增加影片長度。')
            break
        result.extend(chunk)
        used.append(text)
        if not manual and len(result) >= target - min(.01 * target, BYTES_PER_SECOND):
            break
    return bytes(result), '\n'.join(used)


def prepare_audio(config, folder: Path, options: dict, control=lambda: "") -> None:
    """Run on a worker. The job owns the directory and its server-named files."""
    seconds = int(options.get('seconds', 180))
    if not 1 <= seconds <= 3600:
        raise ValueError('影片長度需介於 1 至 3600 秒。')
    target = seconds * BYTES_PER_SECOND
    script = generate_script(config, folder, options, control)
    uploaded = folder / 'upload.audio'
    if uploaded.exists():
        pcm = _uploaded_pcm(uploaded, seconds)
    elif (options.get('script') or '').strip():
        pcm, _ = _speech(folder, options, _sentences(script), target, manual=True, control=control)
    else:
        pcm, script = _speech(folder, options, _sentences(script), target, manual=False, control=control)
        for attempt in range(3):
            remaining = (target - len(pcm)) / BYTES_PER_SECOND
            if remaining < max(1, min(3, seconds * .05)) and len(pcm) >= .8 * target:
                break
            passage = _passage(config, folder, options, 1 + attempt + seconds,
                               min(120, math.ceil(remaining)), control)
            extra, text = _speech(folder, options, _sentences(passage), target - len(pcm), manual=False, control=control)
            pcm += extra
            script = f'{script}\n{text}'.strip()
    if not target * .8 <= len(pcm) <= target:
        raise ValueError(f'語音長度與指定的 {seconds} 秒不符，請調整講稿或音訊長度。')

    output = io.BytesIO()
    with wave.open(output, 'wb') as wav:
        wav.setparams((1, 2, SAMPLE_RATE, 0, 'NONE', 'NONE'))
        wav.writeframes(pcm.ljust(target, b'\0'))
    atomic_write_text(folder / 'script.txt', script)
    atomic_write_bytes(folder / 'audio.wav', output.getvalue())
