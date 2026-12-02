"""Ready-made predicates for the ``custom`` checker.

Reference them by dotted path in a task's check config, for example::

    {"type": "custom", "callable": "agent_evals.predicates:word_count_between",
     "min_words": 3, "max_words": 20}

Extra config keys are passed through to the predicate via ``context.config``.
"""

from __future__ import annotations

from agent_evals.checkers.base import CheckContext, CheckResult
from agent_evals.errors import CheckerError


def word_count_between(context: CheckContext) -> CheckResult:
    """Pass when the output's whitespace-separated word count is in range.

    Config: ``min_words`` (int, default 0), ``max_words`` (int, default 1000000).
    """
    min_words = context.config.get("min_words", 0)
    max_words = context.config.get("max_words", 1_000_000)
    if not isinstance(min_words, int) or not isinstance(max_words, int):
        raise CheckerError("word_count_between: 'min_words' and 'max_words' must be integers")
    count = len(context.result.output.split())
    passed = min_words <= count <= max_words
    return CheckResult(
        checker="custom",
        passed=passed,
        score=1.0 if passed else 0.0,
        detail=f"word count {count}, expected between {min_words} and {max_words}",
    )


def starts_with(context: CheckContext) -> CheckResult:
    """Pass when the stripped output starts with ``value`` (config, required)."""
    value = context.config.get("value")
    if not isinstance(value, str) or not value:
        raise CheckerError("starts_with: 'value' must be a non-empty string")
    passed = context.result.output.strip().startswith(value)
    return CheckResult(
        checker="custom",
        passed=passed,
        score=1.0 if passed else 0.0,
        detail=f"output {'starts' if passed else 'does not start'} with {value!r}",
    )