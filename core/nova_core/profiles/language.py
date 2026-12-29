# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Conversation-language copies of fixed replies, never topic routing."""

from nova_contracts.locales import localized

# Spoken when the reply circuit breaker is open and the LLM is not called.
CIRCUIT_OPEN_REPLY = '我現在暫時無法回答，請稍後再試。'

# English, Japanese and Korean wording of each fixed reply.
_TRANSLATIONS = {
    '目前角色正在轉場，請稍候': (
        'The avatar is transitioning. Please wait.',
        'キャラクターを切り替えています。少々お待ちください。',
        '캐릭터를 전환하고 있습니다. 잠시만 기다려 주세요.'),
    '目前無法確認問題的接手方式，請再說一次您的問題。': (
        'I could not determine which role should help. Please ask your question again.',
        '担当を確認できませんでした。もう一度ご質問をお願いします。',
        '담당자를 확인하지 못했습니다. 질문을 다시 말씀해 주세요.'),
    '請問您想先詢問哪個主題？': (
        'Which topic would you like to ask about?',
        'どの話題からお聞きになりますか？',
        '어떤 주제부터 물어보시겠어요?'),
    '請問您想查詢哪個縣市的天氣？': (
        'Which city or county would you like the weather for?',
        'どの県や市の天気をお調べしますか？',
        '어느 현이나 시의 날씨를 알려 드릴까요?'),
    '請問您想查詢臺灣哪個縣市及鄉鎮？': (
        'Which city or county and district in Taiwan would you like to ask about?',
        '台湾のどの県・市と地区についてお調べしますか？',
        '대만의 어느 현·시와 지역을 알아볼까요?'),
    '請問您想查詢哪個縣市及鄉鎮的天氣？': (
        'Which city or county and district would you like the weather for?',
        'どの県・市と地区の天気をお調べしますか？',
        '어느 현·시와 지역의 날씨를 알려 드릴까요?'),
    '目前提供未來七天的天氣預報，請指定這個範圍內的日期。': (
        'Forecasts are available for the next seven days. Please choose a date within that range.',
        '天気予報は今後七日間です。その範囲の日付をお知らせください。',
        '앞으로 칠 일간의 예보를 제공합니다. 그 안의 날짜를 말씀해 주세요.'),
    '目前暫時無法取得所問的最新天氣資料，請稍後再試。': (
        'The latest weather data is temporarily unavailable. Please try again later.',
        '最新の天気情報を取得できません。しばらくしてからお試しください。',
        '최신 날씨 정보를 가져올 수 없습니다. 잠시 후 다시 시도해 주세요.'),
    CIRCUIT_OPEN_REPLY: (
        'I cannot answer right now. Please try again in a moment.',
        '現在お答えできません。少し待ってからもう一度お試しください。',
        '지금은 답변할 수 없습니다. 잠시 후 다시 시도해 주세요.'),
}


def fixed_text(text, locale):
    return localized(locale, text, *_TRANSLATIONS.get(text, (text,) * 3))

