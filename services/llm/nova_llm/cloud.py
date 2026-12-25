# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Transport for cloud text models. Errors intentionally omit upstream bodies."""
from __future__ import annotations

import asyncio
import json
import re
from urllib.parse import urlsplit

import aiohttp
import requests

from nova_contracts.common import ServiceError
from nova_llm.cloud_settings import CLOUD_PROVIDERS


class CloudModelError(ServiceError):
    pass


def is_cloud(provider):
    return provider in CLOUD_PROVIDERS


def _headers(provider, key):
    if not key and provider != "openai":
        raise CloudModelError("尚未設定回答模型 API Key")
    if provider == "claude":
        return {"x-api-key": key, "anthropic-version": "2023-06-01"}
    return {"Authorization": f"Bearer {key}"} if key else {}


def _check_status(status):
    if 200 <= status < 300:
        return
    reason = {
        400: "供應商拒絕模型參數或模型 ID",
        401: "API Key 無效、已撤銷或缺少驗證",
        402: "供應商帳戶額度不足或有付款問題",
        403: "API Key 或帳戶無權使用此模型",
        404: "找不到模型或端點",
        429: "供應商限制請求頻率或額度不足",
    }.get(status, "供應商服務暫時無法使用")
    raise CloudModelError(f"{reason}（HTTP {status}）")


def _base_url(provider, base_url):
    url = base_url.rstrip("/")
    if provider == "openai" and not urlsplit(url).path:
        return url + "/v1"
    return url


# JSON mode: always sent to providers that document it; tried first on
# OpenAI-compatible services that may not support it, then dropped when the
# service rejects the request (HTTP 400).
_JSON_MODE = frozenset({"openai-gpt", "gemini"})
_OPTIONAL_JSON_MODE = frozenset({"nim", "openai"})
_NO_JSON_MODE: set = set()


def _json_attempts(llm, json_output):
    """Whether each request attempt asks for JSON mode."""
    if (json_output and llm.provider in _OPTIONAL_JSON_MODE
            and (llm.provider, llm.base_url, llm.model) not in _NO_JSON_MODE):
        return (True, False)
    return (json_output and llm.provider in _JSON_MODE,)


def _json_rejected(llm, json_mode, status, attempts):
    """Remember a service that refused JSON mode, so later calls skip it."""
    if json_mode and status == 400 and len(attempts) > 1:
        _NO_JSON_MODE.add((llm.provider, llm.base_url, llm.model))
        return True
    return False


def _chat(llm, messages, max_tokens, *, json_output=False, json_mode=None):
    claude = llm.provider == "claude"
    url = _base_url(llm.provider, llm.base_url)
    options = getattr(llm, "extra_body", None) or {}
    payload = ({key: value for key, value in options.items()
                if key not in {"options", "keep_alive", "think", "reasoning_effort"}}
               if llm.provider == "openai" else {})
    payload.update(model=llm.model, stream=True, messages=messages)
    if claude:
        payload["system"] = "\n\n".join(message["content"] for message in messages
                                         if message["role"] == "system")
        payload["messages"] = [message for message in messages if message["role"] != "system"]
    payload["max_completion_tokens" if llm.provider == "openai-gpt" else "max_tokens"] = max_tokens
    if llm.provider == "openai-gpt":
        payload["store"] = False
    if json_mode is None:
        json_mode = _json_attempts(llm, json_output)[0]
    if json_mode and not claude:
        # The prompts and callers still require and validate the JSON shape;
        # JSON mode stops small models from answering in prose instead.
        payload["response_format"] = {"type": "json_object"}
    return url + ("/messages" if claude else "/chat/completions"), _headers(llm.provider, llm.api_key), payload


class _Stream:
    def __init__(self):
        self.finished = False

    def read(self, line):
        if not line.startswith(b"data:"):
            return ""
        data = line[5:].strip()
        if data == b"[DONE]":
            self.finished = True
            return ""
        try:
            event = json.loads(data)
            if not isinstance(event, dict) or "error" in event or event.get("type") == "error":
                raise ValueError
            kind = event.get("type")
            if kind == "message_stop":
                self.finished = True
                return ""
            if kind == "content_block_delta":
                content = event["delta"].get("text")
                return content if isinstance(content, str) else ""
            choices = event.get("choices") or []
            if choices:
                choice = choices[0]
                self.finished |= bool(choice.get("finish_reason"))
                content = (choice.get("delta") or {}).get("content")
                return content if isinstance(content, str) else ""
            return ""
        except (ValueError, TypeError, AttributeError, KeyError):
            raise CloudModelError("供應商回傳無法使用的串流資料") from None

    def check_end(self):
        if not self.finished:
            raise CloudModelError("供應商串流提前中斷")


