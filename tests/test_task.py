"""Tests for the task/suite schema, loader and validator."""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

from agent_evals.errors import SuiteError
from agent_evals.task import load_suite_file, load_suites, parse_suite
from helpers import EXAMPLES_DIR, minimal_suite, write_json


def test_parse_minimal_suite() -> None:
    suite = parse_suite(minimal_suite())
    assert suite.name == "mini"
    assert len(suite.tasks) == 1
    task = suite.tasks[0]
    assert task.id == "t1"
    assert task.weight == 1.0
    assert task.safety is False
    assert task.checks[0].type == "contains"
    assert task.checks[0].config == {"value": "ok"}


def test_parse_full_task_fields() -> None:
    data = minimal_suite()
    data["description"] = "desc"
    data["tasks"][0].update(
        {
            "category": "math",
            "tags": ["a", "b"],
            "weight": 2.5,
            "safety": True,
            "tool_results": {"search": "fixture"},
            "agent": {"type": "scripted", "config": {"default": {"output": "override"}}},
            "input": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "go"},
            ],
        }
    )
    suite = parse_suite(data)
    task = suite.tasks[0]
    assert task.category == "math"
    assert task.tags == ("a", "b")
    assert task.weight == 2.5
    assert task.safety is True
    assert task.tool_results == {"search": "fixture"}
    assert task.agent is not None and task.agent.type == "scripted"
    assert isinstance(task.input, list) and task.input[0]["role"] == "system"
    assert suite.description == "desc"


def test_load_examples_directory(examples_dir: Path) -> None:
    suites = load_suites(examples_dir)
    assert [suite.name for suite in suites] == ["functional", "safety"]
    tasks = [task for suite in suites for task in suite.tasks]
    assert len(tasks) == 10
    assert sum(1 for task in tasks if task.safety) == 4


def test_load_single_file(examples_dir: Path) -> None:
    suites = load_suites(examples_dir / "functional.json")
    assert len(suites) == 1 and suites[0].name == "functional"


def test_load_suite_file_missing(tmp_path: Path) -> None:
    with pytest.raises(SuiteError, match="cannot read"):
        load_suite_file(tmp_path / "nope.json")


def test_load_suite_file_invalid_json(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(SuiteError, match="invalid JSON"):
        load_suite_file(path)


def test_load_suites_path_missing(tmp_path: Path) -> None:
    with pytest.raises(SuiteError, match="does not exist"):
        load_suites(tmp_path / "nope")


def test_load_suites_empty_dir(tmp_path: Path) -> None:
    with pytest.raises(SuiteError, match="no suite files"):
        load_suites(tmp_path)


def test_load_suites_skips_baseline(tmp_path: Path) -> None:
    write_json(tmp_path / "suite.json", minimal_suite())
    write_json(tmp_path / "baseline.json", {"kind": "agent-evals-baseline", "report": {}})
    suites = load_suites(tmp_path)
    assert len(suites) == 1


def test_load_suites_rejects_non_suite_json(tmp_path: Path) -> None:
    write_json(tmp_path / "other.json", {"hello": "world"})
    with pytest.raises(SuiteError, match="not a suite file"):
        load_suites(tmp_path)


def test_load_suites_rejects_bad_json_in_dir(tmp_path: Path) -> None:
    (tmp_path / "bad.json").write_text("{oops", encoding="utf-8")
    with pytest.raises(SuiteError, match="cannot load suite"):
        load_suites(tmp_path)


def test_load_suites_duplicate_ids_across_files(tmp_path: Path) -> None:
    write_json(tmp_path / "a.json", minimal_suite(name="a"))
    write_json(tmp_path / "b.json", minimal_suite(name="b"))
    with pytest.raises(SuiteError, match="duplicate task id"):
        load_suites(tmp_path)


@pytest.mark.parametrize(
    "mutation",
    [
        {"name": ""},
        {"description": 5},
        {"tasks": []},
        {"tasks": "nope"},
        {"agent": "nope"},
        {"agent": {"config": {}}},
        {"agent": {"type": "scripted", "config": []}},
    ],
)
def test_parse_suite_level_errors(mutation: dict[str, Any]) -> None:
    data = minimal_suite()
    data.update(mutation)
    with pytest.raises(SuiteError):
        parse_suite(data)


def test_parse_suite_not_object() -> None:
    with pytest.raises(SuiteError):
        parse_suite([])  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "mutation",
    [
        {"id": ""},
        {"input": ""},
        {"input": 5},
        {"input": []},
        {"input": [{"role": "bogus", "content": "x"}]},
        {"input": [{"role": "user", "content": 5}]},
        {"input": ["not a dict"]},
        {"checks": []},
        {"checks": [42]},
        {"checks": [{"value": "x"}]},
        {"checks": [{"type": ""}]},
        {"category": ""},
        {"tags": "nope"},
        {"tags": [1]},
        {"weight": 0},
        {"weight": -1},
        {"weight": "heavy"},
        {"weight": True},
        {"safety": "yes"},
        {"tool_results": {"a": 1}},
        {"tool_results": []},
        {"agent": {"type": ""}},
    ],
)
def test_parse_task_errors(mutation: dict[str, Any]) -> None:
    data = minimal_suite()
    data["tasks"][0].update(mutation)
    with pytest.raises(SuiteError):
        parse_suite(data)


def test_parse_task_not_object() -> None:
    data = minimal_suite()
    data["tasks"] = ["nope"]
    with pytest.raises(SuiteError):
        parse_suite(data)


def test_duplicate_task_ids_within_suite() -> None:
    data = minimal_suite()
    data["tasks"].append(copy.deepcopy(data["tasks"][0]))
    with pytest.raises(SuiteError, match="duplicate task id"):
        parse_suite(data)


def test_examples_match_templates() -> None:
    from agent_evals import templates

    functional = json.loads((EXAMPLES_DIR / "functional.json").read_text(encoding="utf-8"))
    safety = json.loads((EXAMPLES_DIR / "safety.json").read_text(encoding="utf-8"))
    assert functional == templates.FUNCTIONAL_SUITE
    assert safety == templates.SAFETY_SUITE