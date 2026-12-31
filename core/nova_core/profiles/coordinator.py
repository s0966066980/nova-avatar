# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Shared role defaults and an independent role coordinator per conversation."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
import time
from uuid import uuid4

from nova_contracts.common import ServiceError
from nova_contracts.llm import LocalModelsQuery, SessionProfile, SessionRef, WeatherQuery
from nova_contracts.locales import localized
from nova_contracts.tts import TtsError, VoicePreparation
from nova_llm.adapter import CloudModelError, test_cloud_model
from nova_llm.config_section import is_cloud, local_server_identity, local_server_settings, resolve_endpoint
from nova_core.profiles.knowledge_scope import prepare_own_sites
from nova_core.profiles.media import TransitionMedia
from nova_core.profiles.routing import route_question, weather_member
from nova_tts.config_section import TTSConfig
from nova_core.greetings.content import validate_content
from nova_core.profiles.composition import (
    MAIN_ANNOUNCEMENTS, enabled_profiles, incompatibility, live_members, main_profile_id, referenced_media, transition,
)
from nova_core.profiles.store import ProfileError, ProfileStore, profile_config
from nova_tts import config_section as tts_section
from nova_core.utils.async_work import settle_thread_mutation
from nova_core.utils.logging import logger
from nova_core.utils.memory import settle_heap

# Upper bound on one handoff decision, local or cloud; on expiry the current
# role answers the turn.
ROUTING_TIMEOUT_SECONDS = 8.0
ROUTING_FAILED = "本輪未完成角色判斷，由目前角色回答"

# The plan of a turn the current main role answers itself. It is also the
# plan a concurrently started main answer assumes before routing decides.
ANSWER_CONTEXT = "本輪未取得即時氣象資料，不可提供實際即時天氣數值。"
# Spoken when an English conversation reaches a member without an English announcement.
MEMBER_ANNOUNCEMENT_EN = "I will ask our specialist to help with your question."


def roster(library) -> dict:
    """Profile id -> handoff entry of every role a turn may reach: the main avatar, then live members."""
    composition = library["composition"]
    return {composition["main"]["profile_id"]: composition["main"],
            **{m["profile_id"]: m for m in live_members(library)}}


def announcement(library, target_id, locale) -> str:
    """The sentence the current role says before handing over: the target's own."""
    entry = roster(library)[target_id]
    if target_id == main_profile_id(library):
        english, japanese, korean = (MAIN_ANNOUNCEMENTS["announcement_en"],
                                     "続きはメインのアバターがご案内します。", "이어서 메인 아바타가 안내해 드리겠습니다.")
    else:
        english, japanese, korean = (MEMBER_ANNOUNCEMENT_EN,
                                     "このご質問は専門のアバターがお答えします。", "이 질문은 전문 아바타가 답변해 드리겠습니다.")
    # Administrators write the Chinese and English sentences; the others are fixed.
    return localized(locale, entry["announcement"], entry["announcement_en"] or english, japanese, korean)


async def _bind_avatar(avatar, config, data):
    # Cancellation must settle the worker before cleanup releases the avatar.
    task = asyncio.create_task(asyncio.to_thread(avatar.bind_profile, config, data))
    try:
        await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


