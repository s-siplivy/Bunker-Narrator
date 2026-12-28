"""What the LLM calls of the games have used and cost."""

import sqlite3
from dataclasses import asdict, dataclass

from app.llm.prices import Price, find_price
from app.llm.provider import Usage
from app.llm.settings import STORIES

# The kinds of stages by the first word of the stage name. A kind may have a model of its own, see
# app/llm/settings.py. The final stage assesses the cards of the final event.
KINDS = {
    "recognition": "recognition",
    "events": "events",
    "assessment": "assessment",
    "final": "assessment",
    "story": STORIES,
}


def stage_kind(stage: str) -> str:
    """Return the kind of a stage by its name."""
    return KINDS[stage.split("_")[0]]


@dataclass(frozen=True)
class Call:
    """One billed answer."""

    session_id: int
    stage: str  # name of a generation stage or "recognition_<zone>"
    usage: Usage
    price: Price | None  # at the time of the call; None when the model has no price


def save_usage(
    conn: sqlite3.Connection, session_id: int, stage: str, usage: Usage, price: Price | None
) -> None:
    """Add one answer to the bill of a session."""
    conn.execute(
        "INSERT INTO llm_usage"
        " (session_id, stage, model, input, cache_read, cache_write, output, price) VALUES"
        " (:session_id, :stage, :model, :input, :cache_read, :cache_write, :output, :price)",
        asdict(usage)
        | {
            "session_id": session_id,
            "stage": stage,
            "price": price.model_dump_json() if price else None,
        },
    )


def load_usage(conn: sqlite3.Connection, session_id: int | None = None) -> list[Call]:
    """Return the billed answers of one session or of all, oldest first."""
    rows = conn.execute(
        "SELECT * FROM llm_usage WHERE ? IS NULL OR session_id = ? ORDER BY id",
        (session_id, session_id),
    )
    return [
        Call(
            row["session_id"],
            row["stage"],
            Usage(*(row[n] for n in ("model", "input", "cache_read", "cache_write", "output"))),
            Price.model_validate_json(row["price"]) if row["price"] else None,
        )
        for row in rows
    ]


def fill_missing_prices(conn: sqlite3.Connection, own: dict[str, Price]) -> None:
    """Give a price to the answers of models that had none until now."""
    models = conn.execute("SELECT DISTINCT model FROM llm_usage WHERE price IS NULL").fetchall()
    for (model,) in models:
        if price := find_price(model, own):
            conn.execute(
                "UPDATE llm_usage SET price = ? WHERE price IS NULL AND model = ?",
                (price.model_dump_json(), model),
            )
