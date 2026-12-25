# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Administrator endpoints for offline character production."""

from __future__ import annotations

import asyncio
import copy
import json
import re
import shutil
import subprocess
import tempfile
from contextlib import asynccontextmanager, contextmanager
from nova_contracts.llm import LocalModelsQuery
from nova_llm import config_section as llm_config
from nova_llm.adapter import training_server_is_external
from nova_contracts.common import ServiceError
from pathlib import Path

from aiohttp import web
from pydantic import ValidationError

from nova_core.profiles.coordinator import _release_gpu_memory
from nova_core.server.deferred_settings import apply_pending
from nova_core.server.import_jobs import (
    MAX_IMPORT_VIDEO_BYTES,
    check_face_detector,
    import_in_progress,
)
from nova_core.server.runtime_settings.shared import SettingsError
from nova_core.server.state import state
from nova_core.server.training_queue import TrainingOptions, TrainingQueue
from nova_core.utils.files import move_to_trash
from nova_core.utils.logging import logger
from nova_core.utils.paths import get_data_dir, get_models_dir
from nova_render import adapter

QUEUE = web.AppKey("training", TrainingQueue)
MEDIA = re.compile(
    r"(?:script\.txt|audio\.wav|(?:idle|train|feather|preview-\d+)\.mp4)"
)


def gpu_status():
    try:
        fields = "utilization.gpu,memory.used,memory.total,temperature.gpu"
        line = subprocess.check_output(
            [
                "nvidia-smi",
                "--id=0",
                "--query-gpu=" + fields,
                "--format=csv,noheader,nounits",
            ],
            timeout=3,
            text=True,
        )
        return dict(
            zip(
                ("usage", "used", "total", "temperature"),
                map(int, line.strip().split(",")),
            )
        )
    except (ValueError, OSError, subprocess.SubprocessError):
        return {}


def disk_usage(folder):
    return sum(
        p.stat().st_size
        for p in folder.rglob("*")
        if not p.is_symlink() and p.is_file()
    )


def run_stage(stage, folder, options, progress, control):
    try:
        return execute(stage, folder, options, progress, control)
    finally:
        progress(bytes=disk_usage(folder))


def selected_model(config, options):
    llm = config.llm
    name = options.get("endpoint_id") or llm_config.active_endpoint_name(llm)
    endpoint = llm_config.apply_endpoint(llm, name)
    if endpoint.cloud and not endpoint.effective()[0]:
        raise ValueError("請先設定所選雲端回答模型的憑證。")
    if endpoint.provider != "llamacpp":
        return None
    requested = (options.get("model_id") or llm.model).removesuffix(".gguf")
    catalog = state.llm.list_local_models(
        LocalModelsQuery(models_dir=llm.llamacpp_dir or "")
    )
    if not any(item.name.removesuffix(".gguf") == requested for item in catalog.models):
        raise ValueError("請選擇已安裝的本機 GGUF 模型。")
    return llm_config.local_server_settings(llm, model=requested)


@contextmanager
def training_model(config, options):
    selected = selected_model(config, options)
    if not selected or training_server_is_external(selected):
        yield
        return
    previous = None
    if state.roles:
        previous = state.roles.current_managed_model()
    elif state.config.llm.provider == "llamacpp":
        previous = llm_config.local_server_settings(state.config.llm)
    try:
        state.llm.start_local_server(selected)
        yield
    finally:
        if previous is None:
            state.llm.stop_local_server()
        elif previous != selected:
            state.llm.start_local_server(previous)


def execute(stage, folder, options, progress, control):
    from nova_core.training_audio import generate_script, prepare_audio

    config = copy.deepcopy(state.config)
    if stage == "source":
        avatar_id = options["avatar_id"]
        if not state.avatar_service.avatar_exists(avatar_id):
            state.avatar_service.build_avatar(
                "musetalk",
                next(folder.glob("source.*")),
                avatar_id,
                green_screen=options["green_screen"],
                face_detector=options.get("face_detector", "s3fd"),
                quality=state.avatar_service.quality_from_model(config.model),
            )
    elif stage in ("script", "audio"):
        if options.get("script") or options.get("tts") == "upload":
            prepare_audio(config, folder, options, control)
        else:
            with training_model(config, options):
                if stage == "script":
                    generate_script(config, folder, options, control)
                else:
                    prepare_audio(config, folder, options, control)
    else:
        return adapter.run_training_stage(
            config, stage, folder, options, progress, control
        )


