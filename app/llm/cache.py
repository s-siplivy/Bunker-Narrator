"""Cache of recognition answers, so that the same photos are never paid for twice."""

import hashlib
import json
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel

from app.core import db
from app.llm.provider import Provider, Request, ask


def ask_cached[A: BaseModel](
    db_path: Path,
    provider: Provider,
    request: Request[A],
    worth_storing: Callable[[A], bool],
    refresh: bool = False,
) -> A:
    """Return the stored answer to the same request, or ask and store.

    refresh asks in any case and replaces the stored answer.
    """
    key = _cache_key(provider, request)
    if not refresh:
        with db.connect(db_path) as conn:
            row = conn.execute("SELECT answer FROM llm_cache WHERE key = ?", (key,)).fetchone()
        if row:
            return request.answer.model_validate_json(row["answer"])
    answer = ask(provider, request)
    if not worth_storing(answer):
        return answer
    with db.connect(db_path) as conn:
        conn.execute(
            "INSERT OR REPLACE INTO llm_cache (key, answer) VALUES (?, ?)",
            (key, answer.model_dump_json()),
        )
    return answer


def cache_size(db_path: Path) -> tuple[int, int]:
    """Return the number of stored answers and their size in bytes."""
    with db.connect(db_path) as conn:
        row = conn.execute(
            "SELECT count(*), coalesce(sum(length(CAST(answer AS BLOB))), 0) FROM llm_cache"
        ).fetchone()
    return row[0], row[1]


def clear_cache(db_path: Path) -> None:
    """Forget all stored answers."""
    with db.connect(db_path) as conn:
        conn.execute("DELETE FROM llm_cache")


def _cache_key(provider: Provider, request: Request[BaseModel]) -> str:
    parts = [
        provider.name,
        provider.model,
        request.instructions,
        request.data_text,
        request.answer_schema,
        [hashlib.sha256(photo).hexdigest() for photo in request.photos],
    ]
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()