class ConversationRoles:
    """One conversation owns its current role, transition and pending handoff."""

    def __init__(self, manager, voice):
        self.manager, self.voice = manager, voice
        self.base_config = deepcopy(voice.config)
        self.library = deepcopy(getattr(voice.config, "role_library_snapshot", manager.library))
        self.assets = manager.assets
        self.router, self.media = manager.router, manager.media
        self.main_id = main_profile_id(self.library)
        self.roster = roster(self.library)
        self.current_id = self.main_id
        self.phase = "ready" if manager.enabled else "disabled"
        self.error = ""
        self.profiles_applied = manager.profiles_applied
        self.pending, self.continuations, self.confirmed = {}, {}, {}
        self._lock = asyncio.Lock()
        self._transition_event = None
        self._transition_id = ""
        self._transition_owner = None

    @property
    def enabled(self):
        return bool(len(self.roster) > 1 and self.phase != "disabled")

    @property
    def profiles(self):
        return {p["id"]: p for p in self.library["profiles"]}

    def snapshot(self):
        return dict(enabled=self.enabled, phase=self.phase,
                    sessionid=self.voice.sessionid,
                    active_profile_id=self.current_id, main_profile_id=self.main_id,
                    member_ids=list(self.roster)[1:],
                    active_revision=self.library["revision"], error=self.error,
                    weather_configured=self.manager.weather_configured(),
                    profiles_applied=self.profiles_applied,
                    active_avatar_id=self.profiles[self.current_id]["avatar_id"]
                        if self.profiles_applied or self.enabled else "",
                    can_return=self.enabled and self.current_id != self.main_id
                               and self.phase == "ready", applying=False)

    def notify(self, session=None):
        self.voice._emit("role_state", **self.snapshot())
        self.voice._refresh_gate()

    def input_allowed(self, session):
        return session is self.voice and self.phase in {"ready", "announcement", "disabled"}

    def all_idle(self):
        return self.voice._is_conversation_idle()

    def _bind(self, voice, profile_id):
        profile = self.profiles[profile_id]
        config = profile_config(self.base_config, profile)
        config.conversation_snapshot = True
        voice.avatar.bind_profile(config, self.assets[profile["avatar_id"]])
        self._finish_binding(voice, profile_id)

    async def _bind_async(self, voice, profile_id):
        profile = self.profiles[profile_id]
        config = profile_config(self.base_config, profile)
        config.conversation_snapshot = True
        # Binding waits for the asset lock, which the renderer holds while it
        # composes a frame. Keep RTP pacing on the event loop meanwhile.
        await _bind_avatar(voice.avatar, config, self.assets[profile["avatar_id"]])
        self._finish_binding(voice, profile_id)

    def _finish_binding(self, voice, profile_id):
        voice.config = voice.avatar.config
        if hasattr(voice, "bind_conversation"):
            voice.bind_conversation()
        voice._turn_context = None
        self.manager.select_llm_profile(voice.sessionid, profile_id)
        voice.avatar.renderer.ensure_role_presentation()
        if voice._media_player is not None:
            voice._media_player.discard_stale_media()

    def continues(self, voice, turn_id):
        """True when this turn answers a handoff; its plan needs no routing."""
        continuation = self.continuations.get(voice.sessionid)
        return bool(continuation
                    and continuation.get('target_profile_id') == self.current_id
                    and continuation.get('target_turn') == turn_id)

    def speculative_plan(self):
        """The plan of a turn routing keeps with the current role, adding no facts.

        An answer started before routing decides uses this plan; a routed plan
        equal to it releases that answer, any other plan replaces it. The
        weather tool holder always routes to a lookup or a question instead.
        """
        holder = weather_member(self.library)
        if holder is not None and self.current_id == holder["profile_id"]:
            return {"weather": None, "context": ""}
        return {"context": ANSWER_CONTEXT}

    async def before_generate(self, voice, text, turn_id, generation):
        if not self.enabled:
            return None
        sid = voice.sessionid
        continuation = self.continuations.get(sid)
        if continuation:
            if (continuation.get('target_profile_id') != self.current_id
                    or continuation.get('target_turn') != turn_id):
                self.cancel(sid)
            else:
                self.continuations.pop(sid)
                result = await continuation["weather_task"] if continuation.get("weather_task") else None
                return {"weather": result, "context": continuation.get("context", "")}
        if not self.input_allowed(voice):
            return {"cancelled": True}
        self.error = ""
        self.notify(voice)
        try:
            route = await asyncio.wait_for(asyncio.to_thread(
                self.router, voice.config, self.library, self.current_id, text,
                self.manager.llm_history(sid), self.confirmed.get(sid, {})), ROUTING_TIMEOUT_SECONDS)
        except (ProfileError, asyncio.TimeoutError) as exc:
            if not voice._is_current(turn_id, generation):
                return {"cancelled": True}
            # A failed decision keeps the current role (ADR 0022): its answer is
            # already being generated, and the turn neither fails nor counts
            # toward the reply circuit.
            reason = "逾時" if isinstance(exc, asyncio.TimeoutError) else str(exc)
            logger.warning("Handoff routing failed; current role answers role=%s reason=%s",
                           self.current_id, reason)
            self.error = ROUTING_FAILED
            self.notify(voice)
            plan = self.speculative_plan()
            # The weather holder's plan expects a lookup; without one it must
            # not state live weather values.
            return plan if plan.get("context") else {"weather": None, "context": ANSWER_CONTEXT}
        if not voice._is_current(turn_id, generation):
            return {"cancelled": True}
        target_id = route["target"]
        if target_id is None:
            return {"fixed": route.get("clarification") or "請問您想先詢問哪個主題？"}
        if target_id not in self.roster:
            # Only the main avatar and live members can answer (ADR 0023).
            logger.warning("角色判斷選了不在當次角色組合中的角色 %s", target_id)
            return {"fixed": "目前無法確認問題的接手方式，請再說一次您的問題。"}
        holder = weather_member(self.library)
        weather_turn = holder is not None and target_id == holder["profile_id"]
        if target_id == self.current_id and not weather_turn:
            return self.speculative_plan()
        target = self.profiles[target_id]
        if getattr(voice, 'attachments', None) and voice.attachments.selection:
            from nova_core.server.attachments import vision_ready
            target_config = profile_config(self.base_config, target)
            voice.apply_console_answer_model(target_config)
            if not await asyncio.to_thread(vision_ready, target_config):
                voice._emit('attachment_status', state='error', error='handoff_vision_unavailable')
                return {'fixed': localized(
                    voice._conversation['locale'], '接手角色目前無法讀取附件，請取消勾選附件，或由管理者套用相容模型後重試。',
                    'This role cannot read the attachments. Please deselect them or ask an administrator to select a compatible model.',
                    'この担当は添付ファイルを読み取れません。添付の選択を外すか、管理者に対応モデルの適用をご依頼ください。',
                    '이 담당자는 첨부 파일을 읽을 수 없습니다. 첨부 선택을 해제하거나 관리자에게 호환 모델 적용을 요청해 주세요.')}
            if not voice._is_current(turn_id, generation):
                return {'cancelled': True}
        weather_task = None
        if weather_turn:
            if not route.get("county"):
                return {"fixed": "請問您想查詢哪個縣市的天氣？"}
            town = route.get("town", "")
            self.confirmed[sid] = {"county": route["county"], "town": town}
            weather_query = WeatherQuery(county=route["county"], town=town, kind=route["kind"],
                                         start_date=route["start_date"], end_date=route["end_date"],
                                         as_of=route.get("accepted_at", ""))
            weather_task = asyncio.create_task(self.manager.query_weather(weather_query))
        if self.current_id == target_id:
            result = await weather_task if weather_task else None
            return {"weather": result, "context": route.get("context", "")}
        pending = dict(id=uuid4().hex, question=text, source_turn=turn_id,
                       target_profile_id=target_id,
                       generation=generation, weather_task=weather_task,
                       context=route.get("context", ""), readers={})
        self.pending[sid] = pending
        try:
            edge = self.edge(self.current_id, target_id)
            if edge["kind"] == "video":
                info, path = self.media.get(edge["asset_id"])
                for other in (self.voice,):
                    pending["readers"][other.sessionid] = await asyncio.to_thread(
                        self.manager.open_transition_clip, path, info["frames"])
        except asyncio.CancelledError:
            self.cancel(sid)
            raise
        except Exception:
            # A clip failure has a specified built-in fallback.
            for reader in pending["readers"].values():
                reader.close()
            pending["readers"] = {}
        if not voice._is_current(turn_id, generation):
            self.cancel(sid)
            return {"cancelled": True}
        self.phase = "announcement"
        self.notify()
        return {"fixed": announcement(self.library, target_id, voice._conversation['locale']),
                "handoff_id": pending["id"]}

    def edge(self, source, target):
        return transition(self.library, source, target)

    def cancel(self, sid):
        pending = self.pending.pop(sid, None)
        continuation = self.continuations.pop(sid, None)
        for item in (pending, continuation):
            if item:
                task = item.get("weather_task")
                if task and not task.done():
                    task.cancel()
                for reader in item.get("readers", {}).values():
                    reader.close()
        if pending and self.phase == "announcement":
            self.phase = "ready"
            self.notify()

    async def after_playback(self, voice, completed_turn):
        pending = self.pending.get(voice.sessionid)
        if not pending or pending["source_turn"] != completed_turn:
            return
        try:
            await self._switch(pending['target_profile_id'], voice,
                               transition_id=pending["id"], readers=pending["readers"])
            if self.pending.pop(voice.sessionid, None) is not pending:
                return
            pending["readers"] = {}
            self.continuations[voice.sessionid] = pending
            result = await voice.start_text_turn(pending["question"], interrupt=False,
                                                 _handoff_id=pending["id"])
            voice._emit("role_handoff", handoff_id=pending["id"],
                        source_turn_id=completed_turn, target_turn_id=result["turn_id"])
        except asyncio.CancelledError:
            if (self.pending.get(voice.sessionid) is pending
                    or self.continuations.get(voice.sessionid) is pending):
                self.cancel(voice.sessionid)
            raise
        except Exception:
            if (self.pending.get(voice.sessionid) is not pending
                    and self.continuations.get(voice.sessionid) is not pending):
                return
            self.cancel(voice.sessionid)
            self.error = "角色交接暫時無法完成，請再試一次"
            self.phase = "ready"
            self.notify()

    def video_committed(self, sid, eventpoint):
        if (isinstance(eventpoint, dict) and sid == self._transition_owner
                and eventpoint.get("role_transition_id") == self._transition_id
                and eventpoint.get("role_transition_end") and self._transition_event is not None):
            self._transition_event.set()

    async def _switch(self, target, owner, *, transition_id=None, readers=None):
        if self.phase == "transition" or self._lock.locked():
            raise ProfileError("角色正在轉場，請稍候", 409)
        async with self._lock:
            for voice in (self.voice,):
                if hasattr(voice, "greetings") and not voice.greeting_playback.returning:
                    voice.greetings.reset(stop_playing=True)
            source = self.current_id
            if source == target:
                return
            requested_at = time.monotonic()
            edge = self.edge(source, target)
            readers = readers or {}
            transition_id = transition_id or uuid4().hex
            self.phase = "transition"
            self._transition_id, self._transition_owner = transition_id, owner.sessionid
            self._transition_event = asyncio.Event()
            self.notify()
            try:
                voices = (self.voice,)
                prepared = []
                for voice in voices:
                    requested, paused = voice._capture_requested, voice._manual_pause
                    # Interrupting also cancels a pending handoff, so an upload that
                    # merely keeps the session busy must not trigger it.
                    if voice.has_active_turn():
                        await voice.interrupt()
                    else:
                        voice._generation += 1
                    voice._capture_requested, voice._manual_pause = requested, paused
                    voice._emit("board_clear")
                    voice._emit("role_clear")
                    reader = readers.get(voice.sessionid)
                    if reader is None and edge["kind"] == "video":
                        try:
                            info, path = self.media.get(edge["asset_id"])
                            reader = await asyncio.to_thread(
                                self.manager.open_transition_clip, path, info["frames"])
                        except Exception:
                            reader = None
                    if reader:
                        readers[voice.sessionid] = reader
                    actual_edge = edge if edge["kind"] != "video" or reader else {
                        "kind": "effect", "effect": "fade", "duration": .6}
                    renderer = voice.avatar.renderer
                    renderer.begin_role_transition(transition_id, actual_edge, clip=reader,
                                                   started_at=time.monotonic() + 3600)
                    prepared.append((voice, renderer))
                for voice, _ in prepared:
                    await self._bind_async(voice, target)
                started = time.monotonic()
                for _, renderer in prepared:
                    renderer.start_role_transition(started)
                duration = max((r.frames / 25 for r in readers.values()), default=edge.get("duration", .6))
                for voice, _ in prepared:
                    voice._emit("role_transition_started", transition_id=transition_id,
                        source_profile_id=source, target_profile_id=target,
                        preparation_seconds=started-requested_at, duration_seconds=duration)
                if owner._media_player is not None:
                    await asyncio.wait_for(self._transition_event.wait(), timeout=max(2.6, duration + 3))
                else:
                    await asyncio.sleep(duration)
                self.current_id = target
                for voice, _ in prepared:
                    voice._emit("role_transition_completed", transition_id=transition_id,
                        elapsed_seconds=time.monotonic()-started)
            except BaseException:
                for voice in (self.voice,):
                    await self._bind_async(voice, source)
                raise
            finally:
                for voice in (self.voice,):
                    voice.avatar.renderer.close_role_transition()
                self.phase = "ready"
                self._transition_event = None
                self.notify()

    async def return_to_main(self, requester):
        if not self.enabled or self.current_id == self.main_id:
            return self.snapshot()
        owner = requester
        try:
            await self._switch(self.main_id, owner)
        except asyncio.CancelledError:
            raise
        except ProfileError:
            raise
        except Exception as exc:
            self.error = "目前無法返回主數位人，請稍後再試"
            self.notify()
            raise ProfileError(self.error, 503) from exc
        return self.snapshot()

    def visitor_reset(self, voice):
        self.confirmed.pop(voice.sessionid, None)
        self.cancel(voice.sessionid)
        voice.greeting_playback.returning = True
        self.phase = "resetting"
        self.notify()
        async def restart():
            try:
                await self.manager.restart_conversation(voice, self)
            except Exception:
                self.error = "新對話設定尚未就緒，請重新連線"
                self.phase = "ready" if len(self.roster) > 1 else "disabled"
                self.notify()
                logger.exception("Conversation settings could not be refreshed")
            finally:
                voice.greeting_playback.returning = False
                voice._refresh_gate()
        voice._role_reset_task = asyncio.create_task(restart())

    async def close(self):
        for sid in list(self.pending):
            self.cancel(sid)
        self.voice.avatar.renderer.close_role_transition()


