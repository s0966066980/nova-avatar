# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""The administrator's own websites, read in advance and searched like the knowledge base.

Search engines block or rate-limit keyless requests, so a question about the venue cannot
depend on them. The pages of each configured domain are read in the background, split and
embedded; nothing about a visitor ever leaves the server. A copy on disk serves the next
start at once, and lets a refresh embed only the passages that changed.
"""
from __future__ import annotations

import asyncio
import re
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import aiohttp
import numpy as np

from nova_contracts.llm import Retrieval, RetrievalRequest, RetrievedChunk
from nova_core.utils.logging import logger
from nova_llm.knowledge.config import MODEL_CONFIDENT_SCORES, KnowledgeConfig
from nova_llm.knowledge.embedding import ChunkEmbedder
from nova_llm.knowledge.embedding_supervisor import ActiveEmbeddingConfig
from nova_llm.knowledge.parsers import max_chars_for_context, split_document
from nova_llm.knowledge.text_rules import MAX_CHUNK_CHARS, MAX_CHUNKS
from nova_llm.web_search.service import PageText, fetch_page, public_url, site_client

MAX_PAGES = 120
PARALLEL = 6
READ_SECONDS = 60
REFRESH_SECONDS = 6 * 3600
RETRY_SECONDS = 60
MAX_TITLE_CHARS = 80
MAX_PAGE_CHARS = 20_000
MAX_ROBOTS_CHARS = 100_000
# Passages are embedded one at a time with a pause, so a visitor's question gets its turn.
EMBED_PAUSE_SECONDS = 0.1
PUBLISH_EVERY = 25
_NOT_A_PAGE = re.compile(r"\.(?:jpe?g|png|gif|svg|webp|ico|css|js|pdf|zip|mp[34]|docx?|xlsx?)$", re.I)


@dataclass(frozen=True)
class _Site:
    model_id: str
    names: list[str]
    texts: list[str]
    vectors: np.ndarray

    def save(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_suffix(".part.npz")
        np.savez(partial, model_id=self.model_id, names=self.names, texts=self.texts, vectors=self.vectors)
        partial.replace(path)

    @classmethod
    def load(cls, path: Path) -> _Site:
        with np.load(path, allow_pickle=False) as data:
            return cls(str(data["model_id"]), data["names"].tolist(), data["texts"].tolist(), data["vectors"])


class _Page(PageText):
    """A page's title, its text line by line, and its links (menus included)."""

    def __init__(self) -> None:
        super().__init__()
        self.title = ""
        self.lang = ""
        self.links: list[str] = []
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        self._in_title = tag == "title" and not self.hidden
        if tag == "html":
            self.lang = (dict(attrs).get("lang") or "").lower().split("-")[0]
        href = dict(attrs).get("href") if tag == "a" else None
        if href:
            self.links.append(href)

    def handle_data(self, data):
        if self._in_title:
            self.title = (self.title + " ".join(data.split()))[:MAX_TITLE_CHARS]
            self._in_title = False
        else:
            super().handle_data(data)

    def lines(self) -> list[str]:
        return [line for line in (" ".join(part.split()) for part in self.parts) if line]


def _rule_matches(rule: str, path: str) -> bool:
    """``*`` and a closing ``$`` as robots.txt means them; no regex, because the site writes the rule."""
    ends = rule.endswith("$")
    first, *rest = rule.removesuffix("$").split("*")
    if not path.startswith(first):
        return False
    if not rest:
        return not ends or path == first
    at = len(first)
    for piece in rest[:-1]:
        found = path.find(piece, at)
        if found < 0:
            return False
        at = found + len(piece)
    last = rest[-1]
    return len(path) - len(last) >= at and path.endswith(last) if ends else path.find(last, at) >= 0


def _disallowed(robots: str) -> Callable[[str], bool]:
    """The ``User-agent: *`` rules; ``urllib.robotparser`` does not know ``*`` inside a path."""
    rules: list[tuple[int, bool, str]] = []
    applies = in_agents = False
    for line in robots[:MAX_ROBOTS_CHARS].splitlines():
        key, _, value = line.split("#")[0].partition(":")
        key, value = key.strip().lower(), value.strip()
        if key == "user-agent":
            applies = value == "*" or (in_agents and applies)
            in_agents = True
            continue
        in_agents = False
        if applies and value and key in ("allow", "disallow"):
            rules.append((len(value), key == "allow", value))

    def check(path: str) -> bool:
        matched = [rule[:2] for rule in rules if _rule_matches(rule[2], path)]
        return bool(matched) and not max(matched)[1]

    return check


