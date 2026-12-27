"""OpenAI and Gemini, which offers an OpenAI-compatible endpoint, through the official OpenAI SDK.

Both are called through Chat Completions, because Gemini does not document the Responses API.
Parameters that Gemini does not document, such as a token limit, are left out.
"""

import base64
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
from app.llm.provider import IMAGE_TYPE, Request, http_timeout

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
    ) -> None:
        self.name = name
        self.model = model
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
        try:
            completion = self._client.chat.completions.create(
                model=self.model,
                messages=[
                    {"role": "system", "content": request.instructions},
                    {"role": "user", "content": _content(request)},
                ],
                response_format={"type": "json_schema", "json_schema": schema},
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
        try:
            return _read(completion)
        except (AttributeError, TypeError):  # the SDK does not validate responses
            raise malformed_response(self.name) from None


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
    content.append({"type": "text", "text": request.data_text})
    return content
