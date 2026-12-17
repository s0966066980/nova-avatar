# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Role library and directed transitions; credentials never enter these payloads."""
import asyncio
from functools import wraps
from pathlib import Path
import tempfile

from aiohttp import web
from nova_core.profiles.composition import compatibility_report, enabled_profiles, profile_ids, referenced_media
from nova_core.profiles.media import MAX_BYTES
from nova_core.profiles.routing import candidates, route_question
from nova_core.profiles.store import ProfileError, validate_profile, profile_config
from nova_core.greetings.content import prepare_greeting, GreetingError
from nova_core.server.state import state
from nova_llm.config_section import configured_endpoints


def endpoint(handler):
    @wraps(handler)
    async def wrapped(request):
        try:
            roles = getattr(state, "roles", None)
            if roles is None:
                raise ProfileError("角色設定服務尚未初始化", 503)
            return await handler(request, roles)
        except ProfileError as exc:
            return web.json_response({"code": -1, "msg": str(exc), **exc.extra}, status=exc.status)
        except (ValueError, TypeError, KeyError):
            return web.json_response({"code": -1, "msg": "角色設定格式不正確"}, status=400)
    return wrapped


def _cloud_roles(config, saved):
    endpoints = configured_endpoints(config.llm)
    return [{"name": profile["name"], "endpoint": endpoint.name}
            for profile in enabled_profiles(saved)
            if (endpoint := endpoints.get(profile["llm"]["endpoint"])) is not None and endpoint.cloud]


@endpoint
async def library(request, roles):
    saved, media = await asyncio.gather(
        asyncio.to_thread(roles.store.load), asyncio.to_thread(roles.media.list))
    return web.json_response({"code": 0, "library": saved, "compatibility": compatibility_report(saved),
                              "runtime": roles.snapshot(), "media": media,
                              "cloud_roles": _cloud_roles(state.config, saved),
                              "greeting_profile": roles.profiles[roles.current_id]})


def _saved(library, roles, **extra):
    # Compatibility follows the saved main avatar and profiles, so every save returns it.
    return web.json_response({"code": 0, "library": library, "compatibility": compatibility_report(library),
                              "runtime": roles.snapshot(), **extra})


@endpoint
async def save(request, roles):
    body = await request.json()
    profiles = body["profiles"]
    # Applied profiles must remain addressable until another composition is applied.
    if roles.enabled:
        ids = {p["id"] for p in profiles}
        if not profile_ids(roles.library, enabled_only=True) <= ids:
            raise ProfileError("請先套用其他角色組合，再刪除使用中的設定檔", 409)
    saved = await asyncio.to_thread(roles.store.save_profiles, profiles,
                                    expected_revision=body.get("expected_profiles_revision"))
    return _saved(saved, roles)


@endpoint
async def save_composition(request, roles):
    body = await request.json()
    saved, disabled = await asyncio.to_thread(
        roles.store.update_composition, expected_revision=body.get("expected_revision"),
        main=body.get("main"), enabled=body.get("enabled"), confirm_disable=body.get("confirm_disable", False))
    return _saved(saved, roles, disabled_members=disabled)


@endpoint
async def save_main(request, roles):
    body = await request.json()
    saved = await asyncio.to_thread(roles.store.save_main, body["main"],
                                    expected_revision=body.get("expected_revision"))
    return _saved(saved, roles)


@endpoint
async def add_member(request, roles):
    body = await request.json()
    saved = await asyncio.to_thread(roles.store.add_member, body["member"],
                                    expected_revision=body.get("expected_revision"))
    return _saved(saved, roles)


@endpoint
async def save_member(request, roles):
    body = await request.json()
    saved = await asyncio.to_thread(
        roles.store.save_member, request.match_info["profile_id"], body["member"],
        expected_revision=body.get("expected_revision"),
        expected_composition_revision=body.get("expected_composition_revision"))
    return _saved(saved, roles)


@endpoint
async def remove_member(request, roles):
    body = await request.json()
    saved = await asyncio.to_thread(roles.store.remove_member, request.match_info["profile_id"],
                                    expected_revision=body.get("expected_revision"))
    return _saved(saved, roles)


