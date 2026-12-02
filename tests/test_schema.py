"""Tests for the stdlib JSON Schema validator subset."""

from __future__ import annotations

from typing import Any

import pytest

from agent_evals.checkers._schema import validate_json_schema


@pytest.mark.parametrize(
    ("instance", "schema"),
    [
        ({"a": 1}, {"type": "object"}),
        ([1, 2], {"type": "array"}),
        ("x", {"type": "string"}),
        (True, {"type": "boolean"}),
        (None, {"type": "null"}),
        (1.5, {"type": "number"}),
        (2, {"type": "integer"}),
        (2, {"type": ["integer", "null"]}),
        (None, {"type": ["integer", "null"]}),
        ("x", True),
        ("x", {}),
        ("x", {"type": "unknown-type"}),
        ("red", {"enum": ["red", "blue"]}),
        (5, {"const": 5}),
        ("abc", {"minLength": 2, "maxLength": 4}),
        ("abc", {"pattern": "^a"}),
        (5, {"minimum": 5, "maximum": 5}),
        (5, {"exclusiveMinimum": 4, "exclusiveMaximum": 6}),
        ([1, 2], {"minItems": 1, "maxItems": 3}),
        ([1, 2], {"items": {"type": "integer"}}),
        ({"a": 1}, {"properties": {"a": {"type": "integer"}}}),
        ({"a": 1, "b": "x"}, {"properties": {"a": {}}, "additionalProperties": {"type": "string"}}),
        ({"a": {"b": 1}}, {"properties": {"a": {"type": "object", "required": ["b"]}}}),
    ],
)
def test_valid(instance: Any, schema: Any) -> None:
    assert validate_json_schema(instance, schema) == []


@pytest.mark.parametrize(
    ("instance", "schema"),
    [
        (1, {"type": "string"}),
        (True, {"type": "integer"}),
        (True, {"type": "number"}),
        (1.5, {"type": "integer"}),
        (None, {"type": "string"}),
        ("x", False),
        ("green", {"enum": ["red"]}),
        (6, {"const": 5}),
        ("a", {"minLength": 2}),
        ("abcde", {"maxLength": 4}),
        ("abc", {"pattern": "^z"}),
        (4, {"minimum": 5}),
        (6, {"maximum": 5}),
        (4, {"exclusiveMinimum": 4}),
        (6, {"exclusiveMaximum": 6}),
        ([], {"minItems": 1}),
        ([1, 2, 3], {"maxItems": 2}),
        ([1, "x"], {"items": {"type": "integer"}}),
        ({}, {"required": ["a"]}),
        ({"a": "x"}, {"properties": {"a": {"type": "integer"}}}),
        ({"a": 1, "b": 2}, {"properties": {"a": {}}, "additionalProperties": False}),
        ({"a": 1, "b": 2}, {"properties": {"a": {}}, "additionalProperties": {"type": "string"}}),
        ({"a": {}}, {"properties": {"a": {"required": ["b"]}}}),
        ("x", 5),
    ],
)
def test_invalid(instance: Any, schema: Any) -> None:
    errors = validate_json_schema(instance, schema)
    assert errors
    assert all(error.startswith("$") for error in errors)


def test_error_paths_are_nested() -> None:
    schema = {"properties": {"a": {"properties": {"b": {"type": "integer"}}}}}
    errors = validate_json_schema({"a": {"b": "x"}}, schema)
    assert errors == ["$.a.b: expected type 'integer', got str"]