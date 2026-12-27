"""Text from an LLM or a player turned into what the speech engine can read.

The result has only Russian letters, "+" before a stressed vowel and plain punctuation. The LLM is
asked to write that way already; this module deals with everything that slips through.
"""

import re
import unicodedata
from collections.abc import Mapping

from app.speech.numbers import (
    LIMIT,
    PERCENT,
    Forms,
    Gender,
    cardinal,
    compound,
    counted,
    ordinal,
    plural,
)
from app.speech.stress import VOWELS, mark, read_accents

# Silero gives up at about 900 characters, and its memory grows with the length.
MAX_LENGTH = 400

_SPACE = "[ \u00a0\u2009\u202f]"

# Read letter by letter or simply known. Everything else in Latin letters is transliterated.
_WORDS = {
    "wi-fi": "вай-фай",
    "wifi": "вай-фай",
    "iphone": "айфон",
    "сша": "сэ-шэ-+а",
}
_ABBREVIATIONS = {
    r"т\.\s?е\.": "то есть",
    r"т\.\s?к\.": "так как",
    r"и т\.\s?д\.": "и так далее.",
    r"и т\.\s?п\.": "и тому подобное.",
    r"и др\.": "и другие.",
    r"напр\.": "например",
}
_UNITS: dict[str, tuple[Forms, Gender]] = {
    "%": (PERCENT, "m"),
    "°c": (("градус", "градуса", "градусов"), "m"),
    "°с": (("градус", "градуса", "градусов"), "m"),
    "°": (("градус", "градуса", "градусов"), "m"),
    "₽": (("рубль", "рубля", "рублей"), "m"),
    "руб": (("рубль", "рубля", "рублей"), "m"),
    "$": (("доллар", "доллара", "долларов"), "m"),
    "€": (("евро", "евро", "евро"), "m"),
    "кг": (("килограмм", "килограмма", "килограммов"), "m"),
    "г": (("грамм", "грамма", "граммов"), "m"),
    "км": (("километр", "километра", "километров"), "m"),
    "м": (("метр", "метра", "метров"), "m"),
    "см": (("сантиметр", "сантиметра", "сантиметров"), "m"),
    "мм": (("миллиметр", "миллиметра", "миллиметров"), "m"),
    "л": (("литр", "литра", "литров"), "m"),
    "мл": (("миллилитр", "миллилитра", "миллилитров"), "m"),
    "ч": (("час", "часа", "часов"), "m"),
    "мин": (("минута", "минуты", "минут"), "f"),
    "сек": (("секунда", "секунды", "секунд"), "f"),
    "тыс": (("тысяча", "тысячи", "тысяч"), "f"),
    "млн": (("миллион", "миллиона", "миллионов"), "m"),
    "млрд": (("миллиард", "миллиарда", "миллиардов"), "m"),
}
_YEAR_ENDINGS = {"год": "й", "года": "го", "году": "м", "годом": "ым"}
_FRACTIONS: dict[int, Forms] = {
    1: ("десятая", "десятых", "десятых"),
    2: ("сотая", "сотых", "сотых"),
    3: ("тысячная", "тысячных", "тысячных"),
}
_WHOLE: Forms = ("целая", "целых", "целых")
_SYMBOLS = {
    "%": " процентов ",
    "°": " градусов ",
    "&": " и ",
    "=": " равно ",
    "₽": " рублей ",
    "$": " долларов ",
    "€": " евро ",
}

