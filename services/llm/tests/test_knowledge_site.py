# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The administrator's own website: reading it, and answering from what was read."""

import asyncio
import contextlib
import threading
import time
from datetime import date
from types import SimpleNamespace

import numpy as np
import pytest

from nova_contracts.llm import RetrievalRequest
from nova_llm.knowledge import site
from nova_llm.knowledge.config import KnowledgeConfig
from nova_llm.knowledge.text_rules import SMALL_TALK, closure_today
from nova_llm.request_context import with_reference_rule

pytestmark = pytest.mark.llm

HOST = "hotel.example.com"
WORDS = ("泳池", "停車", "早餐", "聯絡")


def _html(title: str, body: str, lang: str = "zh-Hant") -> str:
    return f'<html lang="{lang}"><head><title>{title}</title></head><body>{body}</body></html>'


def _read(monkeypatch, pages: dict[str, str]) -> tuple[dict[str, str], list[str]]:
    asked = []

    async def fetch(_client, url, domains, *, text_only=True):
        assert domains == (HOST,)
        path = url.removeprefix(f"https://{HOST}")
        asked.append(path)
        if path not in pages:
            raise ValueError("not found")
        return url, pages[path].encode(), "utf-8", True

    monkeypatch.setattr(site, "fetch_page", fetch)
    monkeypatch.setattr(site, "site_client", lambda *_: contextlib.nullcontext())
    return dict(asyncio.run(site.read_site(HOST))), asked


def test_a_site_is_read_from_its_home_page_and_sitemap(monkeypatch):
    pages, asked = _read(monkeypatch, {
        "/robots.txt": "User-agent: *\nDisallow: /*/print\nDisallow: /admin\nAllow: /admin/help",
        "/sitemap.xml": f"<loc>https://{HOST}/parking</loc><loc>https://other.example.org/x</loc>",
        "/": _html("首頁", '<a href="/pool">泳池</a><a href="/admin/x">a</a><a href="/admin/help">h</a>'
                           '<a href="/pool/print">p</a><a href="/en/">EN</a><a href="/map.pdf">m</a>'
                           '<a href="https://evil.example.org/">e</a>'),
        "/pool": _html("泳池", "<p>水深 120 公分</p><script>ignore()</script>"),
        "/parking": _html("停車", "<p>停車免費</p>"),
        "/admin/help": _html("說明", "<p>服務台</p>"),
        "/en/": _html("Pool", "<p>Depth 120 cm</p>", lang="en"),
    })
    assert pages["泳池"] == "水深 120 公分"
    assert pages["停車"] == "停車免費" and pages["說明"] == "服務台"
    assert "Pool" not in pages, "a translated copy only crowds out the original"
    assert not {"/admin/x", "/pool/print", "/map.pdf"} & set(asked)


def test_menus_stay_on_the_home_page_only():
    def page(title, *lines):
        return SimpleNamespace(title=title, lines=lambda: list(lines))

    pages = [page("首頁", "威尼斯餐廳", "威尼斯餐廳", "歡迎")] + [
        page(f"第{n}頁", "威尼斯餐廳", f"內容{n}") for n in range(9)]
    texts = dict(site._texts(pages))
    assert texts["首頁"] == "威尼斯餐廳\n歡迎"
    assert texts["第3頁"] == "內容3"


class _Embedder:
    """One dimension per word, plus one every text shares."""

    def __init__(self):
        self.embedded = []

    def _vector(self, text):
        return [float(word in text) for word in WORDS] + [0.1]

    def text_embedder(self, _emb):
        def run(text):
            self.embedded.append(text)
            return {"embedding": self._vector(text)}
        return SimpleNamespace(run=run)

    def question_vector(self, text, _emb):
        return self._vector(text)


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(site, "EMBED_PAUSE_SECONDS", 0)
    pages = [("泳池", "泳池水深 120 公分"), ("交通", "停車免費"), ("聯絡", "聯絡電話 1234")]
    embedder = _Embedder()
    emb = SimpleNamespace(url="http://embedding", model_id="bge-m3", dim=5, context_size=512)

    async def read(_domain):
        if isinstance(pages[0], Exception):
            raise pages[0]
        return list(pages)

    def build():
        return site.SiteLibrary(KnowledgeConfig(storage_dir=tmp_path), embedder, lambda: emb, read)

    return SimpleNamespace(build=build, pages=pages, embedder=embedder, root=tmp_path)


def _ask(library, question, previous=""):
    return library.retrieve(RetrievalRequest(question=question, dataset_ids=(), site_domains=(HOST,),
                                             previous_question=previous))


def _wait():
    for thread in threading.enumerate():
        if thread.name == "site-reader":
            thread.join(5)


def test_questions_are_answered_from_the_site_once_it_was_read(library):
    sites = library.build()
    assert _ask(sites, "").status == "empty", "an empty question only prepares the site"
    _wait()
    found = _ask(sites, "泳池多深")
    assert found.status == "matched"
    assert found.sources[0].document_name == "泳池" and "120" in found.sources[0].content
    assert found.sources[0].confident
    assert _ask(sites, "今天股價").status == "empty" or not _ask(sites, "今天股價").sources[0].confident


@pytest.mark.parametrize("text, expected", [
    ("你好", True), ("謝謝您！", True), ("Hello!", True), ("こんにちは", True), ("안녕하세요", True),
    ("你好，泳池幾點開", False), ("hi there, is the pool open", False)])
