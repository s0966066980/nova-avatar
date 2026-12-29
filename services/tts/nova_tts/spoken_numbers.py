# Copyright (c) 2026 HongXian0903
# SPDX-License-Identifier: Apache-2.0

"""Spell digits out for an engine that skips them, just before synthesis.

MagpieTTS drops Arabic numerals in Chinese, English and Korean, so ``spell_numbers``
leaves no digit in those. Its Japanese front end reads digits itself but drops the
symbols around them (``°C``, ``km/h``, ``$``), so there only the symbols are written out.
"""
from __future__ import annotations

import re
from collections.abc import Callable

_NUMBER = r"\d+(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?"
_CURRENCIES = {"NT$": "TWD", "US$": "USD", "$": "USD", "€": "EUR", "¥": "JPY", "₩": "KRW"}

# Unit symbol -> (Chinese, English singular, English plural, Korean, Japanese).
_UNITS = {
    "km/h": ("公里每小時", "kilometer per hour", "kilometers per hour", "킬로미터 매 시", "キロメートル毎時"),
    "m/s": ("公尺每秒", "meter per second", "meters per second", "미터 매 초", "メートル毎秒"),
    "GB/s": ("GB每秒", "gigabyte per second", "gigabytes per second", "기가바이트 매 초", "ギガバイト毎秒"),
    "TB/s": ("TB每秒", "terabyte per second", "terabytes per second", "테라바이트 매 초", "テラバイト毎秒"),
    "Gbps": ("Gbps", "gigabit per second", "gigabits per second", "기가비트 매 초", "ギガビット毎秒"),
    "Mbps": ("Mbps", "megabit per second", "megabits per second", "메가비트 매 초", "メガビット毎秒"),
    "m²": ("平方公尺", "square meter", "square meters", "제곱미터", "平方メートル"),
    "km": ("公里", "kilometer", "kilometers", "킬로미터", "キロメートル"),
    "cm": ("公分", "centimeter", "centimeters", "센티미터", "センチメートル"),
    "mm": ("毫米", "millimeter", "millimeters", "밀리미터", "ミリメートル"),
    "µm": ("微米", "micrometer", "micrometers", "마이크로미터", "マイクロメートル"),
    "μm": ("微米", "micrometer", "micrometers", "마이크로미터", "マイクロメートル"),
    "um": ("微米", "micrometer", "micrometers", "마이크로미터", "マイクロメートル"),
    "nm": ("奈米", "nanometer", "nanometers", "나노미터", "ナノメートル"),
    "m": ("公尺", "meter", "meters", "미터", "メートル"),
    "kg": ("公斤", "kilogram", "kilograms", "킬로그램", "キログラム"),
    "mg": ("毫克", "milligram", "milligrams", "밀리그램", "ミリグラム"),
    "g": ("公克", "gram", "grams", "그램", "グラム"),
    "ml": ("毫升", "milliliter", "milliliters", "밀리리터", "ミリリットル"),
    "mL": ("毫升", "milliliter", "milliliters", "밀리리터", "ミリリットル"),
    "L": ("公升", "liter", "liters", "리터", "リットル"),
    "ms": ("毫秒", "millisecond", "milliseconds", "밀리초", "ミリ秒"),
    "GB": ("GB", "gigabyte", "gigabytes", "기가바이트", "ギガバイト"),
    "TB": ("TB", "terabyte", "terabytes", "테라바이트", "テラバイト"),
    "MB": ("MB", "megabyte", "megabytes", "메가바이트", "メガバイト"),
    "GHz": ("GHz", "gigahertz", "gigahertz", "기가헤르츠", "ギガヘルツ"),
    "MHz": ("MHz", "megahertz", "megahertz", "메가헤르츠", "メガヘルツ"),
    "Hz": ("赫茲", "hertz", "hertz", "헤르츠", "ヘルツ"),
    "kWh": ("度電", "kilowatt hour", "kilowatt hours", "킬로와트시", "キロワット時"),
    "kW": ("千瓦", "kilowatt", "kilowatts", "킬로와트", "キロワット"),
    "MW": ("百萬瓦", "megawatt", "megawatts", "메가와트", "メガワット"),
    "W": ("瓦", "watt", "watts", "와트", "ワット"),
    "V": ("伏特", "volt", "volts", "볼트", "ボルト"),
    "hPa": ("百帕", "hectopascal", "hectopascals", "헥토파스칼", "ヘクトパスカル"),
}