async def read_site(domain: str) -> list[tuple[str, str]]:
    """``(title, text)`` of the site's pages, reached from its home page and sitemap."""
    deadline = time.monotonic() + READ_SECONDS
    async with site_client() as client:
        async def raw(url: str, *, page: bool = False) -> tuple[str, str]:
            url, body, charset, _ = await fetch_page(client, url, (domain,), text_only=page)
            return url, body.decode(charset, errors="replace")

        try:
            blocked = _disallowed((await raw(f"https://{domain}/robots.txt"))[1])
        except aiohttp.ClientResponseError as exc:
            if exc.status >= 500:
                raise  # the site cannot say what may be read
            blocked = _disallowed("")
        try:
            sitemap = re.findall(r"<loc>\s*([^<\s]+)", (await raw(f"https://{domain}/sitemap.xml"))[1])
        except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, LookupError):
            sitemap = []

        seen: set[tuple[str, str]] = set()
        waiting: list[str] = []

        def add(links: list[str], base: str) -> None:
            for link in links:
                try:
                    url = public_url(urljoin(base, link.strip()), (domain,))
                except ValueError:
                    continue
                parts = urlsplit(url)
                path = parts.path + (f"?{parts.query}" if parts.query else "")
                key = ((parts.hostname or "").removeprefix("www."), path.rstrip("/"))
                if key not in seen and not _NOT_A_PAGE.search(parts.path) and not blocked(path):
                    seen.add(key)
                    waiting.append(url)

        async def read(url: str) -> tuple[str, _Page] | None:
            try:
                final, html = await raw(url, page=True)
                return final, await asyncio.to_thread(_parse, html)
            except (aiohttp.ClientError, asyncio.TimeoutError, OSError, ValueError, LookupError):
                return None

        add([f"https://{domain}/"], "")
        pages: list[_Page] = []
        tried = 0
        while waiting and tried < MAX_PAGES and time.monotonic() < deadline:
            batch = waiting[:min(PARALLEL, MAX_PAGES - tried)]
            del waiting[:len(batch)]
            tried += len(batch)
            for found in await asyncio.gather(*(read(url) for url in batch)):
                # Translated copies would only crowd out the pages they were made from.
                if found and (not pages or found[1].lang == pages[0].lang):
                    pages.append(found[1])
                    add(found[1].links, found[0])
            if tried == 1:
                add(sitemap, f"https://{domain}/")
    return _texts(pages)


def _parse(html: str) -> _Page:
    page = _Page()
    page.feed(html)
    return page


def _texts(pages: list[_Page]) -> list[tuple[str, str]]:
    """Every distinct page; lines that most of the site repeats (menus) stay on the home page only."""
    lines = [page.lines() for page in pages]
    seen_on = Counter(line for page in lines for line in set(page))
    common = {line for line, count in seen_on.items() if len(pages) >= 8 and count > len(pages) / 4}
    texts: dict[str, str] = {}
    for index, (page, content) in enumerate(zip(pages, lines)):
        kept = [line for line in content if line not in common] if index else dict.fromkeys(content)
        text = "\n".join(kept)[:MAX_PAGE_CHARS]
        if text:
            texts.setdefault(text, page.title)
    return [(title, text) for text, title in texts.items()]


