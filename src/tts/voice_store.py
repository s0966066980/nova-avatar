# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Storage, validation, and normalization for custom reference voice WAV assets."""
from __future__ import annotations

from datetime import datetime, timezone
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
from typing import Any
import uuid
import wave

import numpy as np
from scipy.signal import resample, resample_poly
import soundfile as sf

from src.utils.paths import get_models_dir

TARGET_SAMPLE_RATE = 24000
TARGET_CHANNELS = 1
TARGET_SAMPLE_WIDTH = 2
MIN_DURATION_SECONDS = 3.0
MAX_DURATION_SECONDS = 10.0
MAX_UPLOAD_BYTES = 20 * 1024 * 1024
ALLOWED_AUDIO_EXTENSIONS = frozenset({".wav"})
RESERVED_VOICE_IDS = frozenset({"hung_yi_lee"})
_VOICE_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")

REFERENCE_WAV_NAME = "reference.wav"
META_JSON_NAME = "meta.json"
CENTROID_PT_NAME = "centroid.pt"


class VoiceStoreError(ValueError):
    """Domain error raised for invalid or missing custom reference voices."""

    def __init__(self, message: str, *, status: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


def voices_root(root: Path | None = None) -> Path:
    """Return the root directory for custom reference voice assets."""
    return Path(root) if root is not None else get_models_dir() / "tts" / "voices"


def _validate_root(base: Path) -> Path:
    if base.is_symlink():
        raise VoiceStoreError("聲線目錄不可為符號連結", status=400)
    return base.resolve()


def _validate_voice_id(voice_id: str) -> str:
    cleaned = voice_id.strip() if isinstance(voice_id, str) else ""
    if not cleaned or not _VOICE_ID_PATTERN.fullmatch(cleaned):
        raise VoiceStoreError("無效的聲線識別碼", status=400)
    if cleaned.lower() in RESERVED_VOICE_IDS:
        raise VoiceStoreError("此聲線名稱保留且不可用於商用預設", status=400)
    return cleaned


def _validate_audio_filename(filename: str | None) -> str:
    if filename is None:
        return ""
    if not isinstance(filename, str):
        raise VoiceStoreError("無效的音訊檔名", status=400)
    raw = filename.strip()
    if (
        not raw
        or "/" in raw
        or "\\" in raw
        or "\x00" in raw
        or raw in {".", ".."}
        or Path(raw).name != raw
    ):
        raise VoiceStoreError("音訊檔名不可包含路徑或非法字元", status=400)
    if Path(raw).suffix.lower() not in ALLOWED_AUDIO_EXTENSIONS:
        raise VoiceStoreError("僅支援 .wav 參考音訊檔案", status=400)
    return raw


def _voice_dir(voice_id: str, *, root: Path | None = None) -> tuple[Path, Path]:
    base = voices_root(root)
    resolved_base = _validate_root(base)
    vid = _validate_voice_id(voice_id)
    vdir = base / vid
    if vdir.is_symlink():
        raise VoiceStoreError("聲線目錄不可為符號連結", status=400)
    if vdir.resolve().parent != resolved_base:
        raise VoiceStoreError("無效的聲線路徑", status=400)
    return base, vdir


def _assert_not_symlink(path: Path, label: str = "檔案") -> None:
    if path.is_symlink():
        raise VoiceStoreError(f"聲線{label}不可為符號連結", status=400)


def _normalize_wav_bytes(
    audio_bytes: bytes,
    *,
    min_duration_s: float = MIN_DURATION_SECONDS,
    max_duration_s: float = MAX_DURATION_SECONDS,
) -> tuple[bytes, float]:
    if not isinstance(audio_bytes, (bytes, bytearray)) or not audio_bytes:
        raise VoiceStoreError("參考音訊內容不可為空", status=400)
    if len(audio_bytes) > MAX_UPLOAD_BYTES:
        raise VoiceStoreError("參考音訊大小不可超過 20 MB", status=413)

    try:
        samples, src_sr = sf.read(io.BytesIO(bytes(audio_bytes)), dtype="float32", always_2d=True)
    except Exception as exc:
        raise VoiceStoreError("無法解碼 WAV 音訊檔案", status=400) from exc

    if src_sr <= 0 or samples.size == 0:
        raise VoiceStoreError("音訊內容無效或為空", status=400)

    mono = samples.mean(axis=1) if samples.shape[1] > 1 else samples[:, 0]
    if not np.all(np.isfinite(mono)):
        raise VoiceStoreError("音訊包含無效數值", status=400)

    duration_s = float(len(mono)) / float(src_sr)
    if duration_s < min_duration_s or duration_s > max_duration_s:
        raise VoiceStoreError(
            f"參考音訊長度須介於 {min_duration_s:g} 至 {max_duration_s:g} 秒（目前為 {duration_s:.2f} 秒）",
            status=400,
        )

    if int(src_sr) != TARGET_SAMPLE_RATE:
        g = math.gcd(TARGET_SAMPLE_RATE, int(src_sr))
        up = TARGET_SAMPLE_RATE // g
        down = int(src_sr) // g
        if max(up, down) <= 512:
            mono = resample_poly(mono, up, down).astype(np.float32, copy=False)
        else:
            target_len = max(1, int(round(len(mono) * TARGET_SAMPLE_RATE / float(src_sr))))
            mono = resample(mono, target_len).astype(np.float32, copy=False)

    pcm_i16 = np.clip(np.round(mono * 32767.0), -32768, 32767).astype("<i2")
    normalized_duration = round(len(pcm_i16) / float(TARGET_SAMPLE_RATE), 4)

    out_buf = io.BytesIO()
    with wave.open(out_buf, "wb") as wf:
        wf.setnchannels(TARGET_CHANNELS)
        wf.setsampwidth(TARGET_SAMPLE_WIDTH)
        wf.setframerate(TARGET_SAMPLE_RATE)
        wf.writeframes(pcm_i16.tobytes())
    return out_buf.getvalue(), normalized_duration


def _atomic_write_bytes(target: Path, payload: bytes) -> None:
    tmp = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
    try:
        tmp.write_bytes(payload)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def _read_voice_entry(vdir: Path) -> dict[str, Any]:
    _assert_not_symlink(vdir, "目錄")
    ref_wav = vdir / REFERENCE_WAV_NAME
    meta_path = vdir / META_JSON_NAME
    centroid_path = vdir / CENTROID_PT_NAME

    _assert_not_symlink(ref_wav, "音訊")
    _assert_not_symlink(meta_path, "詮釋資料")
    _assert_not_symlink(centroid_path, "語者向量")

    if not ref_wav.is_file() or not meta_path.is_file():
        raise VoiceStoreError("找不到自訂參考聲線", status=404)

    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if not isinstance(meta, dict):
            raise ValueError("meta must be object")
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        raise VoiceStoreError("聲線詮釋資料損壞", status=400) from exc

    has_centroid = centroid_path.is_file()
    return {
        "voice_id": vdir.name,
        "label": str(meta.get("label") or vdir.name),
        "duration_s": float(meta.get("duration_s", 0.0)),
        "sample_rate": int(meta.get("sample_rate", TARGET_SAMPLE_RATE)),
        "channels": int(meta.get("channels", TARGET_CHANNELS)),
        "sample_width": int(meta.get("sample_width", TARGET_SAMPLE_WIDTH)),
        "original_filename": str(meta.get("original_filename") or REFERENCE_WAV_NAME),
        "created_at": meta.get("created_at"),
        "updated_at": meta.get("updated_at"),
        "reference_wav": str(ref_wav),
        "has_centroid": has_centroid,
        "centroid_path": str(centroid_path) if has_centroid else None,
    }


def save_voice(
    voice_id: str,
    audio_bytes: bytes,
    *,
    label: str | None = None,
    original_filename: str | None = None,
    overwrite: bool = False,
    min_duration_s: float = MIN_DURATION_SECONDS,
    max_duration_s: float = MAX_DURATION_SECONDS,
    root: Path | None = None,
) -> dict[str, Any]:
    """Validate, normalize, and store a custom reference WAV under ``models/tts/voices/<voice_id>/``."""
    base = voices_root(root)
    if base.exists():
        _validate_root(base)
    vid = _validate_voice_id(voice_id)
    safe_filename = _validate_audio_filename(original_filename)

    base.mkdir(parents=True, exist_ok=True)
    _, vdir = _voice_dir(vid, root=base)

    if vdir.exists():
        if not vdir.is_dir():
            raise VoiceStoreError("無效的聲線目錄", status=400)
        if not overwrite:
            raise VoiceStoreError(f"聲線 {vid!r} 已存在", status=409)

    wav_bytes, duration_s = _normalize_wav_bytes(
        audio_bytes,
        min_duration_s=min_duration_s,
        max_duration_s=max_duration_s,
    )

    vdir.mkdir(parents=True, exist_ok=True)
    ref_wav = vdir / REFERENCE_WAV_NAME
    meta_path = vdir / META_JSON_NAME
    centroid_path = vdir / CENTROID_PT_NAME
    _assert_not_symlink(ref_wav, "音訊")
    _assert_not_symlink(meta_path, "詮釋資料")
    _assert_not_symlink(centroid_path, "語者向量")

    now = datetime.now(timezone.utc).isoformat()
    created_at = now
    if meta_path.is_file():
        try:
            old_meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if isinstance(old_meta, dict) and old_meta.get("created_at"):
                created_at = str(old_meta["created_at"])
        except (OSError, json.JSONDecodeError):
            pass

    if overwrite and centroid_path.exists():
        centroid_path.unlink()

    _atomic_write_bytes(ref_wav, wav_bytes)
    clean_label = label.strip() if isinstance(label, str) and label.strip() else vid
    meta_payload = {
        "voice_id": vid,
        "label": clean_label[:128],
        "duration_s": duration_s,
        "sample_rate": TARGET_SAMPLE_RATE,
        "channels": TARGET_CHANNELS,
        "sample_width": TARGET_SAMPLE_WIDTH,
        "original_filename": safe_filename or f"{vid}.wav",
        "created_at": created_at,
        "updated_at": now,
    }
    _atomic_write_bytes(
        meta_path,
        json.dumps(meta_payload, ensure_ascii=False, indent=2).encode("utf-8"),
    )
    return _read_voice_entry(vdir)


def get_voice(voice_id: str, *, root: Path | None = None) -> dict[str, Any]:
    """Return metadata for a stored custom reference voice."""
    base, vdir = _voice_dir(voice_id, root=root)
    if not base.exists() or not vdir.exists():
        raise VoiceStoreError("找不到自訂參考聲線", status=404)
    return _read_voice_entry(vdir)


def list_voices(*, root: Path | None = None) -> list[dict[str, Any]]:
    """List valid custom reference voices, excluding reserved/unsafe entries."""
    base = voices_root(root)
    if not base.exists():
        return []
    _validate_root(base)

    entries: list[dict[str, Any]] = []
    for child in sorted(base.iterdir(), key=lambda p: p.name):
        if child.is_symlink() or not child.is_dir():
            continue
        if child.name.lower() in RESERVED_VOICE_IDS:
            continue
        if not _VOICE_ID_PATTERN.fullmatch(child.name):
            continue
        try:
            entries.append(_read_voice_entry(child))
        except VoiceStoreError:
            continue
    return entries


def resolve_reference_wav(voice_id: str, *, root: Path | None = None) -> Path:
    """Return the validated ``reference.wav`` path for ``voice_id``."""
    base, vdir = _voice_dir(voice_id, root=root)
    if not base.exists() or not vdir.exists():
        raise VoiceStoreError("找不到自訂參考聲線", status=404)
    _read_voice_entry(vdir)
    return vdir / REFERENCE_WAV_NAME


def resolve_centroid_path(
    voice_id: str,
    *,
    must_exist: bool = False,
    root: Path | None = None,
) -> Path | None:
    """Return the validated ``centroid.pt`` cache path for ``voice_id``."""
    base, vdir = _voice_dir(voice_id, root=root)
    if not base.exists() or not vdir.exists():
        raise VoiceStoreError("找不到自訂參考聲線", status=404)
    _read_voice_entry(vdir)
    centroid_path = vdir / CENTROID_PT_NAME
    _assert_not_symlink(centroid_path, "語者向量")
    if must_exist and not centroid_path.is_file():
        return None
    return centroid_path


def delete_voice(voice_id: str, *, root: Path | None = None) -> dict[str, Any]:
    """Delete a custom reference voice directory including any cached ``centroid.pt``."""
    base, vdir = _voice_dir(voice_id, root=root)
    if not base.exists() or not vdir.exists():
        raise VoiceStoreError("找不到自訂參考聲線", status=404)
    if not vdir.is_dir():
        raise VoiceStoreError("無效的聲線目錄", status=400)
    for child in vdir.iterdir():
        _assert_not_symlink(child, "檔案")
    centroid_path = vdir / CENTROID_PT_NAME
    if centroid_path.exists():
        centroid_path.unlink()
    shutil.rmtree(vdir)
    return {"voice_id": vdir.name, "deleted": True}