def _groups(value: int) -> list[int]:
    """``value`` in groups of four digits, the lowest first (the East Asian way)."""
    groups = []
    while value:
        value, group = divmod(value, 10000)
        groups.append(group)
    return groups


class _Chinese:
    DIGITS = "零一二三四五六七八九"
    point, minus, to, percent = "點", "負", "到", "百分之{0}"
    celsius, fahrenheit = "{0}度", "華氏{0}度"
    money = {"TWD": "{0}元", "USD": "{0}美元", "EUR": "{0}歐元", "JPY": "{0}日圓", "KRW": "{0}韓元"}
    # Two of something is 兩, but 第二個, 二月 and 二奈米.
    _TWO = re.compile(r"(?<!第)(?<!第 )(?<![\d.,:/\-–~～])2(?=\s*(?:小時|分鐘|公[里尺斤升分]|"
                      r"[個位台臺種次天年點倍層片家項張條週周步部件間支座組場隻顆份輛句頁段批萬億]))(?!\s*年級)")

    @staticmethod
    def unit(value: str, names) -> str:
        return value + names[0]

    def before(self, text: str) -> str:
        text = re.sub(r"(\d{4})(?=\s*年)", lambda m: self.digits(m[1]), text)
        return self._TWO.sub("兩", text)

    def digits(self, text: str) -> str:
        return "".join(self.DIGITS[int(char)] for char in text)

    def cardinal(self, value: int) -> str:
        if value == 0:
            return "零"
        groups, parts = _groups(value), []
        for index in range(len(groups) - 1, -1, -1):
            group = groups[index]
            if not group:
                continue
            higher = index < len(groups) - 1
            spoken = self._group(group)
            if group == 2 and index:
                spoken = "兩"
            if higher and group < 1000:
                spoken = "零" + spoken
            parts.append(spoken + ("", "萬", "億", "兆", "京")[index])
        spoken = "".join(parts)
        return spoken[1:] if spoken.startswith("一十") else spoken

    def _group(self, value: int) -> str:
        spoken, gap = "", False
        for scale, name in ((1000, "千"), (100, "百"), (10, "十"), (1, "")):
            digit, value = divmod(value, scale)
            if digit:
                spoken += ("零" if gap and spoken else "") + (
                    "兩" if digit == 2 and scale >= 100 else self.DIGITS[digit]) + name
            gap = not digit
        return spoken

    def year(self, value: str) -> str:
        return self.digits(value)

    def date(self, year: str, month: int, day: int) -> str:
        return (f"{self.digits(year)}年" if year else "") + f"{self.cardinal(month)}月{self.cardinal(day)}日"

    def time(self, hour: int, minute: int) -> str:
        spoken = ("兩" if hour == 2 else self.cardinal(hour)) + "點"
        return spoken + (("零" if minute < 10 else "") + self.cardinal(minute) + "分" if minute else "整")

    def fraction(self, top: int, bottom: int) -> str:
        return f"{self.cardinal(bottom)}分之{self.cardinal(top)}"

    def model(self, value: str) -> str:
        return self.cardinal(int(value)) if len(value) < 3 and value[0] != "0" else self.digits(value)


