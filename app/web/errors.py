"""One Russian page for all errors that have no page of their own."""

import re
from typing import Annotated

from fastapi import Path, Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from app.web.templating import templates

# An id in an address. SQLite cannot take a larger one; show_error answers 404 to a wrong one.
Id = Annotated[int, Path(ge=1, le=2**63 - 1)]

MESSAGES = {
    404: "Такой страницы нет.",
    500: "Внутренняя ошибка. Попробуйте ещё раз.",
    413: "Слишком много данных за один раз. Уменьшите число или размер фото.",
}


async def show_error(request: Request, error: Exception) -> Response:
    """Answer an error. Only HTTP details in Russian are ours; the rest come from the framework.

    Async, so that refusing a request does not need a thread.
    An unexpected exception is still logged: Starlette raises it again after this answer.
    """
    if isinstance(error, HTTPException):
        status = error.status_code
    elif isinstance(error, RequestValidationError):
        status = 404 if any(e["loc"][0] == "path" for e in error.errors()) else 400
    else:
        status = 500
    detail = str(getattr(error, "detail", ""))
    if not re.search("[а-я]", detail):
        detail = MESSAGES.get(status, "Запрос не принят.")
    return templates.TemplateResponse(request, "error.html", {"error": detail}, status_code=status)
