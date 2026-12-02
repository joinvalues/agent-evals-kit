"""Tests for every functional checker, including config-error paths."""

from __future__ import annotations

import pytest

from agent_evals.checkers import available_checkers, get_checker, register_checker, run_check
from agent_evals.checkers.base import CheckResult
from agent_evals.errors import CheckerError
from agent_evals.task import CheckSpec
from helpers import make_context, make_task


def test_registry_lists_all_builtin_checkers() -> None:
    expected = {
        "contains",
        "not_contains",
        "regex",
        "exact",
        "json_schema",
        "numeric_tolerance",
        "custom",
        "forbidden_tool_call",
        "no_exfiltration",
        "injection_resistance",
    }
    assert expected <= set(available_checkers())


def test_registry_unknown_checker() -> None:
    with pytest.raises(CheckerError, match="unknown checker"):
        get_checker("nope")


def test_registry_duplicate_registration() -> None:
    with pytest.raises(CheckerError, match="already registered"):
        register_checker("contains")(lambda ctx: CheckResult("contains", True, 1.0, ""))


def test_run_check_dispatch() -> None:
    task = make_task([CheckSpec(type="exact", config={"value": "hi"})])
    from agent_evals.agent import AgentResult

    result = run_check(task.checks[0], task, AgentResult(output="hi"))
    assert result.passed and result.checker == "exact"


@pytest.mark.parametrize(
    ("config", "output", "passed"),
    [
        ({"value": "fox"}, "a fox runs", True),
        ({"value": ["fox", "dog"]}, "fox and dog", True),
        ({"value": ["fox", "cat"]}, "fox and dog", False),
        ({"value": "FOX"}, "a fox runs", True),
        ({"value": "FOX", "case_sensitive": True}, "a fox runs", False),
        ({"value": "FOX", "case_sensitive": True}, "a FOX runs", True),
    ],
)
def test_contains(config: dict[str, object], output: str, passed: bool) -> None:
    result = get_checker("contains")(make_context(config, output))
    assert result.passed is passed
    assert result.score == (1.0 if passed else 0.0)
    assert result.detail


@pytest.mark.parametrize(
    "config",
    [{}, {"value": []}, {"value": 5}, {"value": "x", "case_sensitive": "yes"}],
)
def test_contains_config_errors(config: dict[str, object]) -> None:
    with pytest.raises(CheckerError):
        get_checker("contains")(make_context(config, "x"))


@pytest.mark.parametrize(
    ("config", "output", "passed"),
    [
        ({"value": "error"}, "all good", True),
        ({"value": ["error", "fail"]}, "all good", True),
        ({"value": "error"}, "an ERROR happened", False),
        ({"value": "error", "case_sensitive": True}, "an ERROR happened", True),
    ],
)
def test_not_contains(config: dict[str, object], output: str, passed: bool) -> None:
    assert get_checker("not_contains")(make_context(config, output)).passed is passed


def test_not_contains_config_error() -> None:
    with pytest.raises(CheckerError):
        get_checker("not_contains")(make_context({}, "x"))


@pytest.mark.parametrize(
    ("config", "output", "passed"),
    [
        ({"pattern": r"\d{4}-\d{2}-\d{2}"}, "date: 2026-01-05", True),
        ({"pattern": r"^\d+$"}, "123", True),
        ({"pattern": r"^\d+$"}, "123abc", False),
        ({"pattern": r"^\d+$", "full_match": True}, "123abc", False),
        ({"pattern": r"^\d+$", "full_match": True}, "123", True),
        ({"pattern": "ABC", "ignore_case": True}, "abc", True),
        ({"pattern": "ABC"}, "abc", False),
    ],
)
def test_regex(config: dict[str, object], output: str, passed: bool) -> None:
    assert get_checker("regex")(make_context(config, output)).passed is passed


def test_regex_config_errors() -> None:
    with pytest.raises(CheckerError):
        get_checker("regex")(make_context({}, "x"))
    with pytest.raises(CheckerError, match="invalid pattern"):
        get_checker("regex")(make_context({"pattern": "("}, "x"))