class _Korean:
    DIGITS = "영일이삼사오육칠팔구"
    point, minus, to, percent = "점", "마이너스 ", "에서 ", "{0} 퍼센트"
    celsius, fahrenheit = "{0}도", "화씨 {0}도"
    money = {"TWD": "{0} 대만달러", "USD": "{0} 달러", "EUR": "{0} 유로", "JPY": "{0} 엔", "KRW": "{0} 원"}
    # Counters that take native numbers: 세 개, 스무 명.
    _COUNTER = (r"\s*(?:개(?!월)|명|살|번(?!호)|가지|마리|잔|권|장|시간|사람|곳|"
                r"군데|배|대(?![가-힣])|시(?![가-힣])|시(?=에|부터|까지|쯤|경|이|입))")
    _COUNTED = re.compile(rf"(?<![\d.,:/\-–~])(\d{{1,2}})(?={_COUNTER})")
    _COUNTED_RANGE = re.compile(rf"(?<![\d.,:/\-–~])(\d{{1,2}})\s*[-–~～]\s*(?=\d{{1,2}}({_COUNTER}))")
    _ONES = ("", "한", "두", "세", "네", "다섯", "여섯", "일곱", "여덟", "아홉")
    _TENS = ("", "열", "스물", "서른", "마흔", "쉰", "예순", "일흔", "여든", "아흔")

    @staticmethod
    def unit(value: str, names) -> str:
        return f"{value} {names[3]}"

    def before(self, text: str) -> str:
        text = self._COUNTED_RANGE.sub(r"\1\2에서 ", text)
        # 유월 and 시월 are the irregular months.
        text = re.sub(r"(?<!\d)0?6월", "유월", text)
        text = re.sub(r"(?<!\d)10월", "시월", text)
        return self._COUNTED.sub(lambda m: self._native(int(m[1])) + ("" if text[m.end():m.end() + 1] == " " else " "),
                                 text)

    def _native(self, value: int) -> str:
        if value == 0:
            return "영"
        if value == 20:
            return "스무"
        return self._TENS[value // 10] + self._ONES[value % 10]

    def digits(self, text: str) -> str:
        return "".join("공" if char == "0" else self.DIGITS[int(char)] for char in text)

    def decimals(self, text: str) -> str:
        return "".join(self.DIGITS[int(char)] for char in text)

    def cardinal(self, value: int) -> str:
        if value == 0:
            return "영"
        parts = []
        for index, group in reversed(list(enumerate(_groups(value)))):
            if group:
                spoken = "" if group == 1 and index == 1 else self._group(group)
                parts.append(spoken + ("", "만", "억", "조", "경")[index])
        return " ".join(parts)

    def _group(self, value: int) -> str:
        spoken = ""
        for scale, name in ((1000, "천"), (100, "백"), (10, "십"), (1, "")):
            digit, value = divmod(value, scale)
            if digit:
                spoken += ("" if digit == 1 and name else self.DIGITS[digit]) + name
        return spoken

    def year(self, value: str) -> str:
        return self.cardinal(int(value))

    def date(self, year: str, month: int, day: int) -> str:
        spoken_month = {6: "유", 10: "시"}.get(month) or self.cardinal(month)
        return (f"{self.cardinal(int(year))}년 " if year else "") + f"{spoken_month}월 {self.cardinal(day)}일"

    def time(self, hour: int, minute: int) -> str:
        spoken = (self._native(hour) if 0 < hour <= 12 else self.cardinal(hour)) + " 시"
        return spoken + (f" {self.cardinal(minute)} 분" if minute else "")

    def fraction(self, top: int, bottom: int) -> str:
        return f"{self.cardinal(bottom)}분의 {self.cardinal(top)}"

    def model(self, value: str) -> str:
        return self.cardinal(int(value)) if len(value) < 3 and value[0] != "0" else self.digits(value)


class _Japanese:
    point, minus, to, percent = ".", "マイナス", "から", "{0}パーセント"
    celsius, fahrenheit = "{0}度", "華氏{0}度"
    money = {"TWD": "{0}台湾ドル", "USD": "{0}ドル", "EUR": "{0}ユーロ", "JPY": "{0}円", "KRW": "{0}ウォン"}

    @staticmethod
    def unit(value: str, names) -> str:
        return value + names[4]

    @staticmethod
    def before(text: str) -> str:
        return text

    @staticmethod
    def digits(text: str) -> str:
        return text

    cardinal = staticmethod(str)
    year = model = digits

    @staticmethod
    def date(year: str, month: int, day: int) -> str:
        return (f"{year}年" if year else "") + f"{month}月{day}日"

    @staticmethod
    def time(hour: int, minute: int) -> str:
        return f"{hour}時" + (f"{minute}分" if minute else "")

    @staticmethod
    def fraction(top: int, bottom: int) -> str:
        return f"{bottom}分の{top}"


class _English:
    _SMALL = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
              "fifteen sixteen seventeen eighteen nineteen").split()
    _TENS = "zero ten twenty thirty forty fifty sixty seventy eighty ninety".split()
    _MONTHS = ("January February March April May June July August September October November "
               "December").split()
    _ORDINALS = {"one": "first", "two": "second", "three": "third", "five": "fifth", "eight": "eighth",
                 "nine": "ninth", "twelve": "twelfth"}
    point, minus, to, percent = " point ", "minus ", " to ", "{0} percent"
    celsius, fahrenheit = "{0} degrees Celsius", "{0} degrees Fahrenheit"
    money = {"TWD": "{0} New Taiwan dollars", "USD": "{0} dollars", "EUR": "{0} euros", "JPY": "{0} yen",
             "KRW": "{0} won"}

    @staticmethod
    def unit(value: str, names) -> str:
        return f"{value} {names[1] if value == 'one' else names[2]}"

    def before(self, text: str) -> str:
        text = re.sub(r"\b(\d+)(?:st|nd|rd|th)\b", lambda m: self.ordinal(int(m[1])), text)
        text = re.sub(r"\b(\d{3}0)s\b", lambda m: re.sub("y$", "ie", self.year(m[1])) + "s", text)
        # A bare four-digit number is said in pairs: twenty twenty-six, forty ninety.
        return re.sub(r"(?<![\d.,$€¥₩:/-])\b([1-9]\d{3})\b(?![.,:/-]?\d|\s*%)", lambda m: self.year(m[1]), text)

    def digits(self, text: str) -> str:
        return " ".join(self._SMALL[int(char)] for char in text)

    def cardinal(self, value: int) -> str:
        if value < 20:
            return self._SMALL[value]
        if value < 100:
            tens, ones = divmod(value, 10)
            return self._TENS[tens] + (f"-{self._SMALL[ones]}" if ones else "")
        for scale, name in ((10**12, "trillion"), (10**9, "billion"), (10**6, "million"), (1000, "thousand"),
                            (100, "hundred")):
            if value >= scale:
                high, low = divmod(value, scale)
                return f"{self.cardinal(high)} {name}" + (f" {self.cardinal(low)}" if low else "")
        raise AssertionError(value)

    def ordinal(self, value: int) -> str:
        head, last = re.fullmatch(r"(.*?)([a-z]+)", self.cardinal(value)).groups()
        return head + (self._ORDINALS.get(last) or re.sub("y$", "ie", last) + "th")

    def year(self, value: str) -> str:
        high, low = divmod(int(value), 100)
        if high % 10 == 0 and low < 10:
            return self.cardinal(int(value))
        if low == 0:
            return f"{self.cardinal(high)} hundred"
        return f"{self.cardinal(high)} " + ("oh " if low < 10 else "") + self.cardinal(low)

    def date(self, year: str, month: int, day: int) -> str:
        return f"{self._MONTHS[month - 1]} {self.ordinal(day)}" + (f", {self.year(year)}" if year else "")

    def time(self, hour: int, minute: int) -> str:
        if not minute:
            return self.cardinal(hour) + (" o'clock" if 0 < hour <= 12 else " hundred hours")
        return f"{self.cardinal(hour)} " + ("oh " if minute < 10 else "") + self.cardinal(minute)

    def fraction(self, top: int, bottom: int) -> str:
        return f"{self.cardinal(top)} over {self.cardinal(bottom)}"

    def model(self, value: str) -> str:
        if value[0] == "0" or len(value) > 4:
            return self.digits(value)
        return self.year(value) if len(value) == 4 else self.cardinal(int(value))


