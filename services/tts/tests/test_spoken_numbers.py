# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""How MagpieTTS's numbers are spelled in each conversation language."""
from __future__ import annotations

import re

import pytest

from nova_tts.spoken_numbers import spell_numbers

pytestmark = pytest.mark.speech

CASES = {
    "zh": {
        "2026 年 12 月 29 日，成長 35%。": "二零二六 年 十二 月 二十九 日，成長 百分之三十五。",
        "2026-12-29 上午 9:05": "二零二六年十二月二十九日 上午 九點零五分",
        "09:00-17:00": "九點整到十七點整",
        "NT$1,250 元": "一千兩百五十元",
        "US$3.5億": "三點五億美元",
        "24.0°C 到 27.5℃，最低 -3°C": "二十四度 到 二十七點五度，最低 負三度",
        "電話 02-2345-6789": "電話 零二, 二三四五, 六七八九",
        "3-5 個步驟": "三到五 個步驟",
        "RTX 4090、DDR5、2.5D": "RTX 四零九零、DDR 五、二點五D",
        "3 nm、819 GB/s": "三奈米、八百一十九GB每秒",
        "2 個，第 2 個，2 月，22 個，2,000 人": "兩 個，第 二 個，二 月，二十二 個，兩千 人",
        "20,002、102,030、12萬": "兩萬零二、十萬兩千零三十、十二萬",
        "100000000、10010": "一億、一萬零一十",
        "1/2、12/25": "二分之一、十二月二十五日",
        "０３、007": "零三、零零七",
    },
    "en": {
        "In 2026, revenue grew 35%.": "In twenty twenty-six, revenue grew thirty-five percent.",
        "2026-12-29 at 9:05": "December twenty-ninth, twenty twenty-six at nine oh five",
        "$1,250 or US$3.5 billion": "one thousand two hundred fifty dollars or three point five billion dollars",
        "low -3°C": "low minus three degrees Celsius",
        "3-5 steps, 1 km, 15 km": "three to five steps, one kilometer, fifteen kilometers",
        "H100, RTX 4090, DDR5": "H one hundred, RTX forty ninety, DDR five",
        "1st, 12th, 21st, 30th, the 1990s": "first, twelfth, twenty-first, thirtieth, the nineteen nineties",
        "1,234,567": "one million two hundred thirty-four thousand five hundred sixty-seven",
        "2020-2026": "twenty twenty to twenty twenty-six",
        "2005": "two thousand five",
    },
    "ko": {
        "2026년 12월 29일 35% 성장": "이천이십육년 십이월 이십구일 삼십오 퍼센트 성장",
        "3개, 20명, 3단계, 3개월, 6월, 10월": "세 개, 스무 명, 삼단계, 삼개월, 유월, 시월",
        "오전 9:05, 3시에, 3시간": "오전 아홉 시 오 분, 세 시에, 세 시간",
        "3~5개": "세 개에서 다섯 개",
        "₩1,250, 12,345원": "천이백오십 원, 만 이천삼백사십오원",
        "RTX 4090, 2.5D": "RTX 사공구공, 이점오 D",
        "-3°C": "마이너스 삼도",
    },
    # The Japanese front end reads digits; only the symbols need words.
    "ja": {
        "1.2 TB/s、24.0°C、-3°C": "1.2テラバイト毎秒、24度、マイナス3度",
        "$1,250、35%、3~5個": "1250ドル、35パーセント、3から5個",
        "9:05、2026-12-29": "9時5分、2026年12月29日",
        "HBM3EとRTX 4090": "HBM3EとRTX 4090",
    },
}


@pytest.mark.parametrize(("language", "text", "spoken"), [
    (language, text, spoken) for language, cases in CASES.items() for text, spoken in cases.items()])
def test_numbers_are_spelled_as_the_language_says_them(language, text, spoken):
    assert spell_numbers(text, language) == spoken


@pytest.mark.parametrize("language", ["zh", "en", "ko"])
@pytest.mark.parametrize("text", [
    "192.168.1.1", "v1.2.3", "16:9", "99:99", "2026-13-45", "A-1", "0", "00", "1.", "12345678901234567890",
    "3 / 0", "10,00", "1-2-3", "5°", "7²", "1e5", "#42", "٣", "²",
])
def test_no_digit_is_left_for_the_engine_to_drop(language, text):
    assert not re.search(r"[0-9]", spell_numbers(text, language))
