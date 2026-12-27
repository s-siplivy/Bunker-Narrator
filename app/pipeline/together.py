"""Several LLM requests at the same time."""

from collections.abc import Callable, Iterator, Mapping
from queue import SimpleQueue
from threading import Thread

from app.llm.errors import RateLimitedError


def run_together[K, R](tasks: Mapping[K, Callable[[], R]]) -> Iterator[tuple[K, R | Exception]]:
    """Run every task in a thread of its own and yield results or errors as they come.

    A task that hits the rate limit gets a second chance when all others are done: asked one after
    another, the requests might have stayed below the limit.
    """
    finished: SimpleQueue[tuple[K, R | BaseException]] = SimpleQueue()

    def run(key: K) -> None:
        try:
            finished.put((key, tasks[key]()))
        except BaseException as error:
            finished.put((key, error))

    for key in tasks:
        # Not a ThreadPoolExecutor: the app could not exit before its threads have finished.
        Thread(target=run, args=(key,), name=f"request-{key}", daemon=True).start()
    limited = []
    for _ in tasks:
        key, result = finished.get()
        if isinstance(result, RateLimitedError) and len(tasks) > 1:
            limited.append(key)
            continue
        if isinstance(result, BaseException) and not isinstance(result, Exception):
            raise result
        yield key, result
    for key in limited:
        try:
            result = tasks[key]()
        except Exception as error:
            result = error
        yield key, result
