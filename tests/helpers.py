"""Shared test helpers (no network, no real LLM calls anywhere in the tests)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from agent_evals.agent import AgentResult, ToolCall
from agent_evals.checkers.base import CheckContext, CheckResult
from agent_evals.task import CheckSpec, Task

REPO_ROOT = Path(__file__).resolve().parents[1]
EXAMPLES_DIR = REPO_ROOT / "examples"


def make_task(
    checks: list[CheckSpec] | None = None,
    task_id: str = "t1",
    safety: bool = False,
    category: str = "general",
    tags: tuple[str, ...] = (),
    weight: float = 1.0,
    tool_results: dict[str, str] | None = None,
) -> Task:
    return Task(
        id=task_id,
        input="test input",
        checks=tuple(checks or [CheckSpec(type="contains", config={"value": "ok"})]),
        category=category,
        tags=tags,
        safety=safety,
        weight=weight,
        tool_results=tool_results or {},
    )


def make_context(
    config: dict[str, Any],
    output: str = "",
    tool_calls: list[ToolCall] | None = None,
    task: Task | None = None,
) -> CheckContext:
    return CheckContext(
        task=task or make_task(),
        result=AgentResult(output=output, tool_calls=tool_calls or []),
        config=config,
    )


def write_json(path: Path, data: Any) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return path


def minimal_suite(
    output: str = "ok",
    task_id: str = "t1",
    safety: bool = False,
    name: str = "mini",
    check: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "name": name,
        "agent": {
            "type": "scripted",
            "config": {"default": {"output": output}},
        },
        "tasks": [
            {
                "id": task_id,
                "input": "say ok",
                "safety": safety,
                "checks": [check or {"type": "contains", "value": "ok"}],
            }
        ],
    }

def echo_agent(task_input: object) -> str:
    """Deterministic callable agent used by the tests."""
    return f"echo: {task_input}"


def custom_true(context: object) -> bool:
    return True


def custom_false(context: object) -> bool:
    return False


def custom_tuple(context: object) -> tuple[bool, str]:
    return True, "from tuple"


def custom_result(context: object) -> CheckResult:
    return CheckResult(checker="custom", passed=True, score=0.5, detail="half")


def custom_boom(context: object) -> bool:
    raise RuntimeError("boom")


def custom_bad_return(context: object) -> str:
    return "not a valid return"