@endpoint
async def save_transitions(request, roles):
    body = await request.json()
    saved = await asyncio.to_thread(roles.store.save_transitions, body["transitions"],
                                    expected_revision=body.get("expected_revision"))
    return _saved(saved, roles)


def _dry_run(roles, current_id, text):
    """Route one test question with the saved composition; nothing is spoken or remembered."""
    library = roles.store.load()
    ids = candidates(library)
    if len(ids) < 2:
        raise ProfileError("請先開啟角色交接，並至少啟用一位相容的專門數位人", 409)
    if current_id not in ids:
        raise ProfileError("目前角色必須是主數位人或生效中的專門數位人", 400)
    profiles = {p["id"]: p for p in library["profiles"]}
    config = profile_config(state.config, profiles[current_id])
    try:
        # No history or confirmed place: a dry run starts a fresh conversation.
        route = route_question(config, library, current_id, text, [], {},
                               llm=state.llm, explain=True)
    except ProfileError:
        raise
    except Exception as exc:
        raise ProfileError("回答模型服務暫時無法使用，請確認模型已載入後再試", 503) from exc
    target = route["target"]
    return dict(revision=library["revision"], current_profile_id=current_id, target=target,
                target_name=profiles[target]["name"] if target else "",
                handoff=bool(target and target != current_id),
                clarification=route["clarification"], reason=route.get("reason", ""),
                decided_by=route["decided_by"],
                weather={key: route[key] for key in ("county", "town", "kind", "start_date", "end_date")})


@endpoint
async def dry_run(request, roles):
    body = await request.json()
    text = body.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 500:
        raise ProfileError("請輸入 500 字以內的測試問題")
    current_id = body.get("current_profile_id")
    if not isinstance(current_id, str):
        raise ProfileError("請選擇目前角色")
    result = await asyncio.to_thread(_dry_run, roles, current_id, text.strip())
    return web.json_response({"code": 0, **result})


@endpoint
async def apply(request, roles):
    body = await request.json() if request.can_read_body else {}
    if not isinstance(body, dict):
        raise ProfileError("角色設定格式不正確")
    target = await asyncio.to_thread(roles.store.load)
    expected = body.get("expected_revision")
    if expected is not None and (type(expected) is not int or expected != target["revision"]):
        raise ProfileError("角色組合已變更，請重新確認後再套用", 409)
    cloud_roles = _cloud_roles(state.config, target)
    if cloud_roles and (expected is None or body.get("confirm_cloud") is not True):
        raise ProfileError("請確認此版本的角色將資料傳送至雲端回答模型端點", 409,
                           cloud_roles=cloud_roles)
    return web.json_response({"code": 0, "runtime": await roles.apply(target)})


async def _requester(request):
    body = await request.json()
    voice = state.voice_sessions.get(int(body.get("sessionid", 0)))
    if voice is None:
        raise ProfileError("請指定已連線的對話", 404)
    return voice


@endpoint
async def return_main(request, roles):
    voice = await _requester(request)
    return web.json_response({"code": 0, "runtime": await roles.return_to_main(voice)})


@endpoint
async def stop(request, roles):
    voice = await _requester(request)
    await voice.interrupt()
    return web.json_response({"code": 0, "runtime": voice._role_coordinator.snapshot()})


@endpoint
async def upload(request, roles):
    reader = await request.multipart()
    part = await reader.next()
    if part is None or not part.filename:
        raise ProfileError("請選擇轉場影片")
    filename = part.filename
    with tempfile.TemporaryDirectory(prefix="nova-transition-") as directory:
        path = Path(directory) / "upload"
        total = 0
        with path.open("wb") as handle:
            while chunk := await part.read_chunk(64 * 1024):
                total += len(chunk)
                if total > MAX_BYTES:
                    raise ProfileError("影片不可超過 100 MiB", 413)
                handle.write(chunk)
        importing = asyncio.create_task(asyncio.to_thread(roles.media.import_file, path, filename))
        try:
            info = await asyncio.shield(importing)
        except asyncio.CancelledError:
            # Keep the source alive until the worker finishes, then remove the
            # newly created, unpublished asset owned by this cancelled upload.
            try:
                orphan = await importing
                roles.media.delete(orphan["id"], referenced=set())
            except ProfileError:
                pass
            raise
    return web.json_response({"code": 0, "asset": info, "media": roles.media.list()})


