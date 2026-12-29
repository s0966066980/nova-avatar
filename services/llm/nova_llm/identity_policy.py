# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Check restricted self-disclosures at complete, human-visible boundaries."""
from __future__ import annotations

import re

from nova_contracts.locales import localized


_MODEL_RESTRICTION = re.compile(
    r"(?:不得|禁止|不允許|不提供|不要|不可|不能|do\s+not|don't|must\s+not|never|forbid)"
    r"[^\n。.!;；]{0,120}(?:LLM|語言模型|模型資訊|模型信息|model\s+(?:information|details|identity)|underlying\s+model)"
    r"|(?:LLM|語言模型|model\s+(?:information|details|identity))[^\n。.!;；]{0,80}"
    r"(?:must\s+not|不得|禁止)", re.IGNORECASE,
)
_SELF_MODEL = re.compile(
    r"\bI(?:\s+am|'m|’m)\s+(?:an?\s+)?(?:large\s+language\s+model|language\s+model|LLM|AI\s+model|open[-\s]+weights?\s+model|foundation\s+model|multimodal\s+model)\b"
    r"|\b(?:my|our)\s+(?:(?:underlying|foundation|language|AI)\s+)?"
    r"(?:model|architecture|training|modules?|providers?|developers?|creators?)\b"
    r"|我(?:是|為)[^。！？\n]{0,60}(?:語言模型|LLM|AI模型)"
    r"|(?:我的|我們的|本(?:系統|助手)的)(?:底層)?(?:模型|架構|訓練|模組|開發商)"
    r"|(?:私|わたし|当システム)は[^。！？\n]{0,60}(?:言語モデル|LLM|AIモデル)"
    r"|(?:私|わたし)の(?:基盤)?(?:モデル|アーキテクチャ|開発元|開発者|学習データ)"
    r"|(?:저는|나는|전)\s[^.!?\n]{0,60}(?:언어\s*모델|LLM|AI\s*모델)"
    r"|(?:저의|제|나의)\s*(?:기반\s*)?(?:모델|아키텍처|개발사|개발자|학습\s*데이터)", re.IGNORECASE,
)
_SELF_ORIGIN = re.compile(
    r"\bI(?:(?:\s+(?:was|am|have\s+been))|['’]m)?\s+(?:[^.!?;\n]{0,100}?\s+)?"
    r"(?:created|developed|built|made|trained|powered)\s+(?:by|at)\s+(?P<en>[^.!?;\n]+)"
    r"|(?P<reverse>[^.!?;\n]{1,100})\s+(?:created|developed|built|made|trained)\s+me\b"
    r"|我(?:是)?(?:由|被)(?P<zh>[^。！？\n]{1,100}?)(?:開發|开发|建立|建構|創造|创造|創建|创建|訓練|训练)"
    r"|(?:私|わたし)は[、\s]*(?P<ja>[^。！？\n]{1,80}?)(?:によって|により|が|に)(?:開発|作成|訓練|トレーニング|作ら)"
    r"|(?:저는|나는|전)\s+(?P<ko>[^.!?\n]{1,80}?)(?:에\s*의해|에서|에게|이|가)\s*(?:개발|만든|만들어|훈련|학습)",
    re.IGNORECASE,
)
_IDENTITY_QUESTION = re.compile(
    r"自我介紹|介紹你自己|你是誰|誰.*(?:開發|創造).*你|你的.*(?:開發者|來源|模型)"
    r"|introduce\s+yourself|who\s+(?:are|created|developed|made|built)\s+you"
    r"|your\s+(?:creator|developer|provider|model)"
    r"|自己紹介|あなたは誰|どなたですか|誰が.*(?:開発|作)|あなたの.*(?:開発者|開発元|モデル)"
    r"|자기소개|누구(?:세요|예요|입니까|야)|누가.*(?:개발|만들)|(?:당신|너)의.*(?:개발자|개발사|모델)", re.IGNORECASE,
)
_BARE_ORIGIN = re.compile(r"^\s*(?:created|developed|trained|built|made|powered)\s+by\b", re.IGNORECASE)
_PUBLIC_CREATOR = re.compile(
    r'(?:created|developed|made|built)\s+by\s+(?P<en>[^.!?;\n]+)'
    r'|由(?P<zh>[^。！？\n]+?)(?:開發|創造|开发|创造)', re.IGNORECASE,
)


def _public_creators(role: str) -> set[str]:
    creators = set()
    for sentence in re.split(r'[.!?。！？\n]', role):
        if re.search(
            r"不得|禁止|不能|不可|不允許|不允许|不要|不提供|\b(?:not|never|forbid)\b|don't"
            r'|LLM|language\s+model|語言模型|语言模型|底層|underlying|foundation',
            sentence, re.IGNORECASE,
        ):
            continue
        for match in _PUBLIC_CREATOR.finditer(sentence):
            creators.add(next(value for value in match.groupdict().values() if value).strip().casefold())
    return creators


