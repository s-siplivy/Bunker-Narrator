"""Word stress, written as "+" before the stressed vowel.

The engine stresses most words well. The words below are those that Silero v5_6_ru was found to get
wrong. In order of priority: a mark in the text, the list of the admin, these words, the engine.
"""

import re
import unicodedata
from collections.abc import Iterable, Mapping

VOWELS = "аеёиоуыэюя"

_WORDS = (
    # The engine reads "ё" into these. Texts are written with "ё", so without it they mean "е".
    "вс+е вс+ем л+ень"
    # Homographs whose other reading hardly occurs in a story
    " глаз+а парус+а пот+ом слеп+ит с+орок сорок+а уж+е"
    # Simply wrong
    " доз+иметра доз+иметре доз+иметром доз+иметру жел+удкам крас+ивее легк+и некрол+ог"
    " пров+одкам профессор+ов учител+ях взят+а обнят+а оборвал+а отнят+а поднят+а"
    " заперл+ись заперс+я облегч+ит остан+овится отключен+а отключен+о подключен+а подключен+ы"
    " закуп+орен закуп+орена закуп+орено закуп+орены закуп+орив закуп+орил закуп+орила"
    " закуп+орили закуп+орит закуп+орить откуп+орил откуп+орила откуп+орили откуп+орить"
    " просверл+ит сверл+ит сверл+ят"
).split()
_ADJECTIVES = "грунтов+ основн+ переносн+ +угольн".split()
_ADJECTIVE_ENDINGS = "ый ой ая ую ое ого ому ом ым ые ых ыми".split()
# Mostly read as "of the wall", which almost never opens a sentence: there it is "the walls".
_OPENING_WORDS = (
    "берег+а в+олны голос+а г+оловы г+оры город+а дв+ери замк+и зеркал+а катер+а к+ости кра+я"
    " н+оги +окна пол+я р+еки р+уки ст+ены тр+убы"
).split()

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
        word, start = "-".join(parts), match.start()
        if "+" in word:
            return word
        opens = not start or _SENTENCE_END.search(text, max(0, start - 2), start)
        known = own.get(word) or (opens and _OPENING.get(word)) or _KNOWN.get(word)
        if known:
            return known
        if len(parts) > 1:
            return "-".join(own.get(part) or _KNOWN.get(part, part) for part in parts)
        # With a hyphen, because the engine stresses "ё" in "трёхлетний" and nothing else.
        return _NUMERAL.sub(r"\1-", word).replace("ёх-дневн", "ёх-дн+евн")

    return _WORD.sub(look_up, text)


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
    stem + ending for stem in _ADJECTIVES for ending in _ADJECTIVE_ENDINGS
)
_OPENING = _by_spelling(_OPENING_WORDS)
