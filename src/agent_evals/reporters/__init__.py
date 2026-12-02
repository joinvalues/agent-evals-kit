"""Reporters: render an :class:`~agent_evals.runner.EvalReport` in various formats.

Built-in reporters: ``console`` (stdlib table), ``json``, ``junit`` (CI XML),
``markdown`` (PR/README summary). A reporter is any callable
``(EvalReport) -> str``; register more with :func:`register_reporter`.
"""

from __future__ import annotations

from collections.abc import Callable

from agent_evals.errors import ReportError
from agent_evals.reporters import console, json_reporter, junit, markdown
from agent_evals.runner import EvalReport

ReporterFn = Callable[[EvalReport], str]

_REPORTERS: dict[str, ReporterFn] = {
    "console": console.render,
    "json": json_reporter.render,
    "junit": junit.render,
    "markdown": markdown.render,
}


def register_reporter(name: str, fn: ReporterFn) -> None:
    """Register a custom reporter under ``name``.

    Raises:
        ReportError: If the name is already registered.
    """
    if name in _REPORTERS:
        raise ReportError(f"reporter {name!r} is already registered")
    _REPORTERS[name] = fn


def get_reporter(name: str) -> ReporterFn:
    """Look up a reporter by name.

    Raises:
        ReportError: If the name is unknown (message lists available names).
    """
    try:
        return _REPORTERS[name]
    except KeyError:
        available = ", ".join(sorted(_REPORTERS))
        raise ReportError(f"unknown reporter {name!r} (available: {available})") from None


def available_reporters() -> list[str]:
    """Return the sorted list of registered reporter names."""
    return sorted(_REPORTERS)


__all__ = [
    "ReporterFn",
    "available_reporters",
    "console",
    "get_reporter",
    "json_reporter",
    "junit",
    "markdown",
    "register_reporter",
]