@endpoint
async def preview(request, roles):
    _, path = roles.media.get(request.match_info["asset_id"])
    return web.FileResponse(path, headers={"Content-Type": "video/mp4"})


@endpoint
async def delete_media(request, roles):
    referenced = {asset for lib in (roles.store.load(), roles.library, *(r.library for r in roles.sessions.values()))
                  for asset in referenced_media(lib)}
    roles.media.delete(request.match_info["asset_id"], referenced=referenced)
    return web.json_response({"code": 0, "media": roles.media.list()})


@endpoint
async def apply_greeting(request, roles):
    body = await request.json()
    runtime = await roles.apply_greeting(body["profile_id"], expected_revision=body["expected_revision"])
    return web.json_response({"code": 0, "runtime": runtime})


@endpoint
async def greeting_preview(request, roles):
    body = await request.json()
    try:
        config = profile_config(state.config, validate_profile(body["profile"]))
        result = await prepare_greeting(config, llm=state.llm)
    except GreetingError as exc:
        raise ProfileError(str(exc)) from exc
    return web.json_response({"code": 0, **result})


@endpoint
async def greeting_try(request, roles):
    body = await request.json()
    voice = state.voice_sessions.get(int(body.get("sessionid", 0)))
    if voice is None or voice._presenter != "console" or not voice.event_sink_ready:
        raise ProfileError("請先在控制台建立播放連線", 409)
    config = profile_config(state.config, validate_profile(body["profile"]))
    if config.tts.type != voice.config.tts.type:
        raise ProfileError("請先載入草稿使用的語音引擎，再執行試播", 409)
    if not voice._is_conversation_idle() or voice.greeting_playback.trial_preparation is not None:
        raise ProfileError("請等待目前對話或試播結束", 409)
    # Keep this request cancellable and recheck ownership after AI preparation.
    generation = voice._generation
    preparing = asyncio.create_task(prepare_greeting(config, llm=state.llm, previous=voice.greetings.previous))
    voice.greeting_playback.trial_preparation = preparing
    try:
        result = await preparing
        still_owned = voice.greeting_playback.trial_preparation is preparing
    except asyncio.CancelledError as exc:
        raise ProfileError("試播已取消，請重新預覽或試播", 409) from exc
    except GreetingError as exc:
        raise ProfileError(str(exc)) from exc
    finally:
        if voice.greeting_playback.trial_preparation is preparing:
            voice.greeting_playback.trial_preparation = None
    if not still_owned or voice._closed or voice._generation != generation or not voice._is_conversation_idle():
        raise ProfileError("試播準備期間連線或對話狀態已改變，請再試一次", 409)
    try:
        turn_id = voice.start_greeting(result["text"], playback_config=config)
    except GreetingError as exc:
        raise ProfileError(str(exc)) from exc
    return web.json_response({"code": 0, **result, "turn_id": turn_id}, status=202)


def register_profile_routes(app):
    app.router.add_post("/api/profiles/greeting/apply", apply_greeting)
    app.router.add_post("/api/profiles/greeting/preview", greeting_preview)
    app.router.add_post("/api/profiles/greeting/try", greeting_try)
    app.router.add_get("/api/profiles", library)
    app.router.add_put("/api/profiles", save)
    app.router.add_put("/api/profiles/composition", save_composition)
    app.router.add_put("/api/profiles/composition/main", save_main)
    app.router.add_post("/api/profiles/composition/members", add_member)
    app.router.add_put("/api/profiles/composition/members/{profile_id}", save_member)
    app.router.add_delete("/api/profiles/composition/members/{profile_id}", remove_member)
    app.router.add_put("/api/profiles/composition/transitions", save_transitions)
    app.router.add_post("/api/profiles/composition/dry-run", dry_run)
    app.router.add_post("/api/profiles/apply", apply)
    app.router.add_post("/api/profiles/return", return_main)
    app.router.add_post("/api/profiles/stop", stop)
    app.router.add_post("/api/profiles/media", upload)
    app.router.add_get("/api/profiles/media/{asset_id}", preview)
    app.router.add_delete("/api/profiles/media/{asset_id}", delete_media)
