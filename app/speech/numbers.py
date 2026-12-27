"""Russian numbers in words."""

from typing import Literal

Gender = Literal["m", "f", "n"]
Forms = tuple[str, str, str]  # as after 1, 2 and 5: ("процент", "процента", "процентов")

PERCENT: Forms = ("процент", "процента", "процентов")

_ONES = (
    "ноль один два три четыре пять шесть семь восемь девять десять одиннадцать двенадцать"
    " тринадцать четырнадцать пятнадцать шестнадцать семнадцать восемнадцать девятнадцать"
).split()
_TENS = "двадцать тридцать сорок пятьдесят шестьдесят семьдесят восемьдесят девяносто".split()
_HUNDREDS = ("сто двести триста четыреста пятьсот шестьсот семьсот восемьсот девятьсот").split()
_NAMES = {
    **dict(enumerate(_ONES)),
    **{number * 10: word for number, word in enumerate(_TENS, 2)},
    **{number * 100: word for number, word in enumerate(_HUNDREDS, 1)},
}
_IRREGULAR_GENITIVES = {
    0: "нуля",
    1: "одного",
    2: "двух",
    3: "трёх",
    4: "четырёх",
    8: "восьми",
    40: "сорока",
    50: "пятидесяти",
    60: "шестидесяти",
    70: "семидесяти",
    80: "восьмидесяти",
    90: "девяноста",
    100: "ста",
    200: "двухсот",
    300: "трёхсот",
    400: "четырёхсот",
    500: "пятисот",
    600: "шестисот",
    700: "семисот",
    800: "восьмисот",
    900: "девятисот",
}
_GENDERED: dict[tuple[int, Gender], str] = {(1, "f"): "одна", (1, "n"): "одно", (2, "f"): "две"}
_SCALES: tuple[tuple[int, Forms, Gender], ...] = (
    (10**9, ("миллиард", "миллиарда", "миллиардов"), "m"),
    (10**6, ("миллион", "миллиона", "миллионов"), "m"),
    (10**3, ("тысяча", "тысячи", "тысяч"), "f"),
)
LIMIT = 10**12  # numbers have to be smaller

_ORDINALS = {
    1: "первый",
    2: "второй",
    3: "третий",
    4: "четвёртый",
    5: "пятый",
    6: "шестой",
    7: "седьмой",
    8: "восьмой",
    9: "девятый",
    40: "сороковой",
    50: "пятидесятый",
    60: "шестидесятый",
    70: "семидесятый",
    80: "восьмидесятый",
    90: "девяностый",
    100: "сотый",
}
# By the letters that follow the digits: 1-й, 1-го, 1-му, 1-м, 1-я, 1-ю, 1-е, 90-х. "ым" is the
# instrumental case, which is written "1-м" too.
ORDINAL_ENDINGS = {
    "го": "ого",
    "му": "ому",
    "м": "ом",
    "ым": "ым",
    "я": "ая",
    "ю": "ую",
    "е": "ое",
    "х": "ых",
}
_COMPOUND = {"одного": "одно", "девяноста": "девяносто", "ста": "сто"} | dict.fromkeys(
    ("тысячи", "тысяч"), "тысяче"
)
_THIRD_ENDINGS = {
    "го": "ьего",
    "му": "ьему",
    "м": "ьем",
    "ым": "ьим",
    "я": "ья",
    "ю": "ью",
    "е": "ье",
    "х": "ьих",
}


def plural(number: int, forms: Forms) -> str:
    """Choose the form of a noun that follows a number in the nominative case."""
    if number % 100 in range(11, 15):
        return forms[2]
    return forms[{1: 0, 2: 1, 3: 1, 4: 1}.get(number % 10, 2)]


def cardinal(number: int, gender: Gender = "m", genitive: bool = False) -> str:
    """Say how many: "сорок два", in the genitive case "сорока двух"."""
    if not 0 <= number < LIMIT:
        raise ValueError(f"number out of range: {number}")
    words = []
    for size, forms, scale_gender in _SCALES:
        count, number = divmod(number, size)
        if count:
            if count > 1 or words:
                words.append(_below_thousand(count, scale_gender, genitive))
            words.append(_genitive_noun(count, forms) if genitive else plural(count, forms))
    if number or not words:
        words.append(_below_thousand(number, gender, genitive))
    return " ".join(words)


def counted(number: int, forms: Forms, gender: Gender = "m", genitive: bool = False) -> str:
    """Say a number with its noun: "два процента", in the genitive case "двух процентов"."""
    noun = _genitive_noun(number, forms) if genitive else plural(number, forms)
    return f"{cardinal(number, gender, genitive)} {noun}"


def ordinal(number: int, ending: str = "й") -> str:
    """Say which one: "сорок второй". The ending is a key of ORDINAL_ENDINGS or "й"."""
    if number % 1000 == 0 and number:
        thousands = number // 1000
        prefix = "" if thousands == 1 else cardinal(thousands, genitive=True).replace(" ", "")
        return _decline(f"{prefix}тысячный", ending)
    # Only the last word is an ordinal; 11 to 19 are one word.
    size = next(s for s in (100, 10, 1) if number % s == 0)
    last = number % 100 if number % 100 in range(1, 20) else number % (size * 10)
    if last == 0:
        return _decline("нулевой", ending)
    rest = number - last
    word = _ORDINALS.get(last) or _regular_ordinal(last)
    return f"{cardinal(rest)} {_decline(word, ending)}" if rest else _decline(word, ending)


def compound(number: int) -> str:
    """Say a number as the first part of a word: "двадцати" for "двадцатилетний"."""
    words = cardinal(number, genitive=True).split()
    return "".join(_COMPOUND.get(word, word) for word in words)


def _regular_ordinal(number: int) -> str:
    if number >= 200:
        return cardinal(number // 100, genitive=True) + "сотый"
    return _NAMES[number].removesuffix("ь") + "ый"


def _decline(word: str, ending: str) -> str:
    if ending == "й":
        return word
    endings = _THIRD_ENDINGS if word == "третий" else ORDINAL_ENDINGS
    return word[:-2] + endings[ending]


def _below_thousand(number: int, gender: Gender, genitive: bool) -> str:
    if number == 0:
        return _word(0, gender, genitive)
    parts = [number // 100 * 100]
    rest = number % 100
    parts += [rest] if rest < 20 else [rest // 10 * 10, rest % 10]
    return " ".join(_word(part, gender, genitive) for part in parts if part)


def _word(number: int, gender: Gender, genitive: bool) -> str:
    if genitive:
        if number == 1 and gender == "f":
            return "одной"
        return _IRREGULAR_GENITIVES.get(number) or _NAMES[number].removesuffix("ь") + "и"
    return _GENDERED.get((number, gender)) or _NAMES[number]


def _genitive_noun(number: int, forms: Forms) -> str:
    return forms[1] if number % 10 == 1 and number % 100 != 11 else forms[2]