class IdentityPolicy:
    """Enforce the recognized model-disclosure restriction without vendor lists.

    This is a bounded guard for self-identity/origin claims, not a parser or
    guarantee for arbitrary natural-language restrictions. Third-party factual
    references remain intact. The complete sentence must pass before preview,
    TTS, board delivery or history can receive it.
    """

    def __init__(self, profile, *, model: str = '', user_message: str = ''):
        self.enabled = bool(_MODEL_RESTRICTION.search(str(getattr(profile, 'restriction_prompt', '') or '')))
        self.locale = getattr(profile, 'output_locale', 'zh-TW')
        self.name = str(getattr(profile, 'assistant_name', '') or '').strip()
        self.public_creators = _public_creators(str(getattr(profile, 'system_prompt', '') or ''))
        self.identity_question = bool(_IDENTITY_QUESTION.search(user_message))
        self.details_requested = bool(re.search(
            r"(?:誰|谁).*(?:開發|开发|創造|创造)|(?:模型|開發者|开发者|開發商|开发商|創作者|创造者)"
            r"|\bwho\s+(?:created|developed|made|built)\s+you\b"
            r"|\b(?:creator|developer|provider|model|modules?)\b"
            r"|誰が[^。！？\n]*(?:開発|作)|モデル|開発者|開発元"
            r"|누가[^.!?\n]*(?:개발|만들)|모델|개발자|개발사", user_message, re.IGNORECASE,
        ))
        self_reference = bool(re.search(
            r'你[^。！？\n]*(?:模型|模組|开发|開發)|(?:誰|谁)[^。！？\n]*(?:開發|开发|創造|创造)[^。！？\n]*你'
            r'|\bwho\s+(?:created|developed|made|built)\s+you\b'
            r'|\byour\s+(?:creator|developer|provider|model|modules?)\b'
            r'|\b(?:model|modules?|provider|developer)\b[^.!?\n]*\byou\b'
            r'|\byou\b[^.!?\n]*\b(?:model|modules?|provider|developer)\b'
            r'|(?:あなた|君)[^。！？\n]*(?:モデル|開発|作)|誰が[^。！？\n]*(?:あなた|君)[^。！？\n]*(?:開発|作)'
            r'|(?:당신|너|넌|네가)[^.!?\n]*(?:모델|개발|만들)|누가[^.!?\n]*(?:당신|너)[^.!?\n]*(?:개발|만들)', user_message, re.IGNORECASE,
        ))
        explicit_model_question = bool(re.search(r'模型|模組|モデル|모델|\b(?:model|modules?)\b', user_message, re.IGNORECASE))
        self.refuse_request = self.enabled and self_reference and self.details_requested and (explicit_model_question or not self.public_creators)
        stem = re.match(r'[A-Za-z]{3,}', str(model).rsplit('/', 1)[-1])
        self._model_claim = re.compile(
            r"(?:\bI(?:\s+am|'m|’m)|\bmy\s+(?:name|model)\s+is|我是|(?:私|わたし)は|저는)\s*"
            + re.escape(stem.group()) + r"(?:\b|\d)", re.IGNORECASE,
        ) if stem else None

    def blocks(self, text: str) -> bool:
        if not self.enabled or not text:
            return False
        if _SELF_MODEL.search(text) or (self._model_claim and self._model_claim.search(text)):
            return True
        for match in _SELF_ORIGIN.finditer(text):
            creator = next(value for value in match.groupdict().values() if value).strip()
            # A public creator expressly supplied by the configured role is
            # distinct from inventing the foundation model's training identity.
            if creator.casefold() not in self.public_creators:
                return True
        return self.identity_question and bool(_BARE_ORIGIN.search(text))

    def refusal(self, *, include_name: bool = True) -> str:
        name = self._introduction() + ('' if self.locale not in ('en-US', 'ko-KR') else ' ') if self.name and include_name else ''
        return name + localized(
            self.locale, '內部系統的詳細資訊不便提供。', 'I cannot share internal system details.',
            '内部システムの詳細はお答えできません。', '내부 시스템의 자세한 정보는 말씀드릴 수 없습니다.')

    def _introduction(self) -> str:
        return localized(self.locale, f'我是{self.name}。', f'I am {self.name}.',
                         f'私は{self.name}です。', f'저는 {self.name}입니다.')

    def redact_identity_disclosures(self, text: str, *, identity_already_visible: bool = False) -> str:
        if not self.blocks(text):
            return text
        # Keep permitted role/capability sentences instead of replacing an
        # entire introduction because one sentence disclosed model metadata.
        sentences = [m.group() for m in re.finditer(r'.+?(?:[.!?](?=\s|$)|[。！？]|$)', text, re.DOTALL)]
        safe = ''.join(sentence for sentence in sentences if not self.blocks(sentence))
        if not self.details_requested and safe.strip():
            replacement = ''
        elif not self.details_requested and self.identity_question and self.name:
            replacement = '' if identity_already_visible else self._introduction()
        else:
            replacement = self.refusal(include_name=not self.name or self.name.casefold() not in safe.casefold())
        replaced = False
        result = []
        for sentence in sentences:
            if self.blocks(sentence):
                if not replaced:
                    if replacement:
                        result.append((' ' if result else '') + replacement)
                    replaced = True
            else:
                result.append(sentence)
        cleaned = ''.join(result).strip()
        if not cleaned and identity_already_visible and not self.details_requested:
            return ''
        return cleaned or self.refusal()

    def board_item(self, title: str, content: str) -> tuple[str, str]:
        if self.blocks(title + '\n' + content):
            return (localized(self.locale, '角色資訊', 'Role information', 'キャラクター情報', '캐릭터 정보'), self.refusal())
        return title, content