def preflight(options, new_source=False):
    import importlib.util

    avatars = state.avatar_service.list_characters()
    if not new_source and not any(
        a["id"] == options.avatar_id and a["type"] == "musetalk" for a in avatars
    ):
        raise ValueError("請先匯入 MuseTalk 人物素材。")
    try:
        check_face_detector(options.face_detector)
    except SettingsError as exc:
        raise ValueError(exc.message) from exc
    if (
        not importlib.util.find_spec("feathertalk")
        or not (get_models_dir() / "feathertalk/feather_hubert.pth").is_file()
    ):
        raise ValueError("請安裝 FeatherTalk 並備妥 feather_hubert.pth。")
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise ValueError("請安裝 FFmpeg 及 ffprobe。")
    import torch

    if not torch.cuda.is_available():
        raise ValueError("無法存取 CUDA，請檢查 GPU 驅動及 PyTorch。")
    adapter.check_training_tools()
    free, _ = torch.cuda.mem_get_info()
    if free < 128 * 1024**2 and not state.model_ready and not state.training:
        raise ValueError("GPU 無可用顯存，請釋放資源後重試。")
    if not new_source:
        check = state.avatar_service.bootable("musetalk", options.avatar_id)
        if not check.bootable:
            raise ValueError(check.reason)
    if not options.script and options.tts != "upload":
        selected_model(copy.deepcopy(state.config), options.model_dump())
    if options.tts != "upload":
        from nova_core.training_audio import check_voice

        check_voice(options.model_dump())
    estimate = (1024 + options.seconds * 8) * 1024**2
    if shutil.disk_usage(get_data_dir()).free < estimate:
        raise ValueError(f"磁碟空間不足，預估需要 {estimate // 1024**2} MiB。")


def can_start(job):
    if (
        state.switching
        or state.settings_applying
        or import_in_progress()
        or state.config is None
    ):
        return False
    if len(state.voice_sessions) != len(state.avatar_streams):
        return False
    return job["options"]["immediate"] or all(
        voice.can_enter_maintenance() for voice in state.voice_sessions.values()
    )


async def maintain(queue):
    while not queue.stop:
        job = queue.next_job()
        if not job or not can_start(job):
            try:
                await asyncio.wait_for(queue.wakeup.wait(), timeout=1)
            except asyncio.TimeoutError:
                pass
            queue.wakeup.clear()
            continue
        state.switching = state.training = True
        released = False
        try:
            await asyncio.gather(*(pc.close() for pc in list(state.pcs)))
            for _ in range(100):
                if not state.avatar_streams:
                    break
                await asyncio.sleep(0.1)
            if state.avatar_streams:
                continue
            released = state.model_ready
            state.model_ready = False
            state.model = state.avatar = None
            await asyncio.to_thread(_release_gpu_memory)
            while await queue.step():
                await asyncio.to_thread(_release_gpu_memory)
        except Exception:
            logger.exception("Training scheduler failed")
            await asyncio.sleep(1)
        finally:
            try:
                if released and not queue.stop:
                    for attempt in range(3):
                        try:
                            state.model, state.avatar = await asyncio.to_thread(
                                state.avatar_service.prepare_model, state.config
                            )
                            state.model_ready = True
                            queue.restore_error = ""
                            break
                        except Exception:
                            if attempt == 2:
                                raise
                            await asyncio.sleep(1)
            except Exception:
                queue.restore_error = "舞台模型恢復失敗，請至數位人管理重新套用。"
                logger.exception("Could not restore the stage renderer")
            finally:
                state.switching = state.training = False
        if not queue.stop:
            # Settings saved for "after everyone disconnects" could not apply while
            # training held the renderer. Both calls record their own failures.
            await apply_pending()
            if state.roles is not None:
                await state.roles.apply_pending()


async def lifecycle(app):
    queue = app[QUEUE]
    await queue.load()
    worker = asyncio.create_task(maintain(queue))
    yield
    queue.stop = True
    queue.wakeup.set()
    await worker


async def status(request):
    queue = request.app[QUEUE]
    jobs = copy.deepcopy(list(queue.jobs.values()))

    def snapshot():
        for job in jobs:
            folder = queue.root / job["id"]
            job["files"] = sorted(
                p.name
                for p in folder.iterdir()
                if MEDIA.fullmatch(p.name) and p.is_file()
            )
        return dict(
            jobs=jobs,
            restore_error=queue.restore_error,
            avatars=state.avatar_service.list_characters(),
            gpu=gpu_status(),
            free=shutil.disk_usage(get_data_dir()).free,
        )

    return web.json_response(
        dict(await asyncio.to_thread(snapshot), maintenance=state.training)
    )


@asynccontextmanager
async def temporary_directory(root=None):
    tmp = await asyncio.to_thread(tempfile.TemporaryDirectory, dir=root)
    try:
        yield tmp.name
    finally:
        await asyncio.to_thread(tmp.cleanup)


async def upload(request, path, limit, *, allow_video=False):
    reader = await request.multipart()
    options = {}
    video = None
    while part := await reader.next():
        if part.name == "options":
            text = bytearray()
            while chunk := await part.read_chunk(65536):
                text.extend(chunk)
                if len(text) > 512 * 1024:
                    raise ValueError("設定內容過長。")
            options = await asyncio.to_thread(json.loads, text)
            continue
        if part.name == "source" and allow_video and video is None:
            suffix = Path(part.filename or "").suffix.lower()
            if suffix not in (".mp4", ".mov", ".webm"):
                raise ValueError("請上傳 MP4、MOV 或 WebM 影片。")
            video = path.with_name("source" + suffix)
            target, maximum = video, MAX_IMPORT_VIDEO_BYTES
        elif part.name == "file" and not path.exists():
            target, maximum = path, limit
        else:
            raise ValueError("無效或重複的檔案。")
        with target.open("xb") as stream:
            size = 0
            while chunk := await part.read_chunk(256 * 1024):
                size += len(chunk)
                if size > maximum:
                    raise ValueError("檔案超過大小限制。")
                await asyncio.to_thread(stream.write, chunk)
        if not size:
            raise ValueError("請選擇有效檔案。")
    if not isinstance(options, dict) or not (path.is_file() or video):
        raise ValueError("請選擇檔案。")
    return options, video


