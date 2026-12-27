"""The tokens and the price of games in Russian."""

from typing import Any

from app.pipeline.usage import Call

# By the first word of a stage name. The final stage assesses the cards of the final event.
GROUPS = {
    "Распознавание фото": ("recognition",),
    "События": ("events",),
    "Оценка карт": ("assessment", "final"),
    "Истории": ("story",),
}


def describe_usage(calls: list[Call]) -> dict[str, Any] | None:
    """Return the bill for the template; None when nothing was paid for, as in a demo game."""
    if not calls:
        return None
    groups = []
    for label, stages in GROUPS.items():
        if chosen := [call for call in calls if call.stage.split("_")[0] in stages]:
            groups.append({"label": label, "total": sum_up(chosen), "parts": _parts(chosen)})
    return {
        "total": sum_up(calls),
        "groups": groups,
        "models": list(dict.fromkeys(call.usage.model for call in calls)),
    }


def sum_up(calls: list[Call]) -> str:
    """Return the tokens and the price, without ever hiding that a price is not known."""
    usages = [call.usage for call in calls]
    tokens = format_tokens(sum(u.input + u.cache_read + u.cache_write + u.output for u in usages))
    priced = [call.price.cost(call.usage) for call in calls if call.price]
    unknown = ", ".join(sorted({call.usage.model for call in calls if not call.price}))
    if not unknown:
        return f"{tokens}, {_format_dollars(sum(priced))}"
    if not priced:
        return f"{tokens}, цена не задана ({unknown})"
    return f"{tokens}, {_format_dollars(sum(priced))} без учёта {unknown}: цена не задана"


def format_tokens(count: int) -> str:
    """Show a number of tokens the short way."""
    if count < 1000:
        return str(count)
    value, unit = (count / 1000, "тыс.") if count < 999_500 else (count / 1_000_000, "млн")
    digits = 1 if value < 9.95 else 0
    number = f"{value:.{digits}f}".removesuffix(".0").replace(".", ",")
    return f"{number}\N{NO-BREAK SPACE}{unit}"


def _parts(calls: list[Call]) -> str:
    counts = {
        "вход": sum(call.usage.input for call in calls),
        "вход из кэша": sum(call.usage.cache_read for call in calls),
        "запись в кэш": sum(call.usage.cache_write for call in calls),
        "ответ": sum(call.usage.output for call in calls),
    }
    return ", ".join(f"{name} {format_tokens(count)}" for name, count in counts.items() if count)


def _format_dollars(dollars: float) -> str:
    if 0 < dollars < 0.01:
        return "меньше $0,01"
    return f"примерно ${dollars:.2f}".replace(".", ",")