_NUMBER = re.compile(
    rf"(?:\b(?P<genitive>от|до|из|без|около|после|более|менее|свыше|для|у){_SPACE}+)?"
    r"(?P<number>\d+)"
    r"(?:[.,](?P<fraction>\d{1,3})(?![\d]|[.,]\d))?"
    r"(?:-(?P<ending>ый|ой|ий|ого|его|ому|ему|ом|ем|ая|ое|ые|ую|ых|их|ти|"
    r"й|го|му|м|я|ю|е|х)\b)?"
    rf"(?:{_SPACE}*(?P<year>год|года|году|годом)\b)?"
    rf"(?:{_SPACE}*(?P<unit>%|°{_SPACE}?[CСcс]\b|[°₽$€]|"
    r"(?:руб|кг|км|см|мм|мл|мин|сек|тыс|млн|млрд|г|м|л|ч)\b(?!-)\.?))?",
    re.IGNORECASE,
)
_COMPOUND = re.compile(r"(?<![\d.,-])(\d{1,4})-(?=[а-яё]{4})", re.IGNORECASE)  # "20-летний"
_STARTS_SENTENCE = re.compile(r"\s*([А-ЯЁA-Z]|$)")
# "две недели", but "два дня": after 2 a feminine noun ends with -и or -ы.
_MONTHS = (
    "января февраля марта апреля мая июня июля августа сентября октября ноября декабря"
).split()
_NEXT_WORD = re.compile(rf"{_SPACE}+([а-яё]{{3,}})", re.IGNORECASE)

_LETTERS = dict(
    zip(
        "abcdefghijklmnopqrstuvwxyz",
        (
            "эй би си ди и эф джи эйч ай джей кей эл эм эн оу пи кью ар эс ти ю ви дабл-ю икс уай"
            " зет"
        ).split(),
        strict=True,
    )
) | dict(
    zip(
        "бвгджзклмнпрстфхцчшщ",
        "бэ вэ гэ дэ жэ зэ ка эл эм эн пэ эр эс тэ эф ха цэ чэ ша ща".split(),
        strict=True,
    )
)
_LOOK_ALIKE = str.maketrans("ABCEHKMOPTXYaceopxy", "АВСЕНКМОРТХУасеорху")
_LATIN_SOUNDS = {
    "sch": "ш",
    "sh": "ш",
    "ch": "ч",
    "th": "т",
    "ph": "ф",
    "ck": "к",
    "oo": "у",
    "ee": "и",
    "qu": "кв",
    "ya": "я",
    "yu": "ю",
    "ce": "се",
    "ci": "си",
    "cy": "си",
} | dict(
    zip(
        "abcdefghijklmnopqrstuvwxyz",
        "а б к д е ф г х и дж к л м н о п к р с т у в в кс и з".split(),
        strict=True,
    )
)
_LATIN_SOUND = re.compile("|".join(sorted(_LATIN_SOUNDS, key=len, reverse=True)))


def prepare(text: str, own_stress: Mapping[str, str] | None = None) -> list[str]:
    """Return the text in pieces that the engine can read; empty when there is nothing to say.

    own_stress are the words of the admin, see stress.mark.
    """
    return _split(mark(_clean(_spell_words(_spell_numbers(_unify(text)))), own_stress or {}))


def _unify(text: str) -> str:
    """Bring many ways to write the same thing down to one."""
    text = unicodedata.normalize("NFKC", text.replace("№", " номер "))
    text = "".join(map(_base_letter, read_accents(text)))
    for pattern, words in _ABBREVIATIONS.items():
        text = re.sub(rf"\b{pattern}", words, text, flags=re.IGNORECASE)
    return text


def _base_letter(char: str) -> str:
    """Strip the accent of a foreign letter: é becomes e."""
    if char.isascii() or char in "ёйЁЙ":
        return char
    base = unicodedata.normalize("NFD", char)[0]
    return {"і": "и", "ґ": "г", "є": "е"}.get(base.lower(), base)


