# Derived from Kedreamix/Linly-Talker-Stream.
# Licensed under the Apache License, Version 2.0.
# Rewritten by HongXian0903, 2026. See LICENSE and NOTICE.

"""A chat model behind an OpenAI-compatible API: llama.cpp, Ollama, vLLM and others."""

from __future__ import annotations

import time
from typing import Any, Generator, Optional

from openai import OpenAI, OpenAIError

from nova_contracts.locales import answer_language_hint
from nova_llm.base import (
    BaseLLM,
    DEFAULT_RESPONSE_MAX_CHARS,
    response_token_budget,
    validate_response_max_chars,
    with_response_length_instruction,
)
from nova_core.utils.logging import logger
from nova_llm import cloud
from nova_llm.history import HistoryTransaction, TransactionalHistory
from nova_llm.llamacpp_protocol import thinking_request_fields
from nova_llm.reply_contract import auto_reply_grammar
from nova_llm.context_usage import (
    ContextCapacityError, cached_capacity, measure_request, with_input_tokens,
)
from nova_core.utils.stage_timing import timed_stage


# Ollama's request options; llama.cpp has its own (``thinking_request_fields``).
_OLLAMA_ONLY_FIELDS = ("reasoning_effort", "think", "keep_alive", "options")
_OVERFLOW_CODES = {"context_length_exceeded", "context_window_exceeded"}
TEMPERATURE = 0.6


def _append_text(message: dict, text: str, *, part: Optional[str] = None) -> dict:
    """A copy of ``message`` ending in ``text``, or in the extra ``part`` when it has parts."""
    content = message["content"]
    if isinstance(content, list):
        return {**message, "content": [*content, {"type": "text", "text": text if part is None else part}]}
    return {**message, "content": f"{content}{text}"}


def _is_context_overflow(error: OpenAIError) -> bool:
    # llama.cpp names the overflow in the error type, with code 400.
    return (str(getattr(error, "code", "") or "") in _OVERFLOW_CODES
            or getattr(error, "type", None) == "exceed_context_size_error")


