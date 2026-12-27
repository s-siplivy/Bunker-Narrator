"""The interface of LLM providers and the call with validation and one retry."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Protocol

import httpx2
from pydantic import BaseModel, ValidationError

from app.llm.errors import InvalidAnswerError

logger = logging.getLogger(__name__)

IMAGE_TYPE = "image/jpeg"


def http_timeout(seconds: float) -> httpx2.Timeout:
    """Wait long for the answer, but notice quickly that there is no connection."""
    return httpx2.Timeout(seconds, connect=5.0)


@dataclass(frozen=True)
class Request[A: BaseModel]:
    """One question to an LLM."""

    instructions: str  # ours, trusted
    data: BaseModel  # written by players, untrusted
    answer: type[A]
    photos: tuple[bytes, ...] = ()  # JPEG
    # Raises ValueError, in English, when a well-formed answer does not fit the data.
    check: Callable[[A], None] | None = None
    # Whether the same instructions will be sent again within minutes. Only then is it worth paying
    # for a cache write.
    repeats_instructions: bool = False
    correction: str = ""  # ours: what was wrong with the previous answer

    @property
    def data_text(self) -> str:
        """The data as delimited JSON. Escaping "<" keeps player text from closing the tag."""
        json = self.data.model_dump_json().replace("<", "\\u003c")
        return f"<game_data>\n{json}\n</game_data>"

    @property
    def texts(self) -> list[str]:
        """The texts after the photos. The correction is last: what is before it stays cacheable."""
        return [self.data_text, self.correction] if self.correction else [self.data_text]

    @property
    def answer_schema(self) -> dict[str, Any]:
        """JSON schema of the answer, in the strict subset that every provider accepts."""
        return self.answer.model_json_schema()


@dataclass(frozen=True)
class Usage:
    """The tokens of one answer that are billed, whether the answer is usable or not."""

    model: str  # the one that worked, which may be a fallback
    input: int  # neither read from the cache of the provider nor written to it
    cache_read: int
    cache_write: int
    output: int  # with thinking


type Report = Callable[[Usage], None]


class Provider(Protocol):
    """One LLM service with a chosen model. The real ones report the usage of every answer."""

    name: str
    model: str

    def complete(self, request: Request[Any]) -> str:
        """Return the answer as JSON text. Raises LlmError."""
        ...


def ask[A: BaseModel](provider: Provider, request: Request[A]) -> A:
    """Return a validated answer. An answer that does not fit is asked for once more."""
    try:
        return _ask_once(provider, request)
    except InvalidAnswerError as error:
        logger.warning("%s: invalid %s: %s", provider.name, request.answer.__name__, error.reason)
        correction = (
            "## Correction\n\nYour previous answer to this request was rejected:\n"
            f"{error.reason}\nAnswer again in full and avoid this mistake."
        )
    return _ask_once(provider, replace(request, correction=correction))


def _ask_once[A: BaseModel](provider: Provider, request: Request[A]) -> A:
    text = provider.complete(request)
    try:
        answer = request.answer.model_validate_json(text)
        if request.check:
            request.check(answer)
    except ValidationError as error:
        # Without the input: it can be long and it is player text.
        problems = [f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors()]
        raise InvalidAnswerError("\n".join(problems[:10])) from None
    except ValueError as error:
        raise InvalidAnswerError(str(error)) from None
    return answer