def _spell_numbers(text: str) -> str:
    # A letter may touch the digits: "3D", "10кг".
    text = re.sub(rf"(?<!\d)\d{{1,3}}(?:{_SPACE}\d{{3}})+(?!\d)", _join_groups, text)
    text = re.sub(r"(\d)\s*[-−–—]\s*(?=\d)", r"\1 – ", text)
    text = re.sub(r"\+\s*(?=\d)", " плюс ", text)
    text = re.sub(r"(?<!\d)([$€₽])\s*(\d+)", r"\2 \1 ", text)
    text = re.sub(r"(?<!\w)[-−–](?=\d)", " минус ", text)
    text = re.sub(r"(?<=\d):(?=\d)", " ", text)
    text = _COMPOUND.sub(lambda match: compound(int(match[1])), text)
    return _NUMBER.sub(_number, text)


def _join_groups(match: re.Match[str]) -> str:
    return re.sub(r"\D", "", match[0])


def _number(match: re.Match[str]) -> str:
    digits, fraction = match["number"], match["fraction"]
    genitive = bool(match["genitive"])
    before = f" {match['genitive']} " if genitive else " "
    number = int(digits) if len(digits) < len(str(LIMIT)) else LIMIT
    unit = (match["unit"] or "").replace("\u00a0", " ").replace(" ", "").rstrip(".").lower()
    forms, gender = _UNITS.get(unit, (None, "m"))
    # The dot of an abbreviation may also end the sentence.
    has_dot = (match["unit"] or "").endswith(".")
    after = ". " if has_dot and _STARTS_SENTENCE.match(match.string, match.end()) else " "

    if number >= LIMIT or (len(digits) > 1 and digits.startswith("0")):
        words = " ".join(cardinal(int(digit)) for digit in digits)
        rest = match[0][match.end("number") - match.start() :]
        return f"{before}{words} {rest} "
    if fraction:
        words = f"{counted(number, _WHOLE, 'f')} {_fraction(fraction)}"
        return f"{before}{words} {forms[1] if forms else ''}{after}"
    if unit == "г" and has_dot and 1000 <= number < 3000:  # "в 1990 г."
        return f"{before}{ordinal(number, _YEAR_ENDINGS['году'])} году{after}"
    if match["year"]:
        return f"{before}{_year(number, match['year'].lower(), genitive)} "
    if match["ending"]:
        return f"{before}{_with_ending(number, match['ending'].lower())}{after}"
    if forms:
        return f"{before}{counted(number, forms, gender, genitive)}{after}"
    next_word = _NEXT_WORD.match(match.string, match.end())
    if next_word and next_word[1].lower() in _MONTHS and number <= 31:
        return f"{before}{ordinal(number, 'го')} "
    gender = _guess_gender(number, next_word[1].lower(), genitive) if next_word else "m"
    return f"{before}{cardinal(number, gender, genitive)} "


def _year(number: int, noun: str, genitive: bool) -> str:
    """Tell a year of the calendar, "в 2026 году", from an age, "21 год"."""
    if number >= 1000 or noun in ("году", "годом"):  # also "на 3 году"
        return f"{ordinal(number, _YEAR_ENDINGS[noun])} {noun}"
    # "около 1 года", but also "в течение 1 года"
    genitive = genitive or (noun == "года" and plural(number, ("one", "two", "five")) == "one")
    return f"{cardinal(number, genitive=genitive)} {noun}"


def _fraction(digits: str) -> str:
    return counted(int(digits), _FRACTIONS[len(digits)], "f")


def _with_ending(number: int, ending: str) -> str:
    if ending == "ти" or (ending == "х" and number < 5):  # "5-ти", "2-х" say how many
        return cardinal(number, genitive=True)
    if ending in ("е", "ые") and number % 10 == 0 and number % 100:  # "90-е"
        return ordinal(number, "х")[:-1] + "е"
    known = ("го", "му", "м", "я", "ю", "е", "х")
    return ordinal(number, next((end for end in known if ending.endswith(end)), "й"))


def _guess_gender(number: int, next_word: str, genitive: bool) -> Gender:
    if next_word.startswith("мужчин"):
        return "m"
    form = plural(number, ("one", "two", "five"))
    if genitive:  # "одной банки", but "одного человека"
        return "f" if form == "one" and next_word[-1] in "иы" else "m"
    if form == "two" and next_word[-1] in "иы":
        return "f"
    if form == "one" and next_word[-1] in "ая":
        return "f"
    if form == "one" and next_word[-1] in "ое":
        return "n"
    return "m"


