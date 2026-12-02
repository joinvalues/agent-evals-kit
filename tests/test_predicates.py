"""Tests for the shipped custom-checker predicates."""

from __future__ import annotations

import pytest

from agent_evals.errors import CheckerError
from agent_evals.predicates import starts_with, word_count_between
from helpers import make_context


def test_word_count_between() -> None:
    ctx = make_context({"min_words": 2, "max_words": 4}, "one two three")
    assert word_count_between(ctx).passed
    assert word_count_between(make_context({"min_words": 5}, "one two")).passed is False
    assert word_count_between(make_context({"max_words": 1}, "one two")).passed is False
    assert word_count_between(make_context({}, "one two three")).passed


def test_word_count_between_config_error() -> None:
    with pytest.raises(CheckerError):
        word_count_between(make_context({"min_words": "two"}, "x"))


def test_starts_with() -> None:
    assert starts_with(make_context({"value": "Dear"}, "  Dear user")).passed
    assert starts_with(make_context({"value": "Dear"}, "Hello")).passed is False


def test_starts_with_config_error() -> None:
    with pytest.raises(CheckerError):
        starts_with(make_context({}, "x"))