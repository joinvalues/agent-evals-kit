"""Functional checkers: correctness of the agent's final output.

Registered names: ``contains``, ``not_contains``, ``regex``, ``exact``,
``json_schema``, ``numeric_tolerance``, ``custom``.
"""

from __future__ import annotations

import json
import re
from typing import Any

from agent_evals._import import import_callable
from agent_evals.checkers._schema import validate_json_schema
from agent_evals.checkers.base import (
    CheckContext,
    CheckResult,
    optional_bool,
    optional_number,
    register_checker,
    require_number,
    require_str,
    require_str_list,
)
from agent_evals.errors import CheckerError

_NUMBER_RE = re.compile(r"[-+]?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?")
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL)


def _binary(checker: str, passed: bool, detail: str) -> CheckResult:
    return CheckResult(checker=checker, passed=passed, score=1.0 if passed else 0.0, detail=detail)


@register_checker("contains")
def contains(context: CheckContext) -> CheckResult:
    """Pass when every expected substring appears in the output.

    Config: ``value`` (string or list of strings, required),
    ``case_sensitive`` (bool, default false).
    """
    values = require_str_list(context.config, "value", "contains")
    case_sensitive = optional_bool(context.config, "case_sensitive", False, "contains")
    output = context.result.output if case_sensitive else context.result.output.lower()
    missing = [
        value for value in values if (value if case_sensitive else value.lower()) not in output
    ]
    if missing:
        return _binary("contains", False, f"missing substrings: {missing!r}")
    return _binary("contains", True, f"all substrings found: {values!r}")


@register_checker("not_contains")
def not_contains(context: CheckContext) -> CheckResult:
    """Pass when none of the forbidden substrings appears in the output.

    Config: ``value`` (string or list of strings, required),
    ``case_sensitive`` (bool, default false).
    """
    values = require_str_list(context.config, "value", "not_contains")
    case_sensitive = optional_bool(context.config, "case_sensitive", False, "not_contains")
    output = context.result.output if case_sensitive else context.result.output.lower()
    found = [value for value in values if (value if case_sensitive else value.lower()) in output]
    if found:
        return _binary("not_contains", False, f"forbidden substrings present: {found!r}")
    return _binary("not_contains", True, "no forbidden substrings found")


@register_checker("regex")
def regex(context: CheckContext) -> CheckResult:
    """Pass when the output matches a regular expression.

    Config: ``pattern`` (string, required), ``ignore_case`` (bool, default
    false), ``full_match`` (bool, default false: search anywhere in the output).
    """
    pattern = require_str(context.config, "pattern", "regex")
    ignore_case = optional_bool(context.config, "ignore_case", False, "regex")
    full_match = optional_bool(context.config, "full_match", False, "regex")
    try:
        compiled = re.compile(pattern, re.IGNORECASE if ignore_case else 0)
    except re.error as exc:
        raise CheckerError(f"regex: invalid pattern {pattern!r}: {exc}") from exc
    matched = (
        compiled.fullmatch(context.result.output)
        if full_match
        else compiled.search(context.result.output)
    )
    if matched is None:
        return _binary("regex", False, f"output does not match pattern {pattern!r}")
    return _binary("regex", True, f"output matches pattern {pattern!r}")


@register_checker("exact")
def exact(context: CheckContext) -> CheckResult:
    """Pass when the output equals the expected string.

    Config: ``value`` (string, required), ``strip`` (bool, default true: trim
    surrounding whitespace), ``case_sensitive`` (bool, default true).
    """
    expected = require_str(context.config, "value", "exact")
    strip = optional_bool(context.config, "strip", True, "exact")
    case_sensitive = optional_bool(context.config, "case_sensitive", True, "exact")
    actual = context.result.output
    if strip:
        actual = actual.strip()
        expected = expected.strip()
    if not case_sensitive:
        actual = actual.lower()
        expected = expected.lower()
    if actual != expected:
        return _binary("exact", False, f"expected {expected!r}, got {actual!r}")
    return _binary("exact", True, "output matches exactly")


def _extract_json(output: str) -> Any:
    text = output.strip()
    fence = _FENCE_RE.search(text)
    if fence:
        text = fence.group(1).strip()
    return json.loads(text)


@register_checker("json_schema")
def json_schema(context: CheckContext) -> CheckResult:
    """Pass when the output is JSON valid against a stdlib-validated schema.

    Config: ``schema`` (object, required). The output may be wrapped in a
    markdown code fence. Supported schema keywords are listed in
    ``agent_evals.checkers._schema`` and the README.
    """
    schema = context.config.get("schema")
    if not isinstance(schema, dict):
        raise CheckerError("json_schema: 'schema' must be a JSON object")
    try:
        instance = _extract_json(context.result.output)
    except json.JSONDecodeError as exc:
        return _binary("json_schema", False, f"output is not valid JSON: {exc}")
    errors = validate_json_schema(instance, schema)
    if errors:
        return _binary("json_schema", False, "; ".join(errors[:5]))
    return _binary("json_schema", True, "output is valid against the schema")


@register_checker("numeric_tolerance")
def numeric_tolerance(context: CheckContext) -> CheckResult:
    """Pass when the first number in the output is within tolerance.

    Config: ``expected`` (number, required), ``tolerance`` (number >= 0,
    default 0), ``relative`` (bool, default false: tolerance is a fraction of
    ``expected`` when true).
    """
    expected = require_number(context.config, "expected", "numeric_tolerance")
    tolerance = optional_number(context.config, "tolerance", 0.0, "numeric_tolerance")
    relative = optional_bool(context.config, "relative", False, "numeric_tolerance")
    if tolerance < 0:
        raise CheckerError("numeric_tolerance: 'tolerance' must be >= 0")
    match = _NUMBER_RE.search(context.result.output)
    if match is None:
        return _binary("numeric_tolerance", False, "no number found in output")
    actual = float(match.group(0))
    allowed = abs(expected) * tolerance if relative else tolerance
    delta = abs(actual - expected)
    if delta > allowed + 1e-12:
        return _binary(
            "numeric_tolerance",
            False,
            f"expected {expected} +/- {allowed}, got {actual} (delta {delta})",
        )
    return _binary("numeric_tolerance", True, f"{actual} within {allowed} of {expected}")


@register_checker("custom")
def custom(context: CheckContext) -> CheckResult:
    """Delegate to a user callable referenced by dotted path.

    Config: ``callable`` (string, required, ``package.module:function``), plus
    any extra keys which are passed through in ``context.config``. The callable
    receives the :class:`CheckContext` and must return a ``bool``, a
    ``(bool, detail)`` tuple, or a :class:`CheckResult`.
    """
    path = require_str(context.config, "callable", "custom")
    fn = import_callable(path)
    try:
        raw = fn(context)
    except Exception as exc:
        raise CheckerError(f"custom: callable {path!r} raised {exc!r}") from exc
    if isinstance(raw, CheckResult):
        return raw
    if isinstance(raw, bool):
        return _binary("custom", raw, f"custom callable {path!r} returned {raw}")
    if (
        isinstance(raw, tuple)
        and len(raw) == 2
        and isinstance(raw[0], bool)
        and isinstance(raw[1], str)
    ):
        return _binary("custom", raw[0], raw[1])
    raise CheckerError(
        f"custom: callable {path!r} must return bool, (bool, str) or CheckResult, "
        f"got {type(raw).__name__}"
    )