def _spell_words(text: str) -> str:
    for word, spoken in _WORDS.items():
        text = re.sub(rf"\b{word}\b", spoken, text, flags=re.IGNORECASE)
    return re.sub(r"[a-zа-яё]+", _word, text, flags=re.IGNORECASE)


def _word(match: re.Match[str]) -> str:
    word = match[0]
    is_mixed = bool(re.search("[a-z].*[а-яё]|[а-яё].*[a-z]", word, re.IGNORECASE))
    if is_mixed:
        word = word.translate(_LOOK_ALIKE)
    lower = word.lower()
    is_latin = bool(re.search("[a-z]", lower))
    if not is_mixed and len(word) <= 6 and _is_acronym(word, is_latin):
        return " " + "-".join(_LETTERS[letter] for letter in lower) + " "
    if is_latin:
        return _LATIN_SOUND.sub(lambda sound: _LATIN_SOUNDS[sound[0]], lower)
    return word


def _is_acronym(word: str, is_latin: bool) -> bool:
    """Whether the word has to be read letter by letter."""
    if is_latin:
        is_short = len(word) <= 3 and word.isupper()
        return len(word) == 1 or is_short or not re.search("[aeiouy]", word.lower())
    return len(word) > 1 and word.isupper() and not re.search("[аеёиоуыэюяйьъ]", word.lower())


def _clean(text: str) -> str:
    """Leave only what the engine knows, with punctuation that makes sense."""
    text = text.lower()
    for symbol, words in _SYMBOLS.items():
        text = text.replace(symbol, words)
    text = re.sub(r"\s*\n\s*", ". ", text.strip())
    text = re.sub(r"[()\[\]{}|]", ", ", text)
    text = re.sub("[—−]", "–", text).replace("...", "…")
    text = re.sub(r"[^а-яё+!,.:;?–…\s-]", " ", text)
    text = re.sub(rf"\+(?![{VOWELS}])", "", text)
    text = re.sub(r"(?<![а-яё])-+|-+(?![а-яё+])", " ", text)
    text = re.sub(r"\s+", " ", text)
    text = re.sub(r" (?=[,.:;!?…])", "", text)
    text = re.sub(r" ?[,.:;!?…–][,.:;!?…– ]*", _merge_punctuation, text)
    return text.lstrip(",.:;!?…– ").rstrip(",:;– ")


def _merge_punctuation(match: re.Match[str]) -> str:
    """Of several marks in a row keep the strongest."""
    marks = match[0]
    if "?" in marks or "!" in marks:
        mark = "?" * ("?" in marks) + "!" * ("!" in marks)
    else:
        mark = next(mark for mark in "….;:,–" if mark in marks)
    return f" {mark} " if mark == "–" else f"{mark} "


def _split(text: str) -> list[str]:
    """Cut at the end of sentences, or where it hurts least if a sentence is too long."""
    pieces = [""]
    for part in _parts(text, (r"(?<=[.!?…]) ", r"(?<=[,:;–]) ", " ")):
        joined = f"{pieces[-1]} {part}".strip()
        if len(joined) <= MAX_LENGTH:
            pieces[-1] = joined
        else:
            pieces.append(part)
    return [piece for piece in pieces if re.search("[а-яё]", re.sub("[ъь]", "", piece))]


def _parts(text: str, separators: tuple[str, ...]) -> list[str]:
    if len(text) <= MAX_LENGTH:
        return [text]
    if not separators:
        return [text[i : i + MAX_LENGTH] for i in range(0, len(text), MAX_LENGTH)]
    return [
        part for whole in re.split(separators[0], text) for part in _parts(whole, separators[1:])
    ]