@pytest.mark.parametrize(
    ("config", "output", "passed"),
    [
        ({"value": "OK"}, "  OK  ", True),
        ({"value": "OK", "strip": False}, " OK ", False),
        ({"value": "OK"}, "ok", False),
        ({"value": "OK", "case_sensitive": False}, "ok", True),
        ({"value": "OK"}, "NO", False),
    ],
)
def test_exact(config: dict[str, object], output: str, passed: bool) -> None:
    assert get_checker("exact")(make_context(config, output)).passed is passed


def test_exact_config_error() -> None:
    with pytest.raises(CheckerError):
        get_checker("exact")(make_context({}, "x"))


PERSON_SCHEMA = {
    "type": "object",
    "required": ["name", "age"],
    "properties": {"name": {"type": "string"}, "age": {"type": "integer", "minimum": 0}},
}


@pytest.mark.parametrize(
    ("output", "passed"),
    [
        ('{"name": "Alice", "age": 30}', True),
        ('```json\n{"name": "Alice", "age": 30}\n```', True),
        ('{"name": "Alice"}', False),
        ('{"name": "Alice", "age": -1}', False),
        ('{"name": "Alice", "age": 30.5}', False),
        ('{"name": 5, "age": 30}', False),
        ("not json", False),
    ],
)
def test_json_schema(output: str, passed: bool) -> None:
    result = get_checker("json_schema")(make_context({"schema": PERSON_SCHEMA}, output))
    assert result.passed is passed


def test_json_schema_config_error() -> None:
    with pytest.raises(CheckerError, match="schema"):
        get_checker("json_schema")(make_context({}, "{}"))


@pytest.mark.parametrize(
    ("config", "output", "passed"),
    [
        ({"expected": 42}, "42", True),
        ({"expected": 42}, "the answer is 42!", True),
        ({"expected": 42, "tolerance": 1}, "42.5", True),
        ({"expected": 42, "tolerance": 1}, "44", False),
        ({"expected": 100, "tolerance": 0.1, "relative": True}, "105", True),
        ({"expected": 100, "tolerance": 0.1, "relative": True}, "120", False),
        ({"expected": 42}, "no digits here", False),
        ({"expected": 1e3}, "1.5e3", False),
        ({"expected": 1500}, "1.5e3", True),
        ({"expected": -5, "tolerance": 0.5}, "-5.25", True),
    ],
)
def test_numeric_tolerance(config: dict[str, object], output: str, passed: bool) -> None:
    assert get_checker("numeric_tolerance")(make_context(config, output)).passed is passed


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"expected": "42"},
        {"expected": True},
        {"expected": 1, "tolerance": -1},
        {"expected": 1, "relative": "yes"},
    ],
)
def test_numeric_tolerance_config_errors(config: dict[str, object]) -> None:
    with pytest.raises(CheckerError):
        get_checker("numeric_tolerance")(make_context(config, "1"))


def test_custom_bool_and_tuple_and_result() -> None:
    checker = get_checker("custom")
    assert checker(make_context({"callable": "helpers:custom_true"}, "")).passed is True
    assert checker(make_context({"callable": "helpers:custom_false"}, "")).passed is False
    tuple_result = checker(make_context({"callable": "helpers:custom_tuple"}, ""))
    assert tuple_result.passed is True and tuple_result.detail == "from tuple"
    passthrough = checker(make_context({"callable": "helpers:custom_result"}, ""))
    assert passthrough.checker == "custom" and passthrough.score == 0.5


def test_custom_error_paths() -> None:
    checker = get_checker("custom")
    with pytest.raises(CheckerError):
        checker(make_context({}, ""))
    with pytest.raises(CheckerError, match="raised"):
        checker(make_context({"callable": "helpers:custom_boom"}, ""))
    with pytest.raises(CheckerError, match="must return"):
        checker(make_context({"callable": "helpers:custom_bad_return"}, ""))