"""Word stress, written as "+" before the stressed vowel.

The engine stresses most words well. The words below are those that Silero v5_6_ru was found to get
wrong. In order of priority: the list of the admin, a mark in the text, these words, the engine.
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping

VOWELS = "аеёиоуыэюя"

_WORDS = (
    # The engine reads "ё" into these. Texts are written with "ё", so without it they mean "е".
    "вс+е вс+ем л+ень л+ени сестр+ы семен+а семен+ам м+аркер м+аркера"
    " узн+ает узн+аешь узн+аете призн+ает осозн+ает"
    # Homographs whose other reading hardly occurs in a story
    " глаз+а парус+а пот+ом слеп+ит с+орок сорок+а уж+е"
    # Simply wrong
    " доз+иметра доз+иметре доз+иметром доз+иметру жел+удкам крас+ивее легк+и некрол+ог"
    " пров+одкам профессор+ов учител+ях взят+а обнят+а оборвал+а отнят+а поднят+а"
    " заперл+ись заперс+я облегч+ит остан+овится отключен+а отключен+о подключен+а подключен+ы"
    " просверл+ит сверл+ит сверл+ят скл+ады скл+адов скл+адам скл+адами скл+адах"
).split()
_ADJECTIVES = {
    "основн+": "ой ая ую ое ого ому ом ым ые ых ыми",
    "переносн+": "ой ая ую ое ого ому ым ые ых ыми",  # not "в перен+осном смысле"
    "+угольн": "ый ой ая ую ое ого ому ом ым ые ых ыми",
}
# Mostly read as "of the wall", which rarely opens a sentence: there it is "the walls".
_OPENING_WORDS = (
    "берег+а в+олны голос+а г+оры замк+и зеркал+а катер+а к+ости н+оги +окна р+еки р+уки ст+ены"
).split()
# ... unless the sentence goes on like "Берега не видно", which is about one.
_NEGATION = re.compile(r"[^.!?…,;:–]*\b(?:нет|не [а-яё+]+(?:но|ло|ть|ти|[еи]т|ось))\b")
_ONE_EYE = re.compile(r"\b(?:одного|без|правого|левого) $")
# "Still" and "all the same", written without "ё".
_YO = re.compile(r"все(?=(?:-таки| равн\+?о| же)\b)")

# Words that only their neighbours give away. The admin's list still wins over these marks.
_PHRASES = [
    (re.compile(pattern), marked)
    for pattern, marked in (
        (r"(?<=\bвс[её] )равно\b", "равн+о"),
        (r"\b((?:два|оба|три|четыре|полтора) (?:шаг|ряд))а\b", r"\1+а"),
        (r"(?<=\bв )среду\b(?! обитания)", "ср+еду"),  # Wednesday
        (r"(?<=\bк )среде\b", "ср+еде"),
        (r"(?<=\bс )боку(?= на бок\b)", "б+оку"),
        (r"\b(ещё |стал[аои]? (?=уже(?:[.,!?…]|$)))уже\b", r"\1+уже"),  # narrower
    )
]

_WORD = re.compile("[а-яё+]+(?:-[а-яё+]+)*")
_MARKED_PART = re.compile(rf"[а-яё]*(?:\+[{VOWELS}][а-яё]*)?")
_SENTENCE_END = re.compile(r"[.!?…] ?$")
_NUMERAL = re.compile(r"\b(трёх|четырёх)(?=[а-яё]{3})")


def mark(text: str, own: Mapping[str, str]) -> str:
    """Mark the words that the engine would misread.

    The text has to be in lower case, with marks only before vowels. own are the words of the
    admin, as from read_words.
    """

    def look_up(match: re.Match[str]) -> str:
        # Several marks in one part of a word cannot all be right, so none of them counts.
        parts = [p if p.count("+") < 2 else p.replace("+", "") for p in match[0].split("-")]
        word = "-".join(parts)
        if known := own.get(word.replace("+", "")):
            return known
        if _YO.match(text, match.start()):
            return word.replace("все", "всё", 1)
        if len(parts) > 1:
            return "-".join(own.get(p.replace("+", "")) or _KNOWN.get(p, p) for p in parts)
        if "+" in word:
            return word
        if known := _known(word, text, match):
            return known
        # With a hyphen, because the engine stresses "ё" in "трёхлетний" and nothing else.
        return _NUMERAL.sub(r"\1-", word).replace("ёх-дневн", "ёх-дн+евн")

    for pattern, marked in _PHRASES:
        text = pattern.sub(marked, text)
    return _WORD.sub(look_up, text)


def _known(word: str, text: str, match: re.Match[str]) -> str | None:
    before = text[max(0, match.start() - 12) : match.start()].replace("+", "")
    if word == "глаза" and _ONE_EYE.search(before):
        return None
    if word in _OPENING and (not before or _SENTENCE_END.search(before)):
        return None if _NEGATION.match(text, match.end()) else _OPENING[word]
    return _KNOWN.get(word)


def read_words(text: str) -> tuple[dict[str, str], list[str]]:
    """Read a list with one marked word per line: the words by spelling, and the bad lines."""
    words, bad_lines = {}, []
    for line in filter(None, map(str.strip, text.splitlines())):
        word = read_accents(unicodedata.normalize("NFKC", line)).lower()
        if "+" in word and all(part and _MARKED_PART.fullmatch(part) for part in word.split("-")):
            words[word.replace("+", "")] = word
        else:
            bad_lines.append(line)
    return words, bad_lines


def read_accents(text: str) -> str:
    """Turn the accents of a dictionary into marks: "за́мок" becomes "з+амок"."""
    return re.sub(rf"([{VOWELS}])\u0301", r"+\1", text, flags=re.IGNORECASE)


def _by_spelling(words: Iterable[str]) -> dict[str, str]:
    return {word.replace("+", ""): word for word in words}


_KNOWN = _by_spelling(_WORDS) | _by_spelling(
    stem + ending for stem, endings in _ADJECTIVES.items() for ending in endings.split()
)
_OPENING = _by_spelling(_OPENING_WORDS)