class OpenAILLM(BaseLLM):
    """One session's dialogue with the configured model; it keeps the history."""

    def __init__(
        self,
        config: Any = None,
        api_key: Optional[str] = None,
        base_url: str = "http://127.0.0.1:8080/v1",
        model: str = "gemma-4-E2B_q4_0-it",
        max_history: int = 10,
    ) -> None:
        super().__init__(config)
        if not api_key and not cloud.is_cloud(self.provider):
            raise ValueError("api_key is required")
        self.api_key = api_key
        self.base_url = base_url
        self.model = model
        self.max_history = max_history
        self._history = TransactionalHistory(max_turns=max_history)
        conversation = getattr(config, "conversation", None)
        self._history.set_limit(int(getattr(conversation, "history_max_messages", max_history * 2)))
        self.context_usage: Optional[dict] = None
        self.observe_context = True
        self.extra_body = dict(getattr(self._settings, "extra_body", None) or {})
        if self.provider == "llamacpp":
            for field in _OLLAMA_ONLY_FIELDS:
                self.extra_body.pop(field, None)
        self.response_max_chars = validate_response_max_chars(
            getattr(self._settings, "response_max_chars", DEFAULT_RESPONSE_MAX_CHARS))
        # The configurable character limit applies to speech only. A board
        # response needs room for its JSON items and fixed protocol markers.
        self.max_tokens = response_token_budget(self.response_max_chars)
        self._client: Optional[OpenAI] = None
        logger.info("LLM initialized: model=%s, base_url=%s, extra_body=%s", model, base_url, self.extra_body)

    # The session's engine outlives a change of language or model, so these follow
    # the configuration of the current answer.

    @property
    def _settings(self) -> Any:
        return getattr(self.config, "llm", None)

    @property
    def provider(self) -> str:
        return getattr(self._settings, "provider", "")

    @property
    def client(self) -> OpenAI:
        # Built on first use, so a wrong setting fails the turn and not the session.
        if self._client is None:
            self._client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        return self._client

    # History. A turn is begun with its question and committed with what was spoken.

    @property
    def conversation_history(self) -> list[dict[str, str]]:
        return self._history.snapshot()

    def begin_history_turn(self, message: str, *, turn_id: str) -> HistoryTransaction:
        return self._history.begin(message, turn_id=turn_id)

    def commit_history_turn(self, transaction: HistoryTransaction, *, assistant_text: str,
                            terminal_reason: str) -> None:
        self._history.commit(transaction, assistant_text=assistant_text, terminal_reason=terminal_reason)

    def commit_pending_history_turn(self, turn_id: str, *, assistant_text: str, terminal_reason: str) -> bool:
        return self._history.commit_pending(turn_id, assistant_text=assistant_text, terminal_reason=terminal_reason)

    def discard_pending_history_turn(self, turn_id: str) -> bool:
        return self._history.discard_pending(turn_id)

    def clear_history(self) -> None:
        self._history.clear()
        self.context_usage = None
        logger.info("Conversation history cleared")

    # The request.

    @property
    def _locale(self) -> str:
        return getattr(getattr(self._settings, "assistant_profile", None), "output_locale", "zh-TW")

    def _request_messages(self, message: str, system_prompt: str,
                          transaction: Optional[HistoryTransaction]) -> list[dict]:
        """The system prompt, the history and this question.

        What is added to the question is for this request only: capability
        reminders, reference material and the language hint must never be kept
        in the history as the visitor's words.
        """
        if transaction is None:
            question, dialogue = message, self._history.preview_messages(message)
        else:
            question, dialogue = transaction.user_text, self._history.request_messages(transaction)
        messages = [{"role": "system", "content": system_prompt}, *dialogue]
        if hasattr(question, "parts"):
            messages[-1] = {**messages[-1], "content": list(question.parts)}
        instructions = getattr(question, "request_instructions", "")
        if instructions:
            messages[-1] = _append_text(messages[-1], "\n\n" + instructions, part=instructions)
        hint = answer_language_hint(self._locale)
        if hint:
            messages[-1] = _append_text(messages[-1], "\n\n" + hint)
        return messages

    def _sampling(self, message: str, system_prompt: str) -> dict[str, Any]:
        """Temperature and the provider's own request fields."""
        extra_body, temperature = dict(self.extra_body), TEMPERATURE
        if self.provider != "llamacpp":
            return {"temperature": temperature, "extra_body": extra_body or None}
        extra_body.update(thinking_request_fields())
        grammar = auto_reply_grammar(
            system_prompt, max_items=getattr(getattr(self._settings, "board", None), "max_items", 8),
            board_only=getattr(message, "board_only", False), locale=self._locale)
        if grammar:
            # The protocol is system-owned; stale custom grammars must
            # not replace it when the console switches models.
            extra_body["grammar"] = grammar
            temperature = 0.0
        return {"temperature": temperature, "extra_body": extra_body or None,
                "stream_options": {"include_usage": True}}

    # Context size. The model server is never asked before the answer: the size
    # is cached per model load and provider usage arrives with the reply.

    def _capacity(self) -> Optional[int]:
        return cached_capacity(self.base_url) if self.provider == "llamacpp" else None

    def _observe_usage(self, usage: Any) -> None:
        tokens = getattr(usage, "prompt_tokens", None)
        if self.context_usage is None or not isinstance(tokens, int):
            return
        self.context_usage.update(estimated=False, source="provider usage", visual_tokens_unknown=False)
        if self.context_usage["capacity"] is None:
            # A background refresh may have finished during the reply.
            self.context_usage["capacity"] = self._capacity()
        with_input_tokens(self.context_usage, tokens)

    # The answer.

    def chat_stream(
        self,
        message: str,
        system_prompt: Optional[str] = None,
        *,
        history_transaction: Optional[HistoryTransaction] = None,
    ) -> Generator[str, None, None]:
        """Stream one answer's text; closing the generator cancels the request."""
        if system_prompt is None:
            system_prompt = with_response_length_instruction(self.system_prompt, self.response_max_chars)
        completion = None
        try:
            messages = self._request_messages(message, system_prompt, history_transaction)
            logger.info("Sending %d messages to LLM (including system prompt and history)", len(messages))
            if self.observe_context:
                with timed_stage("model_info"):
                    self.context_usage = measure_request(
                        messages, self.max_tokens, model=self.model, capacity=self._capacity())
            if cloud.is_cloud(self.provider):
                completion = cloud.stream(self._settings, messages, self.max_tokens)
                yield from completion
                return
            started = time.perf_counter()
            completion = self.client.chat.completions.create(
                model=self.model, messages=messages, stream=True, max_tokens=self.max_tokens,
                **self._sampling(message, system_prompt))
            logger.info("LLM initialization time: %.3fs", time.perf_counter() - started)
            yield from self._read(completion)
        except OpenAIError as exc:
            if _is_context_overflow(exc):
                if history_transaction is not None:
                    self._history.abort(history_transaction)
                raise ContextCapacityError("context_capacity") from exc
            logger.error("LLM API failed: %s", type(exc).__name__)
            raise
        except Exception as exc:
            logger.error("Unexpected LLM failure: %s", type(exc).__name__)
            raise
        finally:
            # Cancellation and prewarm must release the HTTP stream too.
            close = getattr(completion, "close", None)
            if callable(close):
                close()

    def _read(self, completion: Any) -> Generator[str, None, None]:
        for chunk in completion:
            self._observe_usage(getattr(chunk, "usage", None))
            if not chunk.choices:
                continue
            choice = chunk.choices[0]
            text = getattr(getattr(choice, "delta", None), "content", None)
            if text:
                yield text
            reason = getattr(choice, "finish_reason", None)
            if reason:
                logger.info("LLM finish_reason=%s max_tokens=%s target_chars=%s",
                            reason, self.max_tokens, self.response_max_chars)
