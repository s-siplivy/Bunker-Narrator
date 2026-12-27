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

    @property
    def data_text(self) -> str:
        """The data as delimited JSON. Escaping "<" keeps player text from closing the tag."""
        json = self.data.model_dump_json().replace("<", "\\u003c")
        return f"<game_data>\n{json}\n</game_data>"

    @property
    def answer_schema(self) -> dict[str, Any]:
        """JSON schema of the answer, in the strict subset that every provider accepts."""
        return self.answer.model_json_schema()


class Provider(Protocol):
    """One LLM service with a chosen model."""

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
            "\n\n## Correction\n\nYour previous answer to this request was rejected:\n"
            f"{error.reason}\nAnswer again in full and avoid this mistake."
        )
    return _ask_once(provider, replace(request, instructions=request.instructions + correction))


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