def _release_gpu_memory() -> None:
    """Collect released engine objects and return their CUDA cache; a no-op without torch or CUDA."""
    settle_heap()
    try:
        import torch

        if torch.cuda.is_available():
            torch.cuda.empty_cache()
    except Exception:
        pass


def profiles_path(config_path) -> Path:
    """Where the role library lives: next to the configuration file."""
    return Path(config_path or "config/config.yaml").parent / "avatar_profiles.yaml"


def _adopt_main_voice(config, library) -> None:
    """The default voice is the main role's; it is never saved anywhere else."""
    main = next(p for p in library["profiles"] if p["id"] == main_profile_id(library))
    config.tts = TTSConfig(**deepcopy(main["tts"]))
    conv = getattr(config, "conversation", None)
    if conv is not None:
        if config.tts.type in tts_section.VOICE_CHOICE_ENGINES:
            for key, voice in tts_section.conversation_voices(config.tts).items():
                setattr(conv, key, voice)


def adopt_saved_main_voice(config, path) -> bool:
    """Speak with the saved main role's voice from startup on.

    Keeps the configured voice when no role library is saved yet (the first
    library is seeded from it) or the saved one cannot be read; roles start
    later and report that themselves.
    """
    path = Path(path)
    if not path.exists():
        return False
    try:
        store = ProfileStore(path)
        library = store.load_active() or store.load()
        _adopt_main_voice(config, library)
    except Exception as exc:
        logger.warning("無法讀取主數位人的聲音，暫用設定檔的 TTS：%s", exc)
        return False
    return True