async def submit(request):
    queue = request.app[QUEUE]
    try:
        await asyncio.to_thread(queue.root.mkdir, parents=True, exist_ok=True)
        async with temporary_directory(queue.root) as tmp:
            path = video = None
            if request.content_type == "multipart/form-data":
                path = Path(tmp) / "upload"
                data, video = await upload(
                    request, path, 100 * 1024**2, allow_video=True
                )
                if video:
                    data["avatar_id"] = "pending"
                if path.is_file():
                    data["tts"] = "upload"
                else:
                    path = None
            else:
                data = await request.json()
            options = TrainingOptions.model_validate(data)
            if options.tts == "upload" and not path:
                raise ValueError("請選擇 WAV 或 MP3。")
            await asyncio.to_thread(preflight, options, bool(video))
            if not video:
                options.green_screen = state.avatar_service.uses_green_screen(options.avatar_id)
            return web.json_response(
                await queue.submit(options.model_dump(), path, video), status=201
            )
    except (ValidationError, TypeError, json.JSONDecodeError):
        return web.json_response(
            {"msg": "請檢查角色名稱、秒數、訓練及語音參數。"}, status=400
        )
    except (ValueError, ServiceError) as exc:
        return web.json_response({"msg": str(exc)}, status=400)


async def action(request):
    queue = request.app[QUEUE]
    key = request.match_info["job_id"]
    try:
        data = await request.json()
        cmd = data["action"]
        job = queue.jobs[key]
        folder = queue.root / key
        if cmd == "cleanup":
            async with queue.lock:
                if job["status"] in ("running", "queued"):
                    raise ValueError("工作執行期間無法清理。")
                if (folder / "dataset").is_dir():
                    await asyncio.to_thread(
                        move_to_trash, folder / "dataset", queue.root / ".deleted"
                    )
                job["bytes"] = await asyncio.to_thread(disk_usage, folder)
                await queue.persist(job)
        elif cmd == "revise":
            options = TrainingOptions.model_validate(data["options"])
            await asyncio.to_thread(preflight, options)
            options.green_screen = state.avatar_service.uses_green_screen(options.avatar_id)
            if options.tts == "upload":
                raise ValueError("請重新上傳音訊建立工作。")
            job = await queue.submit(options.model_dump())
        else:
            job = await queue.action(key, cmd, data.get("epochs"))
        return web.json_response(job)
    except (KeyError, TypeError, ValidationError):
        return web.json_response({"msg": "找不到工作或參數無效。"}, status=400)
    except (ValueError, ServiceError) as exc:
        return web.json_response({"msg": str(exc)}, status=409)


async def media(request):
    queue = request.app[QUEUE]
    key, name = request.match_info["job_id"], request.match_info["file"]
    if key not in queue.jobs or not MEDIA.fullmatch(name):
        raise web.HTTPNotFound()
    path = queue.root / key / name
    if path.is_symlink() or not path.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(path, headers={"Cache-Control": "no-store"})


async def import_package(request):
    try:
        async with temporary_directory() as tmp:
            path = Path(tmp) / "avatar.zip"
            await upload(request, path, 2 * 1024**3)
            avatar = await asyncio.to_thread(adapter.import_training_avatar, path)
            return web.json_response({"avatar": avatar})
    except (ValueError, OSError):
        return web.json_response(
            {"msg": "無法匯入，請檢查角色包格式及名稱。"}, status=400
        )


async def export_package(request):
    async with temporary_directory() as tmp:
        path = Path(tmp) / "avatar.zip"
        try:
            await asyncio.to_thread(
                adapter.export_training_avatar, request.match_info["avatar_id"], path
            )
        except (ValueError, OSError):
            return web.json_response({"msg": "角色無法匯出。"}, status=400)
        response = web.StreamResponse(
            headers={
                "Content-Type": "application/zip",
                "Content-Disposition": "attachment; filename=avatar.zip",
            }
        )
        await response.prepare(request)
        with path.open("rb") as stream:
            while chunk := await asyncio.to_thread(stream.read, 256 * 1024):
                await response.write(chunk)
        return response


def register_training(app):
    app[QUEUE] = TrainingQueue(get_data_dir() / "training", run_stage)
    app.cleanup_ctx.append(lifecycle)
    app.router.add_get("/api/training", status)
    app.router.add_post("/api/training", submit)
    app.router.add_post("/api/training/{job_id}", action)
    app.router.add_get("/api/training/{job_id}/{file}", media)
    app.router.add_post("/api/training-import", import_package)
    app.router.add_get("/api/training-export/{avatar_id}", export_package)
