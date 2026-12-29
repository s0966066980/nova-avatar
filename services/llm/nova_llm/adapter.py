# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The LLM layer's entry point: ``LlmService`` served in-process (ADR 0027).

The core reaches the answer model, handoff decisions, AI greetings, the
weather tool, local knowledge retrieval, public web search and the owned
llama-server only through this module and ``config_section``; everything else
under ``nova_llm``, ``nova_llm.knowledge`` and ``nova_llm.web_search`` is
internal (import-linter contract ``llm-internals-private``).
"""
from __future__ import annotations

from datetime import datetime
import asyncio
from types import SimpleNamespace
from typing import Any, Callable, Iterator, Optional
from uuid import uuid4

from openai import OpenAI

from nova_contracts import CONTRACT_VERSION
from nova_contracts.common import ServiceError, ServiceHealth
from nova_contracts.llm import (
    ActivateEmbeddingModelRequest,
    BoardReceipt,
    ChatMessage,
    ContextCapacity,
    ContextCapacityExceeded,
    ContextCapacityQuery,
    CreateDatasetRequest,
    CreateTextDocumentRequest,
    DatasetSummary,
    DeleteDatasetRequest,
    DeleteDocumentRequest,
    DeleteEmbeddingWeightRequest,
    DocumentChunks,
    DocumentChunksQuery,
    DocumentContent,
    DocumentContentQuery,
    DocumentSummary,
    DocumentsQuery,
    DownloadEmbeddingModelRequest,
    EmbeddingModelInfo,
    EmbeddingModelsResponse,
    FragmentReviewRequest,
    FragmentVerdict,
    GpuOffload,
    FollowUpRequest,
    FollowUps,
    Greeting,
    GreetingReceipt,
    GreetingRequest,
    HandoffDecision,
    HandoffRequest,
    HistoryLimit,
    KnowledgeDatasets,
    KnowledgeDocuments,
    KnowledgeStatus,
    LlmEngineSettings,
    LlmService,
    LlmSession,
    LlmSettings,
    LocalModel,
    LocalModels,
    LocalModelsQuery,
    LocalServer,
    LocalServerQuery,
    LocalServerSettings,
    LocalServerStatus,
    MemoryQuery,
    Outcome,
    PrewarmRequest,
    PrewarmResult,
    ReindexAllResult,
    ReindexDatasetRequest,
    ReindexResult,
    ReplyEvent,
    ReplyRequest,
    ReplyRules,
    Retrieval,
    RetrievalRequest,
    SessionHistory,
    SessionMemory,
    SessionProfile,
    SessionRecords,
    SessionRef,
    SpokenTurn,
    TurnCommit,
    TurnRef,
    UpdateDatasetRequest,
    UpdateDocumentRequest,
    UploadDocumentRequest,
    WeatherQuery,
    WeatherReport,
    WeatherTool,
    WebSearchPlan,
    WebSearchPlanRequest,
    WebSearchRequest,
    WebSearchResult,
    WebSummary,
    WebSummaryRequest,
)
from nova_contracts.locales import foreign_language
from nova_llm import cloud, follow_ups, greeting as greetings
from nova_llm import llamacpp
from nova_llm.context_usage import ContextCapacityError, deployed_capacity
from nova_llm.cloud_settings import cloud_settings, CloudSettingsError
from nova_llm.endpoints import LLMEndpoint, resolve_endpoint
from nova_llm.handoff import HandoffContext, RoleCandidate, RoutingClients, RoutingError, route
from nova_llm.prewarm import prewarm_local_llm
from nova_llm.reply_events import review_fragment
from nova_llm.request_context import RequestQuestion, with_activation_rule, with_reference_rule
from nova_llm.service import EngineFactory, LlmSessions
from nova_llm.engines import DEFAULT_ENGINE, ENGINES
from nova_llm.knowledge.service import KnowledgeError, KnowledgeService, retrieval_prompt
from nova_llm.knowledge.text_rules import closure_today
from nova_llm.tools.weather import CwaWeather, WeatherQuery as CwaQuery, weather_prompt
from nova_core.utils.logging import logger
from nova_llm.web_search import planner, synthesis
from nova_llm.web_search import service as web


class InProcessLlmService:
    """The answer model and its tools, with every conversation's memory in this process."""

    def __init__(
        self,
        *,
        create_engine: Optional[EngineFactory] = None,
        routing_client_factory: Callable[..., Any] = OpenAI,
        weather: Optional[CwaWeather] = None,
        generate_greeting: Optional[Callable] = None,
        knowledge: Optional[KnowledgeService] = None,
    ) -> None:
        # By default each conversation's engine is the one its settings select.
        self._sessions = LlmSessions(create_engine or _create_selected_engine)
        # Every turn routes through the same pooled clients; worker threads
        # may route concurrently.
        self._routing_clients = RoutingClients(routing_client_factory)
        self._weather = weather or CwaWeather()
        # Replaces the greeting's model call (``generate(config, messages)``).
        self._generate_greeting = generate_greeting
        self._knowledge = knowledge or KnowledgeService()

    def health(self) -> ServiceHealth:
        return ServiceHealth(contract_version=CONTRACT_VERSION, engine="openai-compatible",
                             ready=True)

    def apply_engine(self, settings: LlmEngineSettings) -> LlmEngineSettings:
        self._sessions.switch_endpoint(
            model=settings.model,
            base_url=settings.base_url or None,
            extra_body=settings.extra_body,
            api_key=settings.api_key or None,
            max_tokens=settings.max_tokens,
            response_max_chars=settings.response_max_chars,
            system_prompt=settings.system_prompt,
            reset_history=settings.reset_history,
        )
        return settings

    # ------------------------------------------------------------ replies

    def reply(self, request: ReplyRequest) -> Iterator[ReplyEvent]:
        session = request.session
        config = _config_view(session, request.rules)
        if cloud.is_cloud(session.settings.provider):
            allow_knowledge = config.llm.allow_knowledge
            request = request.model_copy(update={
                "question": request.question.model_copy(update={"parts": ()}),
                "retrieval": request.retrieval if allow_knowledge else (),
                "role_context": (request.role_context if allow_knowledge else (
                    "此端點未獲准讀取本機知識庫。若問題涉及場域事實且未取得官方公開資料，"
                    "請直接說明這一輪沒有可確認的資料。")),
            })
        if config.llm.engine == DEFAULT_ENGINE:
            _ensure_local_server(config)
        llm, greeting = self._sessions.prepare_reply(session.session_id, config)
        rag_context = _reply_context(request)
        if greeting:
            rag_context += "\n最近一次實際播出的招呼（只供理解訪客追問）：\n" + greeting
        message = _message(request)
        if request.reply_mode == "auto" or request.reply_mode is None and request.report_mode:
            message = with_activation_rule(message, request.rules.activation)
        turn_id = request.turn_id or uuid4().hex
        transaction = llm.begin_history_turn(message, turn_id=turn_id)
        if config.llm.allow_knowledge and (request.retrieval or llm._history.has_knowledge()
                                           or request.role_context):
            transaction.knowledge_revision = config.llm.knowledge_revision
            llm.knowledge_board_revision = transaction.knowledge_revision
        try:
            yield from llm.reply_events(
                message,
                turn_id=turn_id,
                rules_snapshot=request.rules,
                history_transaction=transaction,
                reply_mode=request.reply_mode,
                report_mode=request.report_mode,
                report_board=request.report_board,
                incremental_board=request.incremental_board,
                stream_speech=request.stream_speech,
                rag_context=rag_context,
            )
        except ContextCapacityError as exc:
            raise ContextCapacityExceeded(str(exc)) from exc
        except Exception as exc:
            logger.error("LLM service failed: %s", type(exc).__name__)
            raise

    def review_fragment(self, request: FragmentReviewRequest) -> FragmentVerdict:
        return review_fragment(request.context, request.state, request.fragment)

    # ------------------------------------------------------------ memory

    def begin_turn(self, request: SpokenTurn) -> None:
        self._sessions.begin_turn(request.session.session_id, _config_view(request.session),
                                  request.question, request.turn_id)

    def commit_turn(self, request: TurnCommit) -> Outcome:
        return Outcome(done=self._sessions.commit_turn(
            request.session_id, request.turn_id, assistant_text=request.assistant_text,
            terminal_reason=request.terminal_reason))

    def discard_turn(self, request: TurnRef) -> Outcome:
        return Outcome(done=self._sessions.discard_turn(request.session_id, request.turn_id))

    def remember_greeting(self, request: GreetingReceipt) -> None:
        self._sessions.remember_greeting(request.session_id, request.text,
                                         profile_id=request.profile_id)

    def acknowledge_board_item(self, request: BoardReceipt) -> Outcome:
        return Outcome(done=self._sessions.acknowledge_board_item(
            request.session_id, turn_id=request.turn_id, board_id=request.board_id,
            item_index=request.item_index))

    def clear_history(self, request: SessionRef) -> None:
        self._sessions.clear(request.session_id, request.profile_id)

    def remove_session(self, request: SessionRef) -> None:
        self._sessions.remove(request.session_id)

    def select_profile(self, request: SessionProfile) -> None:
        self._sessions.select_profile(request.session_id, request.profile_id)

    def session_history(self, request: SessionRef) -> SessionHistory:
        return SessionHistory(messages=tuple(
            ChatMessage(role=message["role"], content=message["content"])
            for message in self._sessions.history(request.session_id, request.profile_id)))

    def session_memory(self, request: MemoryQuery) -> SessionMemory:
        return SessionMemory(**self._sessions.memory(request.session_id, request.limit,
                                                     request.profile_id))

    def set_history_limit(self, request: HistoryLimit) -> None:
        self._sessions.set_history_limit(request.session_id, request.limit)

    def has_session_records(self, request: SessionRef) -> SessionRecords:
        return SessionRecords(present=self._sessions.has_records(request.session_id))

    # ------------------------------------------------------------ handoff, greeting, weather

    def route_handoff(self, request: HandoffRequest) -> HandoffDecision:
        config = _settings_view(request.settings, locale=request.locale)
        members = [RoleCandidate(id=c.id, name=c.name, main=c.main, description=c.description,
                                 rules=c.rules, weather_site=c.weather_site)
                   for c in request.candidates]
        context = HandoffContext(
            current_role=request.current_role,
            history=[message.model_dump() for message in request.history],
            confirmed=dict(request.confirmed))
        try:
            decision = route(config, request.question, members, context,
                             clients=self._routing_clients, explain=request.explain)
        except RoutingError as exc:
            raise ServiceError(str(exc)) from exc
        return HandoffDecision(**decision)

    async def generate_greeting(self, request: GreetingRequest) -> Greeting:
        try:
            text = await greetings.generate_greeting(
                _settings_view(request.settings), request.prompt,
                min_chars=request.min_chars, max_chars=request.max_chars,
                generate=self._generate_greeting, timeout=request.timeout_seconds)
        except greetings.GreetingGenerationError as exc:
            raise ServiceError(str(exc)) from exc
        return Greeting(text=text)

    async def suggest_follow_ups(self, request: FollowUpRequest) -> FollowUps:
        config = _settings_view(request.settings, locale=request.locale)
        if config.llm.engine != DEFAULT_ENGINE:
            return FollowUps()
        # An endpoint without permission to read the knowledge base never receives its text.
        shared = not cloud.is_cloud(config.llm.provider) or config.llm.allow_knowledge
        try:
            questions = await follow_ups.suggest_follow_ups(
                config, question=request.question, answer=request.answer,
                material=request.material if shared else (), asked=request.asked,
                locale=request.locale, timeout=request.timeout_seconds)
        except follow_ups.FollowUpError as exc:
            raise ServiceError(str(exc)) from exc
        return FollowUps(questions=tuple(questions))

    def weather_tool(self) -> WeatherTool:
        return WeatherTool(configured=bool(self._weather.configured))

    async def query_weather(self, query: WeatherQuery) -> WeatherReport:
        facts = await self._weather.query(CwaQuery(
            query.county, query.town, query.kind, query.start_date, query.end_date, query.as_of))
        return WeatherReport(facts=facts)

    # ------------------------------------------------------------ knowledge

    def knowledge_status(self) -> KnowledgeStatus:
        return self._knowledge.status()

    async def list_datasets(self) -> KnowledgeDatasets:
        try:
            return await self._knowledge.list_datasets()
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def create_dataset(self, request: CreateDatasetRequest) -> DatasetSummary:
        try:
            return await self._knowledge.create_dataset(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def update_dataset(self, request: UpdateDatasetRequest) -> DatasetSummary:
        try:
            return await self._knowledge.update_dataset(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def delete_dataset(self, request: DeleteDatasetRequest) -> Outcome:
        try:
            return await self._knowledge.delete_dataset(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def reindex_dataset(self, request: ReindexDatasetRequest) -> ReindexResult:
        try:
            return await self._knowledge.reindex_dataset(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def reindex_all(self) -> ReindexAllResult:
        try:
            return await self._knowledge.reindex_all()
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def list_documents(self, query: DocumentsQuery) -> KnowledgeDocuments:
        try:
            return await self._knowledge.list_documents(query)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def upload_document(self, request: UploadDocumentRequest) -> DocumentSummary:
        try:
            return await self._knowledge.upload_document(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def create_text_document(self, request: CreateTextDocumentRequest) -> DocumentSummary:
        try:
            return await self._knowledge.create_text_document(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def get_document_content(self, query: DocumentContentQuery) -> DocumentContent:
        try:
            return await self._knowledge.get_document_content(query)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def update_document(self, request: UpdateDocumentRequest) -> DocumentSummary:
        try:
            return await self._knowledge.update_document(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def get_document_chunks(self, query: DocumentChunksQuery) -> DocumentChunks:
        try:
            return await self._knowledge.get_document_chunks(query)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def delete_document(self, request: DeleteDocumentRequest) -> Outcome:
        try:
            return await self._knowledge.delete_document(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def retrieve(self, request: RetrievalRequest) -> Retrieval:
        try:
            return await self._knowledge.retrieve(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def list_embedding_models(self) -> EmbeddingModelsResponse:
        try:
            return await self._knowledge.list_embedding_models()
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def download_embedding_model(
        self, request: DownloadEmbeddingModelRequest
    ) -> EmbeddingModelInfo:
        try:
            return await self._knowledge.download_embedding_model(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def activate_embedding_model(
        self, request: ActivateEmbeddingModelRequest
    ) -> EmbeddingModelsResponse:
        try:
            return await self._knowledge.activate_embedding_model(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    async def delete_embedding_weight(self, request: DeleteEmbeddingWeightRequest) -> Outcome:
        try:
            return await self._knowledge.delete_embedding_weight(request)
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    def ensure_embedding_server(self) -> None:
        try:
            self._knowledge.ensure_embedding_server()
        except KnowledgeError as exc:
            raise ServiceError(str(exc)) from exc

    # ------------------------------------------------------------ web search

    async def plan_web_search(self, request: WebSearchPlanRequest) -> WebSearchPlan:
        decision = await planner.plan(_settings_view(request.settings), request.question,
                                      list(request.previous_queries))
        return WebSearchPlan(**decision)

    async def search_web(self, request: WebSearchRequest) -> WebSearchResult:
        return WebSearchResult.model_validate(
            await web.search(request.query, list(request.allowed_domains)))

    async def summarize_web(self, request: WebSummaryRequest) -> WebSummary:
        selection = await synthesis.summarize(_settings_view(request.settings), request.question,
                                              request.result.model_dump())
        return WebSummary(selection=selection,
                          quote=synthesis.direct_quote(selection, request.locale))

    # ------------------------------------------------------------ owned llama-server

    def start_local_server(self, settings: LocalServerSettings) -> LocalServer:
        try:
            base_url = llamacpp.ensure_server(
                settings.model, extra_dir=settings.models_dir, host=settings.host,
                port=settings.port, ctx=settings.ctx, threads=settings.threads,
                allow_partial_offload=settings.allow_partial_offload)
        except Exception as exc:
            raise ServiceError(str(exc)) from exc
        return LocalServer(base_url=base_url)

    def stop_local_server(self) -> None:
        llamacpp.shutdown_llama_server()

    def local_server_status(self, query: LocalServerQuery) -> LocalServerStatus:
        return LocalServerStatus(**llamacpp.server_status(query.host, query.port))

    def local_server_offload(self) -> GpuOffload:
        offload = llamacpp.gpu_offload_status()
        return GpuOffload(known=False) if offload is None else GpuOffload(known=True, **offload)

    def list_local_models(self, query: LocalModelsQuery) -> LocalModels:
        binary = llamacpp.find_llama_server()
        return LocalModels(models=tuple(LocalModel(**item) for item in
                                        llamacpp.list_gguf_models(query.models_dir)),
                           binary=str(binary) if binary else "")

    def prewarm(self, request: PrewarmRequest) -> PrewarmResult:
        if request.settings.engine != DEFAULT_ENGINE:
            return PrewarmResult(ready=True)  # nothing to warm: no model server
        config = _settings_view(request.settings, rules=request.rules)
        return PrewarmResult(ready=prewarm_local_llm(config, timeout_seconds=request.timeout_seconds))

    def context_capacity(self, query: ContextCapacityQuery) -> ContextCapacity:
        return ContextCapacity(capacity=deployed_capacity(query.base_url))

    async def close_connections(self) -> None:
        # Turns have ended; release the connections retrieval reused across them.
        self._knowledge.close()
        self._routing_clients.close()


def create_llm_service() -> LlmService:
    """The process's LLM service; the core creates one at startup and shares it.

    The in-process service owns the llama-server child process, so SIGINT and
    SIGTERM stop it too (even during model loading).
    """
    llamacpp.install_shutdown_handlers()
    return InProcessLlmService()


# ---------------------------------------------------------------- requests -> internals


class _AttachedQuestion(str):
    """Only the current request carries images; history keeps the text."""

    def __new__(cls, text, parts):
        value = super().__new__(cls, text)
        value.parts = list(parts)
        return value


def _message(request: ReplyRequest) -> str:
    question = request.question
    message: str = question.text
    if question.parts:
        message = _AttachedQuestion(question.text, question.parts)
    web_evidence = request.web
    if web_evidence is not None and web_evidence.result.sources:
        selection = web_evidence.selection.model_dump() if web_evidence.selection else None
        message = RequestQuestion(message, web.answer_instructions(
            web_evidence.result.model_dump(), selection,
            today=datetime.now().date().isoformat(), knowledge_matched=bool(request.retrieval)))
        message.web_evidence = True
    elif web_evidence is not None and request.retrieval:
        # The web was tried and yielded nothing: the knowledge base answers, flagged as unverified.
        message = RequestQuestion(message, web.unverified_instructions(
            today=datetime.now().date().isoformat()))
    elif request.retrieval:
        today = datetime.now().date()
        # The passages' titles name the subject when the visitor asks in another language.
        topic = "\n".join([question.text, *(chunk.document_name for chunk in request.retrieval)])
        message = with_reference_rule(message, today.isoformat(), closure_today(
            topic, [chunk.content for chunk in request.retrieval], today),
            foreign=bool(foreign_language(request.session.settings.assistant_profile.output_locale)))
    return message


def _reply_context(request: ReplyRequest) -> str:
    """Retrieved knowledge, then the role's confirmed facts and weather, before the rules."""
    context = retrieval_prompt([chunk.model_dump() for chunk in request.retrieval])
    facts = request.role_context
    if request.weather is not None:
        facts += "\n" + weather_prompt(request.weather.facts)
    if facts:
        context += "\n" + facts
    return context


def _create_selected_engine(*, config, **options):
    """The model client of one conversation: the engine its settings name."""
    engine = ENGINES.get(config.llm.engine)
    if engine is None:
        raise ServiceError(f"unknown LLM engine: {config.llm.engine!r}")
    return engine(config=config, **options)


def _ensure_local_server(config) -> None:
    """Start the owned llama-server when the answer needs it and it is not running."""
    llm = config.llm
    if llm.provider != "llamacpp" or not llm.llamacpp_model:
        return
    if llamacpp.server_status(llm.llamacpp_host, llm.llamacpp_port)["running"]:
        return
    logger.warning("llama-server 未在執行，正在自動啟動...")
    llm.base_url = llamacpp.ensure_server(
        llm.llamacpp_model, extra_dir=llm.llamacpp_dir, host=llm.llamacpp_host,
        port=llm.llamacpp_port, ctx=llm.llamacpp_ctx, threads=llm.llamacpp_threads,
        allow_partial_offload=llm.llamacpp_allow_partial_offload)


def _settings_view(settings: LlmSettings, *, locale: Optional[str] = None,
                   rules: Optional[ReplyRules] = None, history_max_messages: int = 20,
                   profile_id: str = "", snapshot: bool = False):
    """The attribute-shaped configuration the layer's internals read."""
    profile = settings.assistant_profile
    server = settings.local_server
    record = {}
    if settings.endpoint and cloud.is_cloud(settings.provider):
        endpoint = LLMEndpoint(settings.endpoint, settings.provider, settings.base_url)
        record = cloud_settings.get(endpoint)
    llm = SimpleNamespace(
        api_key=settings.api_key or record.get("api_key", ""),
        endpoint=settings.endpoint,
        allow_knowledge=bool(record.get("allow_knowledge", False)),
        knowledge_revision=record.get("knowledge_revision", 0),
        base_url=settings.base_url,
        model=settings.model,
        provider=settings.provider,
        engine=settings.engine,
        extra_body=dict(settings.extra_body),
        response_max_chars=settings.response_max_chars,
        board=SimpleNamespace(enabled=True, max_items=settings.board_max_items),
        reply_rules=rules,
        system_prompt=settings.system_prompt,
        venue_identity=settings.venue_identity,
        assistant_profile=SimpleNamespace(
            **profile.model_dump(exclude={"forbidden_self_names"}),
            forbidden_self_names=list(profile.forbidden_self_names)),
        llamacpp_model=server.model if server else "",
        llamacpp_dir=server.models_dir if server else "",
        llamacpp_host=server.host if server else "127.0.0.1",
        llamacpp_port=server.port if server else 8080,
        llamacpp_ctx=server.ctx if server else 8192,
        llamacpp_threads=server.threads if server else 0,
        llamacpp_allow_partial_offload=server.allow_partial_offload if server else False,
    )
    conversation = SimpleNamespace(locale=locale or profile.output_locale,
                                   history_max_messages=history_max_messages)
    return SimpleNamespace(llm=llm, conversation=conversation, profile_id=profile_id,
                           conversation_snapshot=snapshot)


def _config_view(session: LlmSession, rules: Optional[ReplyRules] = None):
    return _settings_view(session.settings, rules=rules,
                          history_max_messages=session.history_max_messages,
                          profile_id=session.profile_id, snapshot=session.snapshot)


CloudModelError = cloud.CloudModelError
cloud_models = cloud.models


def managed_endpoint(llm, name):
    endpoint = resolve_endpoint(llm, name)
    if not endpoint.cloud:
        raise CloudModelError("請選擇支援 API Key 的回答模型端點")
    return endpoint


async def test_cloud_model(endpoint, model, *, api_key=None):
    key = (await asyncio.to_thread(endpoint.effective))[0] if api_key is None else api_key
    settings = SimpleNamespace(provider=endpoint.provider, base_url=endpoint.base_url,
                               api_key=key, model=model)
    result = await cloud.complete(settings, [
        {"role": "user", "content": "Reply with the single word OK."},
    ], 256, timeout=15)
    if not result.strip():
        raise CloudModelError("指定模型沒有傳回可用的文字")


def update_cloud_endpoint(endpoint, **patch):
    try:
        with cloud_settings.lock:
            old = cloud_settings.get(endpoint)
            if patch.get("allow_knowledge") is False and old.get("allow_knowledge"):
                patch["knowledge_revision"] = old.get("knowledge_revision", 0) + 1
            cloud_settings.update(endpoint, **patch)
    except CloudSettingsError as exc:
        raise CloudModelError(str(exc)) from None
    return endpoint.cloud_status()


__all__ = ["InProcessLlmService", "create_llm_service", "CloudModelError",
           "cloud_models", "managed_endpoint", "test_cloud_model", "update_cloud_endpoint"]
