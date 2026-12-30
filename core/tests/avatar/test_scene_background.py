# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

from pathlib import Path
from types import SimpleNamespace
import asyncio
import json

import cv2
import numpy as np
import pytest
from aiohttp import web

from nova_render.scene import service
from nova_render import catalog
from nova_render.adapter import create_avatar_service
from nova_core.server.routes import settings as settings_routes

pytestmark = pytest.mark.avatar


@pytest.fixture(autouse=True)
def avatar_service(monkeypatch):
    monkeypatch.setattr(settings_routes.state, "avatar_service", create_avatar_service())


def test_green_screen_composites_person_and_keeps_background_independent(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    source = tmp_path / "uploaded.png"
    background = np.full((64, 64, 3), (200, 40, 20), np.uint8)
    assert cv2.imwrite(str(source), background)
    item = service.add_background(source, "studio.png")

    scene = service.SceneService()
    try:
        scene.select(item["id"], fade_seconds=0)
        foreground = np.full((64, 64, 3), (52, 185, 53), np.uint8)
        foreground[20:44, 20:44] = (20, 20, 210)
        result = scene.compose(foreground, green_screen=True)
        assert np.array_equal(result[0, 0], background[0, 0])
        assert np.array_equal(result[30, 30], foreground[30, 30])
        assert np.array_equal(scene.compose(foreground, green_screen=False), foreground)
    finally:
        scene.close()


def test_chroma_composite_despills_translucent_and_opaque_edge_without_changing_interior():
    foreground = np.full((48, 48, 3), (20, 180, 20), np.uint8)
    foreground[8:40, 8:40] = (90, 105, 90)
    foreground[8:40, 8] = (60, 115, 60)  # Green mixed into a translucent edge.
    foreground[8:40, 9] = (80, 100, 80)  # Opaque pixel with a green fringe.
    background = np.full_like(foreground, 100)

    result = service.chroma_composite(foreground, background)

    assert np.array_equal(result[0, 0], background[0, 0])
    assert result[24, 8, 1] <= result[24, 8, 0] + 1
    assert result[24, 9, 1] <= result[24, 9, 0] + 1
    # Far from any green edge (well past the despill radius, and away from
    # the block's own far border): untouched bit-for-bit.
    assert np.array_equal(result[24, 28], foreground[24, 28])


def test_chroma_composite_cleans_a_wide_ambient_spill_halo_on_high_resolution_frame():
    """A real camera's green-screen bounce light spills ~15-20px around the
    silhouette (measured on production footage), not just a few pixels. A
    fixed, narrow edge band misses most of that halo and leaves a visible
    green fringe once composited onto a new background."""
    height = 1200  # Scales the despill radius up from its low-resolution floor.
    foreground = np.full((height, 64, 3), (20, 180, 20), np.uint8)
    foreground[:, 20:] = (90, 95, 90)  # True interior: a faint, legitimate cool tint.
    foreground[:, 18:20] = (60, 115, 60)  # Translucent transition into the screen.
    # Ambient spill band: still classified "clean foreground" by the old
    # excess<=20 rule, but visibly green a dozen pixels into the silhouette.
    for offset, excess in enumerate([18, 16, 14, 12, 10, 8, 6]):
        column = 20 + offset
        foreground[:, column] = (90, 90 + excess, 90)

    background = np.full_like(foreground, 150)
    result = service.chroma_composite(foreground, background)

    for offset in range(4):  # Close to the edge: the halo must be cleaned up.
        column = 20 + offset
        assert result[0, column, 1] <= result[0, column, 0] + 2, f"column {column} still shows green spill"
    # Far past the measured halo width: legitimate interior color is untouched.
    assert np.array_equal(result[0, 60], foreground[0, 60])


@pytest.mark.live
def test_chroma_composite_fits_the_render_frame_budget_on_a_portrait_avatar():
    """Compositing runs on the render thread for every frame. Past the 40ms
    budget at 25fps the WebRTC media clock falls behind real time, which
    shows up as heavy idle-state jitter."""
    import time

    height, width = 1920, 1080
    yy, xx = np.mgrid[0:height, 0:width]
    person = ((xx - width / 2) / 380) ** 2 + ((yy - height) / 1400) ** 2 < 1
    foreground = np.full((height, width, 3), (60, 200, 80), np.uint8)
    foreground[person] = (120, 110, 150)
    background = np.full_like(foreground, 150)

    service.chroma_composite(foreground, background)
    timings = []
    for _ in range(5):
        started = time.perf_counter()
        service.chroma_composite(foreground, background)
        timings.append(time.perf_counter() - started)
    assert sorted(timings)[2] < 0.030


def test_background_catalog_rejects_unsupported_file(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    source = tmp_path / "uploaded.txt"
    source.write_text("not an image")
    with pytest.raises(service.SceneError):
        service.add_background(source, "script.txt")
    assert source.is_file()


def test_background_selection_rejects_missing_id(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    scene = service.SceneService()
    with pytest.raises(service.SceneError):
        scene.select("../../other")
    assert scene.snapshot()["background_id"] == ""


def test_existing_green_trial_and_new_asset_flags(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "avatars_root", lambda: tmp_path)
    for avatar_id in ("musetalk_avatar", "musetalk_other"):
        avatar = tmp_path / avatar_id
        avatar.mkdir()
        (avatar / "latents.pt").write_bytes(b"test")
        (avatar / "mask").mkdir()
    assert catalog.avatar_uses_green_screen("musetalk_avatar")
    assert not catalog.avatar_uses_green_screen("musetalk_other")
    archived = catalog.archive_avatar("musetalk_other")
    assert archived.is_dir()
    assert not (tmp_path / "musetalk_other").exists()
    assert [item["id"] for item in catalog.list_avatar_characters()] == ["musetalk_avatar"]
    assert catalog.list_archived_avatars() == [
        {"archive_name": archived.name, "avatar_id": "musetalk_other"}
    ]
    assert catalog.restore_avatar(archived.name) == "musetalk_other"
    assert (tmp_path / "musetalk_other").is_dir()


def test_archived_avatar_can_be_permanently_deleted_without_touching_active_avatars(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "avatars_root", lambda: tmp_path)
    active = tmp_path / "musetalk_active"
    active.mkdir()
    archived_source = tmp_path / "musetalk_old"
    archived_source.mkdir()
    (archived_source / "source.mp4").write_bytes(b"original upload")
    archive = catalog.archive_avatar("musetalk_old")

    with pytest.raises(ValueError, match="找不到封存"):
        catalog.delete_archived_avatar("../musetalk_active")
    assert catalog.delete_archived_avatar(archive.name) == "musetalk_old"
    assert not archive.exists()
    assert active.is_dir()
    assert catalog.list_archived_avatars() == []


def test_archived_avatar_delete_route_removes_only_the_requested_archive(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "avatars_root", lambda: tmp_path)
    monkeypatch.setattr(settings_routes.state, "config", SimpleNamespace())
    archives = []
    for avatar_id in ("musetalk_one", "musetalk_two"):
        source = tmp_path / avatar_id
        source.mkdir()
        archives.append(catalog.archive_avatar(avatar_id))
    request = SimpleNamespace(match_info={"archive_name": archives[0].name})

    response = asyncio.run(settings_routes.delete_archived_avatar_permanently(request))

    assert response.status == 200
    assert json.loads(response.text)["data"]["avatar_id"] == "musetalk_one"
    assert not archives[0].exists()
    assert archives[1].is_dir()


def test_console_scene_preview_uses_selected_background(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "avatars_root", lambda: tmp_path / "avatars")
    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    avatar = tmp_path / "avatars" / "musetalk_avatar"
    (avatar / "full_imgs").mkdir(parents=True)
    (avatar / "mask").mkdir()
    (avatar / "latents.pt").write_bytes(b"test")
    foreground = np.full((64, 64, 3), (52, 185, 53), np.uint8)
    foreground[20:44, 20:44] = (20, 20, 210)
    assert cv2.imwrite(str(avatar / "full_imgs" / "00000000.png"), foreground)
    upload = tmp_path / "background.png"
    assert cv2.imwrite(str(upload), np.full((64, 64, 3), (200, 40, 20), np.uint8))
    item = service.add_background(upload, "background.png")
    scene = service.SceneService()
    try:
        scene.select(item["id"], fade_seconds=0)
        jpeg = service.render_avatar_preview("musetalk_avatar", scene)
        rendered = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        assert rendered is not None
        assert np.max(np.abs(rendered[0, 0].astype(int) - (200, 40, 20))) < 8
        assert np.max(np.abs(rendered[30, 30].astype(int) - (20, 20, 210))) < 8
        second_upload = tmp_path / "second.png"
        assert cv2.imwrite(str(second_upload), np.full((64, 64, 3), (20, 80, 180), np.uint8))
        second_item = service.add_background(second_upload, "second.png")
        scene.select(second_item["id"], fade_seconds=0.2)
        immediate = cv2.imdecode(
            np.frombuffer(service.render_avatar_preview("musetalk_avatar", scene), np.uint8),
            cv2.IMREAD_COLOR,
        )
        assert np.max(np.abs(immediate[0, 0].astype(int) - (20, 80, 180))) < 8
    finally:
        scene.close()


def _add_split_background(tmp_path):
    """A 9:16 background, dark on the left and bright on the right."""
    picture = np.zeros((1280, 720, 3), np.uint8)
    picture[:, 360:] = 200
    upload = tmp_path / "split.png"
    assert cv2.imwrite(str(upload), picture)
    return service.add_background(upload, "split.png")["id"]


def test_surround_is_the_scene_and_its_mirror_so_it_repeats_without_a_seam(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    strip = cv2.imdecode(np.frombuffer(service.render_surround(_add_split_background(tmp_path)), np.uint8),
                         cv2.IMREAD_COLOR)
    assert strip.shape == (1280, 1440, 3)
    left_edge, before_seam, after_seam, right_edge = (int(strip[640, x, 0]) for x in (0, 719, 720, 1439))
    assert max(left_edge, right_edge) < 8 and min(before_seam, after_seam) > 192


def test_stage_continues_the_scene_only_behind_a_green_screen_avatar(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    background_id = _add_split_background(tmp_path)
    avatars = settings_routes.state.avatar_service
    monkeypatch.setattr(settings_routes.state, "config",
                        SimpleNamespace(model=SimpleNamespace(avatar_id="presenter"), stage=SimpleNamespace()))
    monkeypatch.setattr(settings_routes.state, "voice_sessions", {})
    monkeypatch.setattr(avatars, "scene_snapshot", lambda: {"background_id": background_id, "revision": 1})

    async def scene_id(green_screen):
        monkeypatch.setattr(avatars, "uses_green_screen", lambda avatar_id: green_screen and avatar_id == "presenter")
        return json.loads((await settings_routes.get_stage_settings(None)).text)["data"]["scene_background_id"]

    async def surround(wanted):
        return await settings_routes.background_surround(SimpleNamespace(match_info={"background_id": wanted}))

    assert asyncio.run(scene_id(True)) == background_id
    assert asyncio.run(scene_id(False)) == ""
    assert asyncio.run(surround(background_id)).content_type == "image/jpeg"
    for unknown in ("0" * 12, "../../etc"):
        with pytest.raises(web.HTTPNotFound):
            asyncio.run(surround(unknown))


def test_background_can_be_archived_and_restored_without_changing_id(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    upload = tmp_path / "studio.png"
    assert cv2.imwrite(str(upload), np.full((32, 32, 3), (30, 80, 150), np.uint8))
    item = service.add_background(upload, "studio.png")
    archive = service.archive_background(item["id"])
    assert service.list_backgrounds() == []
    assert service.list_archived_backgrounds() == [{
        "archive_name": archive.name, "id": item["id"], "label": "studio", "kind": "image",
    }]
    conflict = tmp_path / "backgrounds" / f"{item['id']}.json"
    conflict.write_text("{}", encoding="utf-8")
    with pytest.raises(service.SceneError, match="同 ID 背景已存在"):
        service.restore_background(archive.name)
    assert archive.is_dir()
    conflict.unlink()
    assert service.restore_background(archive.name) == item["id"]
    assert [entry["id"] for entry in service.list_backgrounds()] == [item["id"]]
    assert service.list_archived_backgrounds() == []


def test_active_background_cannot_be_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    upload = tmp_path / "studio.png"
    assert cv2.imwrite(str(upload), np.full((32, 32, 3), (30, 80, 150), np.uint8))
    item = service.add_background(upload, "studio.png")
    monkeypatch.setattr(settings_routes.state, "config", SimpleNamespace(
        stage=SimpleNamespace(background_id=item["id"]),
    ))
    request = SimpleNamespace(match_info={"background_id": item["id"]})
    response = asyncio.run(settings_routes.delete_background(request))
    assert response.status == 409
    assert [entry["id"] for entry in service.list_backgrounds()] == [item["id"]]


def _png_claiming(width: int, height: int) -> bytes:
    """A tiny PNG whose header declares ``width``x``height`` pixels."""
    import io
    import struct
    import zlib

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (1, 1)).save(buffer, "PNG")
    data = bytearray(buffer.getvalue())
    data[16:24] = struct.pack(">II", width, height)
    data[29:33] = struct.pack(">I", zlib.crc32(bytes(data[12:29])) & 0xFFFFFFFF)
    return bytes(data)


def _gif_claiming(width: int, height: int) -> bytes:
    import io
    import struct

    from PIL import Image

    buffer = io.BytesIO()
    Image.new("P", (1, 1)).save(buffer, "GIF")
    data = bytearray(buffer.getvalue())
    data[6:10] = struct.pack("<HH", width, height)
    return bytes(data)


@pytest.mark.parametrize("name, data", [
    ("huge.png", _png_claiming(5000, 5000)),
    ("huge.gif", _gif_claiming(5000, 5000)),
    # Past Pillow's own decompression-bomb limit, which raises on open.
    ("bomb.png", _png_claiming(30000, 30000)),
    ("bomb.gif", _gif_claiming(30000, 30000)),
], ids=["huge-png", "huge-gif", "bomb-png", "bomb-gif"])
def test_background_pixel_count_is_checked_from_the_header_before_decoding(
    tmp_path, monkeypatch, name, data,
):
    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    monkeypatch.setattr(service.cv2, "imread", lambda *_a, **_k: pytest.fail("decoded"))
    monkeypatch.setattr(service.Image.Image, "convert", lambda *_a, **_k: pytest.fail("decoded"))
    upload = tmp_path / name
    upload.write_bytes(data)
    with pytest.raises(service.SceneError, match="解析度過高"):
        service.add_background(upload, name)
    assert not (tmp_path / "backgrounds").exists() or not any((tmp_path / "backgrounds").iterdir())


@pytest.mark.parametrize("name", ["disguised.gif", "disguised.png"])
def test_background_name_cannot_reach_other_pillow_decoders(tmp_path, monkeypatch, name):
    from PIL import Image

    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    upload = tmp_path / name
    Image.new("RGB", (8, 8)).save(upload, "TIFF")
    with pytest.raises(service.SceneError, match="無法解碼背景"):
        service.add_background(upload, name)


def test_background_bomb_upload_answers_400(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "backgrounds_root", lambda: tmp_path / "backgrounds")
    monkeypatch.setattr(settings_routes.state, "config", SimpleNamespace())
    from aiohttp import FormData
    from access_helpers import access_client

    async def run():
        async with access_client() as client:
            form = FormData()
            form.add_field("background", _gif_claiming(30000, 30000), filename="bomb.gif",
                           content_type="image/gif")
            response = await client.post("/api/backgrounds", data=form)
            assert response.status == 400, await response.text()
            # The upload's temporary file has no suffix; the original name picks the decoder.
            assert "解析度過高" in (await response.json())["msg"]
    asyncio.run(run())
    assert not any((tmp_path / "backgrounds").iterdir())


def _make_musetalk_avatar(root: Path, avatar_id: str, info: dict | None) -> None:
    avatar = root / avatar_id
    (avatar / "mask").mkdir(parents=True)
    (avatar / "latents.pt").write_bytes(b"w")
    if info is not None:
        (avatar / "avator_info.json").write_text(json.dumps(info), encoding="utf-8")


def test_green_screen_follows_the_asset_flag_for_musetalk(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "avatars_root", lambda: tmp_path)
    _make_musetalk_avatar(tmp_path, "custom_green", {"green_screen": True})
    _make_musetalk_avatar(tmp_path, "custom_plain", {})
    _make_musetalk_avatar(tmp_path, "custom_noinfo", None)

    assert catalog.avatar_uses_green_screen("custom_green")
    assert not catalog.avatar_uses_green_screen("custom_plain")
    assert not catalog.avatar_uses_green_screen("custom_noinfo")
    flags = {item["id"]: item["green_screen"] for item in catalog.list_avatar_characters()}
    assert flags == {"custom_green": True, "custom_plain": False, "custom_noinfo": False}


@pytest.mark.parametrize("flag", [True, False])
def test_base_avatar_applies_the_background_by_asset_flag(tmp_path, monkeypatch, flag):
    from nova_render.base import BaseAvatar

    monkeypatch.setattr(catalog, "avatars_root", lambda: tmp_path)
    _make_musetalk_avatar(tmp_path, "custom", {"green_screen": flag})
    config = SimpleNamespace(
        model=SimpleNamespace(type="musetalk", avatar_id="custom"),
        audio=SimpleNamespace(fps=50),
        sessionid=1,
    )
    assert BaseAvatar(config)._green_screen is flag
