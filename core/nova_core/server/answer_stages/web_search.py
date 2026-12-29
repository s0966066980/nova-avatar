# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Stage: bounded web search before the answer (ADR 0024)."""

from __future__ import annotations

import asyncio
import re
from dataclasses import replace
from typing import Optional

from nova_contracts.llm import WebSearchPlanRequest, WebSearchRequest, WebSearchResult, WebSummaryRequest
from nova_contracts.locales import localized
from nova_core.server.answer_stages.context import AnswerInputs, Speak, StageContext
from nova_core.server.web_evidence import public_result
from nova_core.utils.logging import logger
from nova_llm.config_section import llm_settings

# An explicit request to look again always wins over a model's accidental reuse decision.
_REFRESH = re.compile(r'最新|重新|再查|重查|latest|refresh|search again|up.to.date', re.I)


def _venue(ctx: StageContext):
    """The role's public venue identity (name, description, official domains)."""
    return ctx.config.llm.venue_identity


def _official_domains(ctx: StageContext) -> tuple[str, ...]:
    """The profile's venue official domains: separate from, never merged with, ``allowed_domains``."""
    return tuple(_venue(ctx).official_domains)


def _venue_official_query(ctx: StageContext, topic: str) -> str:
    """Venue name plus the planner's public topic keywords; never the visitor's raw question."""
    return ' '.join(part for part in (_venue(ctx).name.strip(), str(topic or '').strip()) if part)


def _web_search_applies(ctx: StageContext, role_plan: Optional[dict]) -> bool:
    """Whether this turn goes through the web-search stage (enabled, and not answered as weather)."""
    policy = getattr(ctx.config, 'profile_web_search', {})
    return bool(policy.get('enabled')) and not (role_plan and role_plan.get('weather') is not None)


async def search(ctx: StageContext, inputs: AnswerInputs, question: str,
                 role_plan: Optional[dict]) -> Optional[AnswerInputs]:
    """Plan beside routing, search only after it; use the raw question, never attachment/RAG text.

    Returns the inputs with the search result, its selected evidence and any quote
    that answers the question by itself; ``None`` once the turn is no longer current.
    """
    policy = getattr(ctx.config, 'profile_web_search', {})
    if not _web_search_applies(ctx, role_plan):
        return inputs
    role = getattr(ctx.config, 'profile_id', '')
    previous = ctx.web_cache.previous(role, policy)
    rag_matched = bool(inputs.rag_result and inputs.rag_result.get('status') == 'matched')
    refresh = bool(_REFRESH.search(question))
    if rag_matched and not refresh and any(
            source.get('confident', True) for source in inputs.rag_result.get('sources') or [{}]):
        # Venue facts the knowledge base already holds need no web, and no planner call;
        # a weak match may be about something else, so it does not stop the search.
        return replace(inputs, path='rag_gated_skip')
    ctx.emit('state', state='search_planning')
    ctx.stage_start('web_search_plan')
    try:
        decision = (await ctx.llm.plan_web_search(WebSearchPlanRequest(
            settings=llm_settings(ctx.config), question=str(question),
            previous_queries=(previous['query'],) if previous else ()))).model_dump()
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning('Web search planning failed: %s', type(exc).__name__)
        decision = None
    ctx.stage_end('web_search_plan')
    if not ctx.is_current():
        return None
    if decision is not None and decision.get('venue'):
        # A venue question is answered from the knowledge base and never from the open
        # web. Only the official domains may be searched (without a match, or to check a
        # match on an explicit refresh); with none configured a match goes ahead as it
        # is and no match ends in the no-data reply.
        official = _official_domains(ctx)
        query = _venue_official_query(ctx, decision.get('query', ''))
        if not official or not query:
            return inputs if rag_matched else replace(inputs, path='venue_blocked')
        return await _search_official(ctx, inputs, question, query, official)
    if decision is not None and not decision['search']:
        return inputs
    await ctx.role_confirmed()
    ctx.emit('state', state='searching')
    ctx.stage_start('web_search')
    if decision is None:
        result = {'status': 'planning_failed', 'query': '', 'sources': [], 'reused': False}
    elif previous and decision['reuse'] and not refresh:
        result = {**previous, 'reused': True}
    else:
        result = (await ctx.llm.search_web(WebSearchRequest(
            query=decision['query'], allowed_domains=tuple(policy.get('allowed_domains', []))
        ))).model_dump(mode='json')
    ctx.stage_end('web_search')
    if not ctx.is_current():
        return None
    if not result.get('reused'):
        ctx.web_cache.put(role, policy, result)
    gathered = await _publish_and_select(ctx, question, result)
    if gathered is None:
        return None
    selection, quote = gathered
    if rag_matched:
        quote = None  # a quote must never stand in for what the knowledge base says
        if not result.get('sources') or (selection is not None and not selection.get('items')):
            return _knowledge_after_failed_web(inputs, result)
    return replace(inputs, web_result=result, web_selection=selection, web_quote=quote, path='web')