def stream(llm, messages, max_tokens, *, timeout=15, json_output=False):
    attempts = _json_attempts(llm, json_output)
    for json_mode in attempts:
        url, headers, payload = _chat(llm, messages, max_tokens, json_output=json_output,
                                      json_mode=json_mode)
        parser = _Stream()
        try:
            with requests.post(url, headers=headers, json=payload, timeout=(5, timeout),
                               stream=True, allow_redirects=False) as response:
                # Rejected before any content, so a retry repeats nothing.
                if _json_rejected(llm, json_mode, response.status_code, attempts):
                    continue
                _check_status(response.status_code)
                for line in response.iter_lines(chunk_size=128):
                    if content := parser.read(line):
                        yield content
                    if parser.finished:
                        break
            parser.check_end()
            return
        except (requests.RequestException, UnicodeError, OSError):
            raise CloudModelError("無法連線至供應商或連線逾時") from None


async def complete(llm, messages, max_tokens, *, timeout=15, json_output=False):
    attempts = _json_attempts(llm, json_output)
    for json_mode in attempts:
        url, headers, payload = _chat(llm, messages, max_tokens, json_output=json_output,
                                      json_mode=json_mode)
        parser = _Stream()
        result = []
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=timeout)) as session:
                async with session.post(url, headers=headers, json=payload, allow_redirects=False) as response:
                    if _json_rejected(llm, json_mode, response.status, attempts):
                        continue
                    _check_status(response.status)
                    async for line in response.content:
                        if content := parser.read(line):
                            result.append(content)
                        if len(result) > 8192:
                            raise CloudModelError("供應商串流回覆過長")
                        if parser.finished:
                            break
            parser.check_end()
            return "".join(result)
        # asyncio.TimeoutError is the built-in one only from Python 3.11.
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError):
            raise CloudModelError("無法連線至供應商或連線逾時") from None
    raise CloudModelError("供應商拒絕模型參數或模型 ID（HTTP 400）")


_NON_CHAT = {
    "openai-gpt": re.compile(
        r"(^|[-_/])(embedding|moderation|whisper|tts|audio|realtime|transcribe|dall-e|gpt-image|sora)([-_/]|$)"
        r"|^(babbage|davinci)(-|$)", re.I),
    "gemini": re.compile(r"(^|[-_/])(embedding|imagen|veo|image|live|audio|tts)([-_/]|$)", re.I),
    "nim": re.compile(r"(^|[-_/])(embed\w*|rerank\w*|whisper|tts|safety|safeguard)([-_/]|$)", re.I),
}


def _chat_model_ids(payload, provider):
    # The compatible catalogs typically return IDs without supported methods.
    # Exclude known non-chat families on hosted services; preserve custom IDs.
    excluded = _NON_CHAT.get(provider)
    return sorted({row["id"] for row in payload["data"]
                   if isinstance(row, dict) and isinstance(row.get("id"), str) and row["id"].strip()
                   and (excluded is None or not excluded.search(row["id"]))}, key=lambda name: (name.lower(), name))


async def models(endpoint, *, api_key=None):
    key = (await asyncio.to_thread(endpoint.effective))[0] if api_key is None else api_key
    headers = _headers(endpoint.provider, key)
    url = _base_url(endpoint.provider, endpoint.base_url)
    if endpoint.provider == "claude":
        suffix = "?limit=100"
    else:
        suffix = ""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=7)) as session:
            async with session.get(url + "/models" + suffix, headers=headers, allow_redirects=False) as response:
                _check_status(response.status)
                payload = await response.json()
        return _chat_model_ids(payload, endpoint.provider)[:1000]
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError, TypeError):
        raise CloudModelError("無法列出供應商模型，可手動輸入模型 ID") from None