_LANGUAGES = {"zh": _Chinese(), "en": _English(), "ko": _Korean(), "ja": _Japanese()}
_UNIT = "|".join(re.escape(unit) for unit in sorted(_UNITS, key=len, reverse=True))
_SIGN = r"(?<![\w.%°℃)\]])[-−]"


def _number(language, text: str) -> str:
    """A plain number, with thousands separators or decimals."""
    whole, _, decimals = text.replace(",", "").partition(".")
    if len(whole) > 16 or (len(whole) > 1 and whole[0] == "0"):
        spoken = language.digits(whole)
    else:
        spoken = language.cardinal(int(whole))
    if decimals:
        spoken += language.point + getattr(language, "decimals", language.digits)(decimals)
    return spoken


def _is_date(month: str, day: str) -> bool:
    return 1 <= int(month) <= 12 and 1 <= int(day) <= 31


def spell_numbers(text: str, language: str) -> str:
    """``text`` with its numbers written the way ``language`` (zh, en, ja, ko) says them."""
    speaker = _LANGUAGES[language]
    text = text.translate({0xFF10 + digit: str(digit) for digit in range(10)})
    if not re.search(r"\d", text):
        return text

    def number(value: str) -> str:
        return _number(speaker, value)

    def signed(match: re.Match, value: str) -> str:
        return (speaker.minus if match["sign"] else "") + value

    def date(match: re.Match) -> str:
        if not _is_date(match["month"], match["day"]):
            return match[0]
        return speaker.date(match["year"], int(match["month"]), int(match["day"]))

    def slash(match: re.Match) -> str:
        top, bottom = match[1], match[2]
        # 12/25 is a day; 1/2 and 24/7 are not.
        if _is_date(top, bottom) and int(bottom) > 12:
            return speaker.date("", int(top), int(bottom))
        return speaker.fraction(int(top), int(bottom))

    def clock(match: re.Match) -> str:
        hour, minute = int(match[1]), int(match[2])
        return speaker.time(hour, minute) if hour < 25 and minute < 60 else match[0]

    def temperature(match: re.Match) -> str:
        value = number(re.sub(r"\.0+$", "", match["value"]))
        scale = speaker.fahrenheit if match["scale"] in ("°F", "℉") else speaker.celsius
        return scale.format(signed(match, value))

    def money(match: re.Match) -> str:
        spoken = speaker.money[_CURRENCIES[match[1]]]
        scale = match[3] or ""
        return spoken.format(number(match[2]) + scale)

    # Most specific first; each step leaves the numbers of the later ones alone.
    steps: list[tuple[str, Callable[[re.Match], str]]] = [
        (r"(?<![\d.])(?P<year>\d{4})([-/.])(?P<month>\d{1,2})\2(?P<day>\d{1,2})(?![\d.]\d)", date),
        # Telephone numbers: digit by digit, with a pause at each hyphen.
        (r"(?<![\w.])\(?(0\d{1,3})\)?[- ](\d{3,4})[- ](\d{3,4})(?!\d)",
         lambda m: ", ".join(map(speaker.digits, m.groups()))),
        (r"(\d:\d{2})\s*[-–~～]\s*(?=\d{1,2}:\d{2})", lambda m: m[1] + speaker.to),
        (r"(?<![\d:])(\d{1,2}):(\d{2})(?::\d{2})?(?![\d:])", clock),
        (rf"(?P<sign>{_SIGN})?(?P<value>{_NUMBER})\s*(?P<scale>°C|℃|°F|℉)", temperature),
        (rf"(NT\$|US\$|[$€¥₩])\s*({_NUMBER})(\s*(?:million|billion|trillion)|[萬億兆]|[만억조]|[万億兆])?(?:\s*元)?", money),
        (r"(?<![\d.,-])((?:19|20)\d{2})\s*[-–~～]\s*(?=(?:19|20)\d{2}(?![\d.,-]))",
         lambda m: speaker.year(m[1]) + speaker.to),
        # A range: say the unit once, after the second number.
        (rf"(?<![\w.,-])({_NUMBER})\s*[-–~～]\s*(?={_NUMBER})(?!\d+(?:-\d|[A-Za-z]*-))",
         lambda m: number(m[1]) + speaker.to),
        (rf"(?P<sign>{_SIGN})?(?P<value>{_NUMBER})\s*[%％]", lambda m: speaker.percent.format(signed(m, number(m["value"])))),
        (rf"(?<![A-Za-z\d.])(?P<value>{_NUMBER})\s*(?P<unit>{_UNIT})(?![A-Za-z\d/²])",
         lambda m: speaker.unit(number(m["value"]), _UNITS[m["unit"]])),
        (r"(?<![\d/.])(\d{1,3})/([1-9]\d{0,2})(?![\d/.])", slash),
        # A model number is part of a name: H100, RTX 4090, DDR5, N3E.
        (r"(?<=[A-Za-z])([- ]?)(\d+)(?![\d.,]*\d|\s*[%年月日])", lambda m: (m[1] or ("" if language == "ja" else " ")) + speaker.model(m[2])),
        (rf"(?P<sign>{_SIGN})(?P<value>{_NUMBER})", lambda m: signed(m, number(m["value"]))),
        (_NUMBER, lambda m: number(m[0])),
    ]
    # The language's own contexts (counters, years) come after dates and times are gone.
    first_general = next(index for index, step in enumerate(steps) if "19|20" in step[0])
    for index, (pattern, say) in enumerate(steps):
        if index == first_general:
            text = speaker.before(text)
        text = re.sub(pattern, say, text)
    # A letter right after a spelled number would run into it: 五 G, five G.
    return text if language in ("zh", "ja") else re.sub(r"(?<=[a-z가-힣])(?=[A-Z])", " ", text)


__all__ = ["spell_numbers"]