def _knowledge_after_failed_web(inputs: AnswerInputs, result: dict) -> AnswerInputs:
    """The web yielded nothing usable: answer from the knowledge base and say the web is unverified.

    An empty source list is the signal the reply stage reads.
    """
    return replace(inputs, web_result={**result, 'sources': []}, path='web_failed_fallback_rag')


async def _publish_and_select(ctx: StageContext, question: str, result: dict):
    """Show the search result, then organize its sources into evidence.

    Returns ``(selection, quote)``, or ``None`` once the turn is no longer current.
    """
    ctx.emit('web_search_result', **public_result(result))
    selection = quote = None
    if result.get('sources') and not ctx.attachments.selection:
        ctx.emit('state', state='summarizing')
        ctx.stage_start('web_synthesis')
        try:
            summary = await asyncio.wait_for(ctx.llm.summarize_web(WebSummaryRequest(
                settings=llm_settings(ctx.config), question=str(question),
                result=WebSearchResult.model_validate(result),
                locale=ctx.locale)), 4)
            selection = summary.selection.model_dump(mode='json')
            quote = summary.quote
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning('Web evidence selection failed: %s', type(exc).__name__)
            # Never fall back to reading unsorted pages after a failed selection.
            selection = {'mode': 'unavailable', 'items': []}
        ctx.stage_end('web_synthesis')
        if not ctx.is_current():
            return None
    return selection, quote


async def _search_official(ctx: StageContext, inputs: AnswerInputs, question: str, query: str,
                           official: tuple[str, ...]) -> Optional[AnswerInputs]:
    """Venue question: search the official domains only (no knowledge match, or a refresh of one).

    The domain list goes to the search request alone (never merged with the public
    ``allowed_domains``), which restricts both the engine query and page reads. The result is
    not cached, so it can never be reused by a public-data question. Anything unusable falls
    back to the knowledge base when it matched, else ends in the no-data reply of an
    unconfigured venue, never in an unrestricted search.
    """
    await ctx.role_confirmed()
    ctx.emit('state', state='searching')
    ctx.stage_start('web_search')
    result = (await ctx.llm.search_web(WebSearchRequest(
        query=query, allowed_domains=official))).model_dump(mode='json')
    ctx.stage_end('web_search')
    if not ctx.is_current():
        return None
    gathered = await _publish_and_select(ctx, question, result)
    if gathered is None:
        return None
    selection, quote = gathered
    rag_matched = bool(inputs.rag_result and inputs.rag_result.get('status') == 'matched')
    if not result.get('sources') or selection is None or not selection.get('items'):
        return _knowledge_after_failed_web(inputs, result) if rag_matched else replace(inputs, path='venue_blocked')
    if rag_matched:
        quote = None  # the knowledge base stays the authority over the official page
    return replace(inputs, web_result=result, web_selection=selection, web_quote=quote,
                   path='venue_official_web')


def _lookup_failed(rag_result: Optional[dict]) -> bool:
    """Whether knowledge retrieval itself failed (unavailable, timeout), as opposed to finding nothing."""
    status = (rag_result or {}).get('status')
    return status is not None and status not in ('matched', 'empty')


