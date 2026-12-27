"""Errors of the LLM layer.

The text of every error is Russian and safe to show to the user: it never contains a key, a prompt
or the answer of a provider.
"""

import logging

logger = logging.getLogger(__name__)


class LlmError(Exception):
    """Base of all LLM errors."""

    message = "Модель не смогла ответить."

    def __init__(self) -> None:
        super().__init__(self.message)


class KeyMissingError(LlmError):
    message = "Ключ API не задан. Администратор может ввести его в настройках, раздел «Нейросеть»."


class BadKeyError(LlmError):
    message = "Сервис не принял ключ API. Проверьте ключ."


class ForbiddenError(LlmError):
    message = "Сервис запретил доступ. Проверьте права ключа, доступ к модели и регион."


class RateLimitedError(LlmError):
    message = "Превышен лимит запросов или закончились средства на счёте сервиса."


class RejectedError(LlmError):
    message = "Сервис отклонил запрос. Проверьте название модели и баланс счёта."


class UnavailableError(LlmError):
    message = "Сервис временно недоступен. Попробуйте позже."


class NetworkError(LlmError):
    message = "Нет связи с сервисом. Проверьте интернет и попробуйте ещё раз."


class TooSlowError(LlmError):
    message = "Модель не успела ответить вовремя. Попробуйте ещё раз или смените модель."


class RefusedError(LlmError):
    message = "Модель отказалась отвечать. Смягчите пожелания или тон либо смените модель."


class CutOffError(LlmError):
    message = "Ответ модели оборвался: он слишком длинный. Попробуйте ещё раз или смените модель."


class InvalidAnswerError(LlmError):
    """The answer does not fit. The reason is in English and goes back to the model on a retry."""

    message = "Модель дважды прислала неподходящий ответ. Попробуйте ещё раз."

    def __init__(self, reason: str) -> None:
        super().__init__()
        self.reason = reason


def malformed_response(provider: str) -> LlmError:
    """Report a successful response that is not what the API promises, such as a proxy page."""
    logger.warning("%s: malformed response", provider)
    return UnavailableError()


def error_from_status(provider: str, status: int, detail: str) -> LlmError:
    """Translate an HTTP error of any provider. detail is the body of the response."""
    # Gemini reports a bad key as 400.
    if status == 401 or (status == 400 and "api key" in detail.lower()):
        # The detail stays out of the log: OpenAI repeats a part of the key in it.
        logger.warning("%s: HTTP %s, the key was not accepted", provider, status)
        return BadKeyError()
    logger.warning("%s: HTTP %s: %.300s", provider, status, detail)
    if status == 403:
        return ForbiddenError()
    if status == 429:
        return RateLimitedError()
    if status in (408, 409) or status >= 500:
        return UnavailableError()
    return RejectedError()