class RoleCoordinator:
    """Publish defaults without mutating any connected conversation."""

    def __init__(self, state, store, library, *, loader=None, router=None, media=None):
        self.state, self.store = state, store
        self.library = deepcopy(library)
        self.loader = loader if loader is not None else self._load_assets
        self.router = router or self._route
        self.media = media or TransitionMedia()
        self.assets, self.sessions = {}, {}
        self.profiles_applied = False
        self.phase, self.error = "disabled", ""
        self._apply_waiting = False
        self._apply_finished = asyncio.Event()
        self._apply_finished.set()
        self._pending_library = None

    def _load_assets(self, config):
        return self.state.avatar_service.load_assets(config)

    def open_transition_clip(self, path, frames):
        """Start decoding a role-transition clip for a renderer (blocking)."""
        return self.state.avatar_service.open_transition_clip(path, frames)

    @property
    def llm(self):
        """The LLM layer's service the core started with."""
        return self.state.llm

    def _route(self, config, library, current_id, text, history, confirmed):
        return route_question(config, library, current_id, text, history, confirmed, llm=self.llm)

    def weather_configured(self) -> bool:
        return self.llm.weather_tool().configured

    async def query_weather(self, query):
        """CWA facts for a place the handoff decision accepted."""
        return (await self.llm.query_weather(query)).facts

    def select_llm_profile(self, sessionid, profile_id):
        """Point the conversation's memory at a role without erasing any role's history."""
        self.llm.select_profile(SessionProfile(session_id=sessionid, profile_id=profile_id))

    def llm_history(self, sessionid):
        """The current role's committed messages, as handoff routing reads them."""
        return [message.model_dump() for message in
                self.llm.session_history(SessionRef(session_id=sessionid)).messages]

    @property
    def enabled(self):
        return bool(live_members(self.library) and self.phase != "disabled")

    @property
    def profiles(self):
        return {p["id"]: p for p in self.library["profiles"]}

    @property
    def current_id(self):
        return main_profile_id(self.library)

    def snapshot(self):
        return dict(enabled=self.enabled, phase=self.phase,
                    active_profile_id=self.current_id, main_profile_id=self.current_id,
                    member_ids=[m["profile_id"] for m in live_members(self.library)],
                    active_revision=self.library["revision"], error=self.error,
                    weather_configured=self.weather_configured(),
                    profiles_applied=self.profiles_applied,
                    active_avatar_id=self.profiles[self.current_id]["avatar_id"]
                        if self.profiles_applied else "",
                    can_return=False, applying=self._apply_waiting,
                    pending=self._pending_library is not None,
                    pending_revision=(self._pending_library or {}).get("revision"))

    def notify(self, session=None):
        for roles in list(self.sessions.values()):
            if session is None or roles.voice is session:
                roles.notify()

    def input_allowed(self, voice):
        roles = self.sessions.get(voice.sessionid)
        return roles.input_allowed(voice) if roles else not self._apply_waiting

    @staticmethod
    def _shared_model_conflict(target, current):
        if target.llm.provider != "llamacpp" or current.llm.provider != "llamacpp":
            return False
        return local_server_identity(target.llm) != local_server_identity(current.llm)

    @staticmethod
    def _apply_error(profile, message, status=409, **extra):
        return ProfileError(f"「{profile['name']}」{message}", status,
                            profile_id=profile["id"], **extra)

    async def _validate_model_endpoints(self, candidates, *, startup):
        from nova_core.server.runtime_settings import fetch_ollama_models

        checked = set()
        ollama_catalogs = {}
        for profile, config in candidates:
            llm = config.llm
            if llm.endpoint in getattr(self.state, "removing_llm_keys", ()):
                raise self._apply_error(profile, "此端點的 API Key 正在移除，請稍後再試")
            if startup:
                continue
            if llm.provider == "ollama":
                if llm.endpoint not in ollama_catalogs:
                    ollama_catalogs[llm.endpoint] = await fetch_ollama_models(llm.base_url, api_key=llm.api_key)
                catalog = ollama_catalogs[llm.endpoint]
                if not catalog["reachable"]:
                    raise self._apply_error(profile, f"無法連線至 Ollama 端點「{llm.endpoint}」")
                names = {entry["name"] for entry in catalog["models"]}
                has_tag = ":" in llm.model.rsplit("/", 1)[-1]
                if llm.model not in names and (has_tag or f"{llm.model}:latest" not in names):
                    raise self._apply_error(profile, f"Ollama 端點未安裝回答模型「{llm.model}」")
                continue
            if not is_cloud(llm.provider):
                continue
            identity = (llm.endpoint, llm.model)
            if identity in checked:
                continue
            endpoint = resolve_endpoint(llm, llm.endpoint)
            key, _ = await asyncio.to_thread(endpoint.effective)
            if not key and llm.provider != "openai":
                raise self._apply_error(profile, "請先設定舞台回答模型的 API Key")
            try:
                await test_cloud_model(endpoint, llm.model, api_key=key)
            except CloudModelError as exc:
                raise self._apply_error(profile, f"無法使用回答模型 {llm.model}：{exc}") from exc
            checked.add(identity)

    async def _managed_role(self, candidates):
        managed = [(p, c) for p, c in candidates if c.llm.provider == "llamacpp"]
        if not managed:
            return None
        model_dir = managed[0][1].llm.llamacpp_dir
        catalog = await asyncio.to_thread(self.llm.list_local_models, LocalModelsQuery(models_dir=model_dir))
        names = {model.name for model in catalog.models}
        for profile, config in managed:
            model = config.llm.model
            if model not in names and model.removesuffix(".gguf") not in names:
                raise self._apply_error(profile, "請選擇本機模型目錄中的 GGUF 模型")
            if model not in names:
                config.llm.model = model.removesuffix(".gguf")
            if self._shared_model_conflict(config, managed[0][1]):
                raise self._apply_error(profile, f"本機模型需與「{managed[0][0]['name']}」使用同一受管 GGUF")
        return managed[0]

    def _resources_conflict(self, config, local, voice):
        if (config.model.type != voice.config.model.type
                or not hasattr(voice.avatar, "bind_profile") and config.model.avatar_id != voice.config.model.avatar_id):
            return True
        if local is None:
            return False
        if self._shared_model_conflict(local[1], voice.config):
            return True
        # A session may be speaking through the cloud today and hand off to
        # its snapshotted GGUF before it ends.
        roles = voice.role_coordinator
        if roles is not None:
            for profile in enabled_profiles(roles.library):
                role_config = profile_config(roles.base_config, profile)
                voice.apply_console_answer_model(role_config)
                if self._shared_model_conflict(local[1], role_config):
                    return True
        return False

    def current_managed_model(self):
        base = self.state.config
        if self.profiles_applied:
            for profile in enabled_profiles(self.library):
                config = profile_config(base, profile)
                if config.llm.provider == "llamacpp":
                    return local_server_settings(config.llm)
        return local_server_settings(base.llm) if base.llm.provider == "llamacpp" else None

    def _publish_candidate(self, target, local, previous, *, startup):
        settings = local_server_settings(local[1].llm) if local is not None else None
        try:
            if settings is not None:
                try:
                    self.llm.start_local_server(settings)
                except ServiceError as exc:
                    raise self._apply_error(local[0], f"無法載入本機回答模型：{exc}", 503) from exc
            if not startup:
                self.store.publish(target)
        except Exception:
            if settings is not None and settings != previous:
                try:
                    if previous is None:
                        self.llm.stop_local_server()
                    else:
                        self.llm.start_local_server(previous)
                except ServiceError:
                    logger.exception("Could not restore the previous role composition's local model")
            raise

    @property
    def pending_library(self):
        return self._pending_library

    @contextmanager
    def _applying_settings(self):
        if self._apply_waiting or getattr(self.state, "switching", False) or getattr(self.state, "settings_applying", False):
            raise ProfileError("設定正在套用，請稍候", 409, reason="settings_busy")
        self._apply_waiting = True
        self._apply_finished.clear()
        try:
            yield
        finally:
            self._apply_waiting = False
            self._apply_finished.set()

    async def apply(self, library=None, *, startup=False):
        with self._applying_settings():
            try:
                return await self._apply(library, startup=startup)
            finally:
                # Also after a refusal: it may have loaded a voice nobody ends up using.
                await asyncio.to_thread(self._keep_voice_engines)

    def _keep_voice_engines(self):
        if (runtime := getattr(self.state, "tts_runtime", None)) is not None:
            runtime.keep_engines({profile["tts"]["type"] for profile in enabled_profiles(self.library)})

    async def _retained_edge_voices(self, target, *, startup):
        if startup:
            previous = target
        elif self.profiles_applied:
            previous = self.library
        else:
            try:
                previous = await asyncio.to_thread(self.store.load_active)
            except (ProfileError, UnicodeError):
                # A corrupted prior version must not prevent repairing role settings.
                return {}
        if previous is None:
            return {}
        return {p["id"]: p["tts"] for p in enabled_profiles(previous) if p["tts"]["type"] == "edgetts"}

    async def _apply(self, library, *, startup):
        from nova_core.server.runtime_settings import SettingsError, validate_role_tts_settings

        target = deepcopy(library if library is not None else await asyncio.to_thread(self.store.load))
        selected = enabled_profiles(target)
        main, *members = selected
        if self.state.config.stage.idle_greeting_enabled:
            try:
                validate_content(main.get("greeting"), required=True)
            except ValueError as exc:
                raise self._apply_error(main, str(exc)) from exc
        for member in members:
            reasons = incompatibility(main, member)
            if reasons:
                raise self._apply_error(member, reasons[0])

        candidates = [(profile, profile_config(self.state.config, profile)) for profile in selected]
        config = candidates[0][1]
        local = await self._managed_role(candidates)
        await self._validate_model_endpoints(candidates, startup=startup)
        retained = await self._retained_edge_voices(target, startup=startup)
        for profile, role_config in candidates:
            try:
                await asyncio.to_thread(
                    validate_role_tts_settings, role_config, profile["tts"], retained_edge=retained.get(profile["id"]))
            except SettingsError as exc:
                raise self._apply_error(profile, exc.message, exc.status, **exc.extra) from exc
            if profile["tts"]["type"] == "magpietts" and not startup:
                # Load it before publishing: a role that cannot speak must not go into service.
                try:
                    await asyncio.to_thread(self.state.tts.prepare_voice,
                                            VoicePreparation(voice=tts_section.voice(role_config.tts)))
                except TtsError as exc:
                    raise self._apply_error(profile, exc.message, exc.status) from exc

        # Keep the saved library pending when publishing would replace a
        # resource still needed by a connected conversation.
        if any(v is None for v in self.state.avatar_streams.values()) or self.state.avatar_streams and any(
                self._resources_conflict(config, local, v) for v in self.state.voice_sessions.values()):
            self._pending_library = target
            return dict(self.snapshot(), applying=False)

        avatars = self.state.avatar_service
        cache = {}
        prepared_model = None
        for profile, role_config in candidates:
            aid = profile["avatar_id"]
            check = await asyncio.to_thread(avatars.bootable, profile["engine"], aid)
            if not check.bootable:
                raise self._apply_error(profile, check.reason)
            if members and not await asyncio.to_thread(avatars.uses_green_screen, aid):
                raise self._apply_error(profile, "人物層轉場需要綠幕素材")
            if aid in cache:
                continue
            try:
                # No model yet (its startup avatar was deleted, or loading failed): load it here,
                # or every connection is refused while the composition reports success.
                if profile is main and (config.model.type != self.state.config.model.type
                                        or getattr(self.state, "model", None) is None):
                    prepared_model, cache[aid] = await asyncio.to_thread(avatars.prepare_model, config)
                elif aid in self.assets:
                    cache[aid] = self.assets[aid]
                elif aid == self.state.config.model.avatar_id and self.state.avatar is not None:
                    cache[aid] = self.state.avatar
                else:
                    cache[aid] = await asyncio.to_thread(self.loader, role_config)
            except (ServiceError, OSError, RuntimeError) as exc:
                raise self._apply_error(profile, "無法載入人物素材", 503) from exc
        for asset_id in referenced_media(target):
            await asyncio.to_thread(self.media.get, asset_id)

        # The transaction may outlive the HTTP request; settle it before
        # unlocking, so a published file and its live snapshot advance together.
        previous = self.current_managed_model() if local is not None else None
        try:
            cancelled = await settle_thread_mutation(
                self._publish_candidate, target, local, previous, startup=startup)
        except BaseException:
            # The old engine stays in service; drop the one prepared for the switch.
            if prepared_model is not None:
                cache.clear()
                del prepared_model
                await asyncio.to_thread(_release_gpu_memory)
            raise
        if prepared_model is not None:
            old_model, old_avatar = getattr(self.state, "model", None), self.state.avatar
            self.state.model, self.state.avatar = prepared_model, cache[main["avatar_id"]]
            self.state.config.model = config.model
            self.state.model_ready = self.state.avatar is not None
        else:
            old_model = old_avatar = None
            # Otherwise the replaced default still counts as in use and cannot be deleted.
            self.state.config.model.avatar_id = main["avatar_id"]
            self.state.avatar = cache[main["avatar_id"]]
        self.assets, self.library = cache, target
        _adopt_main_voice(self.state.config, target)
        if not startup:
            tts_section.clear_removed_engine_notice()
        self.profiles_applied = True
        self.phase = "ready" if members else "disabled"
        self.error = ""
        self._pending_library = None
        if prepared_model is not None:
            # Drop every reference to the old engine before returning its memory.
            del old_model, old_avatar, prepared_model
            await asyncio.to_thread(_release_gpu_memory)
        await prepare_own_sites(self.state.llm, [candidate for _, candidate in candidates])
        if cancelled is not None:
            raise cancelled
        return dict(self.snapshot(), applying=False)

    async def apply_greeting(self, profile_id, *, expected_revision):
        with self._applying_settings():
            await self._apply_greeting(profile_id, expected_revision=expected_revision)
        return self.snapshot()

    async def _apply_greeting(self, profile_id, *, expected_revision):
        if profile_id != self.current_id:
            raise ProfileError("主數位人已變更，請在招呼頁重新載入設定", 409)
        saved = await asyncio.to_thread(self.store.load)
        if type(expected_revision) is not int or expected_revision != saved["revision"]:
            raise ProfileError("設定已更新，請重新載入招呼設定", 409)
        profile = next((p for p in saved["profiles"] if p["id"] == profile_id), None)
        if profile is None:
            raise ProfileError("找不到主數位人設定，請重新載入", 409)
        try:
            greeting = validate_content(profile.get("greeting"), required=self.state.config.stage.idle_greeting_enabled)
        except ValueError as exc:
            raise ProfileError(str(exc)) from exc
        updated = deepcopy(self.library)
        next(p for p in updated["profiles"] if p["id"] == profile_id)["greeting"] = deepcopy(greeting)
        active_values, saved_values = deepcopy(updated), deepcopy(saved)
        active_values.pop("revision", None)
        saved_values.pop("revision", None)
        if active_values == saved_values:
            updated["revision"] = saved["revision"]
        cancelled = await settle_thread_mutation(self.store.publish, updated) if self.profiles_applied else None
        self.library = updated
        if cancelled is not None:
            raise cancelled

    def config_for_session(self):
        config = (profile_config(self.state.config, self.profiles[self.current_id])
                  if self.profiles_applied or self.enabled else deepcopy(self.state.config))
        config.conversation_snapshot = True
        config.role_library_snapshot = deepcopy(self.library)
        return config

    def data_for_session(self):
        return self.assets[self.profiles[self.current_id]["avatar_id"]] if self.profiles_applied or self.enabled else self.state.avatar

    def register(self, voice):
        roles = ConversationRoles(self, voice)
        self.sessions[voice.sessionid] = roles
        voice._role_coordinator = roles
        if self.enabled:
            voice.avatar.renderer.reset_role_presentation(True)
        if self.profiles_applied or self.enabled:
            self.select_llm_profile(voice.sessionid, roles.current_id)
        roles.notify()

    def unregister(self, sessionid):
        roles = self.sessions.pop(sessionid, None)
        if roles:
            roles.cancel(sessionid)

    async def apply_pending(self):
        await self._apply_finished.wait()
        if not self.state.avatar_streams and self._pending_library is not None:
            try:
                await self.apply(self._pending_library)
            except ProfileError as exc:
                if exc.extra.get("reason") == "settings_busy":
                    return
                self.error = str(exc)
                self._pending_library = None
                logger.warning("Deferred role settings could not be applied: %s", exc)
            except Exception:
                self.error = "角色組合無法套用，請檢查引擎與模型後重試"
                self._pending_library = None
                logger.exception("Deferred role settings could not be applied")

    async def restart_conversation(self, voice, previous):
        # Called only by automatic full reset, never by display clearing,
        # manual history clearing or a role handoff.
        if previous.enabled and previous.current_id != previous.main_id:
            await previous._switch(previous.main_id, voice)
        config = self.config_for_session()
        if hasattr(voice.avatar, "bind_profile") and (self.profiles_applied or self.enabled):
            await _bind_avatar(voice.avatar, config, self.data_for_session())
        else:
            voice.avatar.config = config
        if voice._closed or self.sessions.get(voice.sessionid) is not previous:
            return
        await previous.close()
        self.llm.remove_session(SessionRef(session_id=voice.sessionid))
        voice.config = voice.avatar.config
        roles = ConversationRoles(self, voice)
        voice._turn_context = None
        voice.bind_conversation()
        if getattr(voice.avatar, "tts", None) is not None:
            voice.avatar.tts.set_voice(tts_section.voice(voice.config.tts))
        voice.avatar.renderer.reset_role_presentation(roles.enabled)
        self.sessions[voice.sessionid] = roles
        voice._role_coordinator = roles
        self.select_llm_profile(voice.sessionid, roles.current_id)
        if voice._media_player is not None:
            voice._media_player.discard_stale_media()
        roles.notify()

    async def return_to_main(self, requester):
        roles = self.sessions.get(requester.sessionid)
        if roles is None:
            raise ProfileError("對話已結束，請重新連線", 404)
        return await roles.return_to_main(requester)

    async def close(self):
        for roles in list(self.sessions.values()):
            await roles.close()
        self.sessions.clear()


async def initialize_roles(state):
    if state.config is None:
        return None
    store = ProfileStore(profiles_path(state.config_path))
    draft = await asyncio.to_thread(store.initialize, state.config)
    coordinator = RoleCoordinator(state, store, draft)
    state.roles = coordinator
    try:
        library = await asyncio.to_thread(store.load_active)
        if library is None:
            library = draft
            # Establish the upgrade baseline before loading hardware. A failed
            # startup must not let a later draft become the live settings.
            await asyncio.to_thread(store.publish, library)
        coordinator.library = deepcopy(library)
        # Even if applying the roles fails below, sessions speak with this voice.
        _adopt_main_voice(state.config, library)
        await coordinator.apply(library, startup=True)
    except Exception:
        logger.exception("數位人設定檔載入失敗，保持原數位人服務")
        coordinator.phase = "disabled"
        coordinator.error = "數位人設定檔尚未就緒，請檢查設定並重新套用"
    return coordinator