def fixed_reply(ctx: StageContext, inputs: AnswerInputs) -> Optional[str]:
    """The fixed text to say instead of generating an answer, or ``None`` to generate one.

    Covers a venue question with no data (or whose knowledge lookup failed), web evidence
    that could not be organized, a verified quote, and a failed search. A small model must
    not be trusted to avoid inventing facts in those cases, so these localized replies
    are authoritative.
    """
    if inputs.path == 'venue_blocked':
        if _lookup_failed(inputs.rag_result):
            return localized(
                ctx.locale, '目前暫時無法查詢這項資料，請稍後再試或洽詢現場人員。',
                'I cannot look this up right now. Please try again shortly or ask the on-site staff.',
                '現在この情報を確認できません。しばらくしてからお試しいただくか、会場スタッフにお尋ねください。',
                '지금은 이 정보를 확인할 수 없습니다. 잠시 후 다시 시도하시거나 현장 직원에게 문의해 주세요.')
        return localized(
            ctx.locale, '目前沒有這項資料，建議洽詢現場人員。',
            'I do not have this information on hand. Please ask the on-site staff.',
            'この情報は手元にありません。会場スタッフにお尋ねください。',
            '이 정보는 가지고 있지 않습니다. 현장 직원에게 문의해 주세요.')
    if inputs.path == 'web_failed_fallback_rag':
        return None
    if inputs.web_selection is not None and not inputs.web_selection.get('items'):
        return localized(
            ctx.locale, '已找到網頁來源，但目前未能整理出足以可靠回答這個問題的資料。',
            'I found web sources, but could not organize enough reliable evidence to answer this question.',
            'ウェブ上の情報は見つかりましたが、確実にお答えできるだけの内容をまとめられませんでした。',
            '웹 자료를 찾았지만 이 질문에 확실히 답할 만한 내용을 정리하지 못했습니다.')
    if inputs.web_quote is not None:
        return inputs.web_quote
    if inputs.web_result is not None and not inputs.web_result.get('sources'):
        return localized(
            ctx.locale, '目前未能取得可用的網路資料，最新資訊尚未查證，請稍後再試。',
            'I could not retrieve usable web sources, so the latest information '
            'has not been verified. Please try again later.',
            '利用できるウェブ情報を取得できず、最新情報を確認できていません。しばらくしてからお試しください。',
            '사용할 수 있는 웹 자료를 가져오지 못해 최신 정보를 확인하지 못했습니다. 잠시 후 다시 시도해 주세요.')
    return None


def _top_score(rag_result: Optional[dict]) -> Optional[float]:
    """The highest retrieval similarity among the sources, or ``None`` when none carries one."""
    scores = [source['score'] for source in (rag_result or {}).get('sources') or ()
              if isinstance(source, dict) and isinstance(source.get('score'), (int, float))]
    return max(scores) if scores else None


def _log_turn_path(inputs: AnswerInputs, path: Optional[str]) -> None:
    """One line per prepared answer: retrieval status, top score and path. Never the question or any content.

    shortcut: an answer prepared beside routing and then discarded by a handoff is logged too;
    record the path with the turn metrics once the counts have to be exact.
    """
    logger.info('Turn answer path: rag_status=%s top_score=%s path=%s',
                (inputs.rag_result or {}).get('status'), _top_score(inputs.rag_result), path or 'none')


async def web_search_stage(ctx: StageContext, inputs: AnswerInputs, question: str,
                           role_plan: Optional[dict]) -> "AnswerInputs | Speak | None":
    found = await search(ctx, inputs, question, role_plan)
    if found is None:
        return None
    reply = fixed_reply(ctx, found)
    if _web_search_applies(ctx, role_plan):
        # A fixed reply replaces the answer, except where the path already says why.
        replaced = reply is not None and found.path in (None, 'web')
        _log_turn_path(found, 'fixed_reply' if replaced else found.path)
    return Speak(reply) if reply is not None else found

