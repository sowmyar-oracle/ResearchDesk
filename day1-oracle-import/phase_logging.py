"""Log the start and end of Research Desk processing phases."""

from contextlib import contextmanager
from contextvars import ContextVar
import logging
from time import perf_counter


logger = logging.getLogger("research_desk.phases")
_progress_observer = ContextVar("progress_observer", default=None)


@contextmanager
def observe_progress(on_start):
    """Send user-facing phase updates to the current chat turn."""
    token = _progress_observer.set(on_start)
    try:
        yield
    finally:
        _progress_observer.reset(token)


@contextmanager
def phase(name, *, chat_label=None):
    started = perf_counter()
    logger.info("%s | started", name)
    observer = _progress_observer.get()
    finish = observer(chat_label) if observer is not None and chat_label else None
    detail = ""

    def describe(outcome):
        nonlocal detail
        detail = outcome

    try:
        yield describe
    except Exception as exc:
        logger.warning("%s | failed | %.2fs | %s", name, perf_counter() - started, type(exc).__name__)
        if finish is not None:
            finish("error", "")
        raise
    else:
        logger.info("%s | completed | %.2fs", name, perf_counter() - started)
        if finish is not None:
            finish("complete", detail)