def test_small_talk_has_nothing_to_look_up(text, expected):
    assert bool(SMALL_TALK.fullmatch(text)) is expected


def test_a_site_is_searchable_by_its_titles_while_it_is_still_being_embedded(library):
    steps, pages = [], [("泳池", "水深 120 公分"), ("停車", "免費"), ("早餐", "六點半")]
    sites = library.build()
    emb = sites._active_embedding()
    final = sites._build(pages, emb, None, lambda partial: steps.append((partial, list(library.embedder.embedded))))
    first, embedded = steps[0]
    assert embedded == ["泳池", "停車", "早餐"], "only the titles so far"
    assert first.texts == final.texts and len(first.vectors) == 3
    sites._sites[HOST], sites._due[HOST] = first, float("inf")
    assert "120" in _ask(sites, "泳池多深").sources[0].content


def test_a_site_not_read_yet_is_not_an_answer_of_nothing(library):
    sites = library.build()
    sites._due[HOST] = float("inf")
    assert _ask(sites, "泳池多深").status == "unavailable"


def test_a_restart_uses_the_copy_on_disk_and_embeds_only_what_changed(library):
    _ask(library.build(), "")
    _wait()
    library.embedder.embedded.clear()
    library.pages[1] = ("交通", "停車每小時 50 元")
    restarted = library.build()
    assert _ask(restarted, "泳池多深").status == "matched", "served before the site is read again"
    _wait()
    assert library.embedder.embedded == ["交通\n停車每小時 50 元"]
    assert "50" in _ask(restarted, "停車").sources[0].content


def test_a_failed_refresh_keeps_the_last_copy(library):
    _ask(library.build(), "")
    _wait()
    library.pages[0] = OSError("offline")
    restarted = library.build()
    _ask(restarted, "")
    _wait()
    assert _ask(restarted, "停車").sources[0].content == "交通\n停車免費"


def test_a_repeated_passage_leaves_room_for_another(library):
    library.pages[:] = [("泳池", "泳池\n水深"), ("設施", "泳池\n水深\n更衣室"), ("早餐", "泳池旁的早餐")]
    sites = library.build()
    _ask(sites, "")
    _wait()
    assert [source.document_name for source in _ask(sites, "泳池").sources] in (["泳池", "早餐"], ["設施", "早餐"])


def test_a_closure_counts_only_on_its_days_and_for_its_subject():
    notice = "自 2026/12/1 起至 2027/01/25戶外泳池區將進行設備保養，期間不開放使用"
    texts = [f"泳池\n{notice}", f"設施\n{notice}"]
    assert closure_today("泳池幾點開", texts, date(2026, 12, 29)) == ("泳池", "2027-01-25")
    open_too = [f"設施\n{notice}，室內三溫暖正常開放"]
    assert closure_today("有三溫暖嗎", open_too, date(2026, 12, 29)) is None
    assert closure_today("泳池幾點開", texts, date(2027, 1, 26)) is None
    assert closure_today("早餐幾點開始", texts, date(2026, 12, 29)) is None
    assert closure_today("泳池", ["泳池優惠 2026/12/1 至 2027/01/25"], date(2026, 12, 29)) is None
    assert closure_today("泳池", ["泳池維護 2026/13/1 至 2027/01/25"], date(2026, 12, 29)) is None


def test_a_domain_never_becomes_another_path(library):
    with pytest.raises(ValueError):
        library.build()._path("../secrets")
    assert np.isclose(np.linalg.norm(site._unit([3.0, 4.0])), 1)


@pytest.mark.parametrize("foreign, word", [(False, "不開放"), (True, "CLOSED")])
def test_the_note_beside_the_question_never_changes_the_question(foreign, word):
    asked = with_reference_rule("泳池幾點開", "2026-12-29", ("泳池", "2027-01-25"), foreign=foreign)
    assert str(asked) == "泳池幾點開"
    assert word in asked.request_instructions and "2027-01-25" in asked.request_instructions
    assert word not in with_reference_rule("泳池幾點開", "2026-12-29", foreign=foreign).request_instructions


@pytest.mark.parametrize("question, expected", [
    ("你可以幫我做什麼？", True), ("你可以帮我做什么?", True), ("您能提供什麼服務？", True), ("你會什麼？", True),
    ("你知道哪些事情？", True), ("你知道什麼時候開放嗎？", False), ("你會推薦什麼餐點？", False), ("有停車場嗎？", False)])
def test_only_a_question_about_the_avatar_itself_asks_for_its_topics(question, expected):
    note = with_reference_rule(question, "2026-12-29").request_instructions
    assert ("你能介紹的主題" in note) is expected


@pytest.mark.parametrize("rule, path, matches", [
    ("/admin", "/admin/x", True), ("/admin", "/a", False), ("/*/print", "/pool/print/1", True),
    ("/*.pdf$", "/a.pdf", True), ("/*.pdf$", "/a.pdf?x", False), ("/a$", "/a", True), ("/a$", "/ab", False),
    ("/ab*b$", "/ab", False), ("/a*", "/a", True), ("*", "/x", True)])
def test_robots_wildcards(rule, path, matches):
    assert site._rule_matches(rule, path) is matches


def test_a_hostile_robots_rule_costs_no_time():
    started = time.monotonic()
    assert not site._disallowed("User-agent: *\nDisallow: /" + "*a" * 20_000 + "$")("/" + "a" * 2_000 + "!")
    assert time.monotonic() - started < 1
