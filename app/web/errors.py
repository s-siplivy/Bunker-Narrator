"""One Russian page for all errors that have no page of their own."""

import re

from fastapi import Request, Response
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from app.web.templating import templates

MESSAGES = {
    404: "Такой страницы нет.",
    500: "Внутренняя ошибка. Попробуйте ещё раз.",
    413: "Слишком много данных за один раз. Уменьшите число или размер фото.",
}


def show_error(request: Request, error: Exception) -> Response:
    """Answer an error. Only HTTP details in Russian are ours; the rest come from the framework.

    An unexpected exception is still logged: Starlette raises it again after this answer.
    """
    if isinstance(error, HTTPException):
        status = error.status_code
    else:
        status = 400 if isinstance(error, RequestValidationError) else 500
    detail = str(getattr(error, "detail", ""))
    if not re.search("[а-я]", detail):
        detail = MESSAGES.get(status, "Запрос не принят.")
    return templates.TemplateResponse(request, "error.html", {"error": detail}, status_code=status)
