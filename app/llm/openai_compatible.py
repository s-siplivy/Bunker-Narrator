"""OpenAI and Gemini, which offers an OpenAI-compatible endpoint, through the official OpenAI SDK.

Both are called through Chat Completions, because Gemini does not document the Responses API.
Parameters that Gemini does not document, such as a token limit, are left out.
"""

import base64
import re
from typing import Any

import httpx2
import openai

from app.llm.errors import (
    CutOffError,
    InvalidAnswerError,
    NetworkError,
    RefusedError,
    TooSlowError,
    UnavailableError,
    error_from_status,
    malformed_response,
)
from app.llm.provider import IMAGE_TYPE, Report, Request, Usage, http_timeout

OPENAI_URL = "https://api.openai.com/v1"
GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


class _HttpClient(openai.DefaultHttpxClient):
    """Stops the SDK from repeating, and paying for, a generation that is only slow."""

    def send(self, *args: Any, **kwargs: Any) -> httpx2.Response:
        """Send a request. The SDK retries HTTP errors only, so ours ends the call."""
        try:
            return super().send(*args, **kwargs)
        except httpx2.ReadTimeout:
            raise TooSlowError from None


class OpenAiProvider:
    def __init__(
        self,
        name: str,
        base_url: str,
        key: str,
        model: str,
        timeout: float,
        transport: httpx2.BaseTransport | None = None,
        report: Report = lambda usage: None,
    ) -> None:
        self.name = name
        self.model = model
        self._report = report
        self._client = openai.OpenAI(
            base_url=base_url,
            api_key=key,
            timeout=http_timeout(timeout),
            http_client=_HttpClient(transport=transport),
        )

    def complete(self, request: Request[Any]) -> str:
        """Return the answer as JSON text."""
        schema = {
            "name": request.answer.__name__,
            "strict": True,
            "schema": request.answer_schema,
        }
        instructions: Any = request.instructions
        options: dict[str, Any] = {}
        if self.name == "openai" and _has_cache_breakpoints(self.model):
            # By default everything we send would be written to the cache, for 1.25 of its price.
            options["prompt_cache_options"] = {"mode": "explicit"}
            if request.repeats_instructions:
                end = {"mode": "explicit"}
                instructions = [
                    {"type": "text", "text": instructions, "prompt_cache_breakpoint": end}
                ]
        try:
            completion = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": instructions},
                    {"role": "user", "content": _content(request)},
                ],
                response_format={"type": "json_schema", "json_schema": schema},
                **options,
            )
        except openai.APIStatusError as error:
            # Not error.message: it is empty for Gemini, which wraps the error in a list.
            raise error_from_status(self.name, error.status_code, error.response.text) from None
        except openai.APIConnectionError:
            raise NetworkError from None
        except openai.APIError:
            raise UnavailableError from None
        except ValueError:  # broken JSON
            raise malformed_response(self.name) from None
        if usage := _usage(completion, self.model):
            self._report(usage)
        try:
            return _read(completion)
        except (AttributeError, TypeError):  # the SDK does not validate responses
            raise malformed_response(self.name) from None


def _has_cache_breakpoints(model: str) -> bool:
    """Whether we choose what is cached: since GPT-5.6. Older models cache for free on their own."""
    version = re.match(r"gpt-(\d+)(?:\.(\d+))?\b", model)
    return version is not None and (int(version[1]), int(version[2] or 0)) >= (5, 6)


def _usage(completion: Any, model: str) -> Usage | None:
    try:
        usage = completion.usage
        details = usage.prompt_tokens_details
        cache_read = (details and details.cached_tokens) or 0
        cache_write = (details and details.cache_write_tokens) or 0
        return Usage(
            model=model,
            input=usage.prompt_tokens - cache_read - cache_write,
            cache_read=cache_read,
            cache_write=cache_write,
            # Gemini may count thinking only in the total.
            output=max(usage.completion_tokens, (usage.total_tokens or 0) - usage.prompt_tokens),
        )
    except (AttributeError, TypeError):  # the SDK does not validate responses
        return None


def _read(completion: Any) -> str:
    if not completion.choices:
        raise InvalidAnswerError("The answer was empty.")
    choice = completion.choices[0]
    if choice.message.refusal or choice.finish_reason == "content_filter":
        raise RefusedError
    if choice.finish_reason == "length":
        raise CutOffError
    if not choice.message.content:
        raise InvalidAnswerError("The answer was empty.")
    return choice.message.content


def _content(request: Request[Any]) -> list[Any]:
    content: list[Any] = []
    for number, photo in enumerate(request.photos, 1):
        url = f"data:{IMAGE_TYPE};base64,{base64.b64encode(photo).decode()}"
        content.append({"type": "text", "text": f"Photo {number}:"})
        content.append({"type": "image_url", "image_url": {"url": url}})
    return content + [{"type": "text", "text": text} for text in request.texts]
