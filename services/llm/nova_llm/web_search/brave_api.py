# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0
"""The licensed search provider: the Brave Search API with the operator's own subscription key.

Unlike the keyless DDGS path (development and research only), this path calls a documented
API under a paid plan. The key is read on every search from the server side only and never
appears in an exception, a log line or a result.
"""
import json
import os
import re
from urllib import error, parse, request

from nova_core.utils.paths import CONFIG_DIR
from nova_llm.web_search.ddgs_adapter import SearchUnavailable

ENGINE = 'brave_api'
ENDPOINT = 'https://api.search.brave.com/res/v1/web/search'
KEY_NAMES = ('NOVA_BRAVE_API_KEY', 'BRAVE_API_KEY')
MAX_QUERY_CHARS = 400  # The API refuses longer queries.
MAX_RESPONSE_BYTES = 1_000_000


def brave_key():
    """The subscription key from the environment or the Git-ignored `config/brave.env`."""
    for name in KEY_NAMES:
        value = os.getenv(name, '').strip()
        if value:
            return value
    path = CONFIG_DIR / 'brave.env'
    if path.is_symlink():
        return ''
    try:
        for line in path.read_text('utf-8').splitlines():
            name, _, content = line.partition('=')
            if name.strip() in KEY_NAMES:
                return content.strip().strip('"\'')
    except OSError:
        pass
    return ''


def search(query, timeout, key=None):
    """Up to five hits shaped like the DDGS ones (`href`, `title`, `body`).

    Raises `SearchUnavailable` with a safe reason: `no_key`, `unauthorized`, `rate_limited`
    or `request_failed`.
    """
    key = brave_key() if key is None else key
    if not key:
        raise SearchUnavailable('no_key')
    url = ENDPOINT + '?' + parse.urlencode({
        'q': query[:MAX_QUERY_CHARS], 'count': 5, 'safesearch': 'moderate', 'text_decorations': 'false'})
    # The URL is the fixed https ENDPOINT plus an encoded query string.
    call = request.Request(url, headers={  # noqa: S310
        'Accept': 'application/json', 'X-Subscription-Token': key, 'User-Agent': 'NovaAvatar/1.0'})
    try:
        with request.urlopen(call, timeout=max(.1, timeout)) as response:  # noqa: S310
            payload = json.loads(response.read(MAX_RESPONSE_BYTES))
    except error.HTTPError as exc:
        if exc.code in (401, 403):
            raise SearchUnavailable('unauthorized') from None
        if exc.code == 429:
            raise SearchUnavailable('rate_limited') from None
        raise SearchUnavailable('request_failed') from None
    except (error.URLError, OSError, ValueError):
        raise SearchUnavailable('request_failed') from None
    results = ((payload.get('web') or {}).get('results') or []) if isinstance(payload, dict) else []
    hits = []
    for item in results[:5]:
        if isinstance(item, dict):
            hits.append({'href': item.get('url', ''), 'title': item.get('title', ''),
                         'body': re.sub(r'<[^>]+>', '', str(item.get('description') or ''))})
    return hits
