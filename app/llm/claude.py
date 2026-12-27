"""Claude through the official SDK, which also retries connection errors and rate limits."""

import base64
import logging
from typing import Any

import anthropic
import httpx2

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

logger = logging.getLogger(__name__)

CLAUDE_URL = "https://api.anthropic.com"

# Thinking counts too. The SDK expects up to 15 minutes for this many tokens without streaming.
MAX_TOKENS = 32_000


class ClaudeProvider:
    name = "claude"

    def __init__(
        self, key: str, model: str, timeout: float, transport: httpx2.BaseTransport | None = None
    ) -> None:
        self.model = model
        self._client = anthropic.Anthropic(
            base_url=CLAUDE_URL,
            api_key=key,
            timeout=http_timeout(timeout),
            # Passed only when set: a given transport loses the keep-alive options of the SDK.
            http_client=anthropic.DefaultHttpxClient(transport=transport) if transport else None,
            middleware=[_give_up_on_read_timeout],
        )

    def complete(self, request: Request[Any]) -> str:
        """Return the answer as JSON text."""
        try:
            # Not a stream: once a stream has sent text, a refusal gets no fallback.
            message = self._client.beta.messages.create(
                model=self.model,
                max_tokens=MAX_TOKENS,
                system=request.instructions,
                messages=[{"role": "user", "content": _content(request)}],
                output_config={
                    "effort": "medium",
                    "format": {"type": "json_schema", "schema": request.answer_schema},
                },
                # Another Claude model may answer a declined request. Not for every category of
                # refusal, so a refusal can still come back.
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
            )
        except anthropic.APIStatusError as error:
            raise error_from_status(self.name, error.status_code, error.response.text) from None
        except anthropic.APIConnectionError:
            raise NetworkError from None
        except anthropic.APIError:
            raise UnavailableError from None
        except ValueError:  # broken JSON
            raise malformed_response(self.name) from None
        try:
            return _read(message)
        except (AttributeError, TypeError):  # the SDK does not validate responses
            raise malformed_response(self.name) from None


def _read(message: Any) -> str:
    if message.stop_reason == "refusal":
        category = message.stop_details.category if message.stop_details else None
        logger.warning("claude: refusal, category %s", category)
        raise RefusedError
    if message.stop_reason in ("max_tokens", "model_context_window_exceeded"):
        raise CutOffError
    texts = [block.text for block in message.content if block.type == "text"]
    if message.stop_reason != "end_turn" or not texts:
        raise InvalidAnswerError(f"No usable answer, stop reason: {message.stop_reason}.")
    return texts[-1]


def _give_up_on_read_timeout(request: Any, call_next: anthropic.CallNext) -> Any:
    """Stop the SDK from repeating, and paying for, a generation that is only slow."""
    try:
        return call_next(request)
    except anthropic.APITimeoutError as error:
        if isinstance(error.__cause__, httpx2.ReadTimeout):
            raise TooSlowError from None
        raise


def _content(request: Request[Any]) -> list[Any]:
    content: list[Any] = []
    for number, photo in enumerate(request.photos, 1):
        source = {
            "type": "base64",
            "media_type": IMAGE_TYPE,
            "data": base64.b64encode(photo).decode(),
        }
        content.append({"type": "text", "text": f"Photo {number}:"})
        content.append({"type": "image", "source": source})
    content.append({"type": "text", "text": request.data_text})
    return content