class SiteLibrary:
    """Searchable copies of the configured sites; an unknown or stale one is read in the background."""

    def __init__(self, config: KnowledgeConfig, embedder: ChunkEmbedder,
                 active_embedding: Callable[[], ActiveEmbeddingConfig],
                 read: Callable = read_site) -> None:
        self._config = config
        self._embedder = embedder
        self._active_embedding = active_embedding
        self._read = read
        self._lock = threading.Lock()
        self._sites: dict[str, _Site] = {}
        self._due: dict[str, float] = {}
        self._reading: set[str] = set()

    def retrieve(self, request: RetrievalRequest) -> Retrieval:
        """The passages of the sites that match the question; an empty question only prepares them."""
        if not request.site_domains:
            return Retrieval(status="empty")
        emb = self._active_embedding()
        if not (emb.url and emb.model_id and emb.dim > 0):
            return Retrieval(status="empty")
        sites = [site for domain in request.site_domains if (site := self._site(domain, emb))]
        question = request.question.strip()[:2000]
        if question and not sites:
            return Retrieval(status="unavailable")  # still being read: not the same as knowing nothing
        if not question:
            return Retrieval(status="empty")
        threshold = self._config.threshold_for(emb.model_id)
        confident = MODEL_CONFIDENT_SCORES.get(emb.model_id, 0)
        vectors = np.concatenate([site.vectors for site in sites])

        def embed(text: str) -> np.ndarray:
            return _unit(self._embedder.question_vector(text, emb))

        scores = vectors @ embed(question)
        previous = request.previous_question.strip()[:2000]
        if previous and scores.max() >= threshold:
            scores = np.maximum(scores, vectors @ embed(f"{previous}\n{question}"))
        names = [name for site in sites for name in site.names]
        texts = [text for site in sites for text in site.texts]
        best: list[int] = []
        shown: set[str] = set()
        for index in np.argsort(-scores):
            if scores[index] < threshold or len(best) == MAX_CHUNKS:
                break
            lines = set(texts[index].split("\n")[1:])
            if len(lines & shown) * 2 <= len(lines):  # else mostly said by a better passage
                best.append(int(index))
                shown |= lines
        return Retrieval(status="matched" if best else "empty", sources=tuple(
            RetrievedChunk(content=texts[index], document_name=names[index],
                           score=round(float(scores[index]), 4),
                           confident=bool(scores[index] >= confident)) for index in best))

    def _site(self, domain: str, emb: ActiveEmbeddingConfig) -> _Site | None:
        with self._lock:
            if domain not in self._due:
                self._due[domain] = 0
                try:
                    self._sites[domain] = _Site.load(self._path(domain))
                except (OSError, ValueError, KeyError):
                    pass  # never read before, or an unusable copy: it is read again below
            site = self._sites.get(domain)
            usable = site is not None and site.model_id == emb.model_id
            if domain not in self._reading and time.monotonic() >= self._due[domain]:
                self._reading.add(domain)
                threading.Thread(target=self._refresh, args=(domain, emb), daemon=True,
                                 name="site-reader").start()
            return site if usable else None

    def _path(self, domain: str) -> Path:
        if not re.fullmatch(r"[a-z0-9.-]+", domain):
            raise ValueError("invalid domain")
        return self._config.storage_dir / "sites" / f"{domain}.npz"

    def _refresh(self, domain: str, emb: ActiveEmbeddingConfig) -> None:
        started, site = time.monotonic(), None
        known = self._sites.get(domain)

        def publish(partial: _Site) -> None:
            with self._lock:
                self._sites[domain] = partial

        try:
            usable = known is not None and known.model_id == emb.model_id
            site = self._build(asyncio.run(self._read(domain)), emb, known, None if usable else publish)
            if site is None:
                logger.warning("Official site %s has no readable page", domain)
            else:
                site.save(self._path(domain))
                logger.info("Official site %s ready: %d passages in %.1fs", domain, len(site.texts),
                            time.monotonic() - started)
        except Exception as exc:
            logger.warning("Official site %s could not be read: %s", domain, type(exc).__name__)
        with self._lock:
            if site is not None:
                self._sites[domain] = site
            # A failed refresh keeps what was read before.
            self._due[domain] = time.monotonic() + (REFRESH_SECONDS if site else RETRY_SECONDS)
            self._reading.discard(domain)

    def _build(self, pages: list[tuple[str, str]], emb: ActiveEmbeddingConfig, known: _Site | None,
               publish: Callable[[_Site], None] | None = None) -> _Site | None:
        """Embed the pages. ``publish`` gets the site while that takes minutes, for a first start:
        a passage not embedded yet is found by its page's title, which takes seconds.
        """
        vectors = (dict(zip(known.texts, known.vectors))
                   if known is not None and known.model_id == emb.model_id else {})
        size = min(max_chars_for_context(emb.context_size), MAX_CHUNK_CHARS) - MAX_TITLE_CHARS - 1
        embedder = self._embedder.text_embedder(emb)
        seen: set[str] = set()
        found: list[tuple[str, str]] = []
        for title, text in pages:
            for chunk in split_document(text, meta={}, max_chars=size):
                if chunk.content in seen:
                    continue  # terms repeated under several pages
                seen.add(chunk.content)
                # The title says what a passage from the middle of a page is about.
                found.append((title, f"{title}\n{chunk.content}"))
        if not found:
            return None

        def embed(text: str) -> np.ndarray:
            vector = _unit(embedder.run(text=text)["embedding"])
            time.sleep(EMBED_PAUSE_SECONDS)
            return vector

        titles: dict[str, np.ndarray] = {}

        def site() -> _Site:
            return _Site(emb.model_id, [title for title, _ in found], [passage for _, passage in found],
                         np.stack([vectors[passage] if passage in vectors else titles[title]
                                   for title, passage in found]))

        missing = [passage for _, passage in found if passage not in vectors]
        if publish and missing:
            titles = {title: embed(title) for title in dict.fromkeys(title for title, _ in found)}
            publish(site())
        for count, passage in enumerate(missing, start=1):
            vectors[passage] = embed(passage)
            if publish and count % PUBLISH_EVERY == 0:
                publish(site())
        return site()


def _unit(vector: list[float]) -> np.ndarray:
    array = np.asarray(vector, dtype=np.float32)
    return array / max(float(np.linalg.norm(array)), 1e-12)
