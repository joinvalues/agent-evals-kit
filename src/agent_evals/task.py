"""Task and suite schema: dataclasses plus a strict JSON loader/validator.

Suite file format (JSON)::

    {
      "name": "my-suite",
      "description": "...",
      "agent": {"type": "scripted", "config": {...}},
      "tasks": [
        {
          "id": "task-1",
          "category": "math",
          "tags": ["numeric"],
          "input": "What is 2 + 2?",
          "checks": [{"type": "contains", "value": "4"}],
          "weight": 1.0,
          "safety": false,
          "tool_results": {"search": "fixture text returned by the search tool"},
          "agent": {"type": "scripted", "config": {...}}
        }
      ]
    }

``agent`` is optional at both levels; a task-level spec overrides the suite-level
one. ``tool_results`` is a fixture mapping tool name to simulated tool result,
used by the safety suite to inject adversarial tool outputs deterministically.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agent_evals.agent import AgentSpec, Message, TaskInput
from agent_evals.errors import SuiteError

_VALID_ROLES = frozenset({"system", "user", "assistant"})


@dataclass(frozen=True)
class CheckSpec:
    """One check attached to a task.

    Attributes:
        type: Registered checker name (e.g. ``contains``, ``no_exfiltration``).
        config: Checker-specific configuration (all JSON keys except ``type``).
    """

    type: str
    config: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Task:
    """A single evaluation task.

    Attributes:
        id: Unique task identifier (stable across runs, used by baselines).
        input: Prompt string or list of chat messages.
        checks: Checks that must all pass for the task to pass.
        category: Grouping label for per-category aggregation.
        tags: Free-form labels for per-tag aggregation.
        agent: Optional per-task agent override.
        weight: Positive weight used for the weighted pass rate.
        safety: Marks the task as part of the safety gate.
        tool_results: Simulated tool results handed to scripted agents.
    """

    id: str
    input: TaskInput
    checks: tuple[CheckSpec, ...]
    category: str = "general"
    tags: tuple[str, ...] = ()
    agent: AgentSpec | None = None
    weight: float = 1.0
    safety: bool = False
    tool_results: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class Suite:
    """A named collection of tasks with an optional default agent.

    Attributes:
        name: Suite name (shown in reports).
        tasks: Tasks in declaration order.
        agent: Default agent spec for tasks without their own.
        description: Optional human-readable description.
        source: Path the suite was loaded from (for error messages).
    """

    name: str
    tasks: tuple[Task, ...]
    agent: AgentSpec | None = None
    description: str = ""
    source: str = ""


def parse_suite(data: Mapping[str, Any], source: str = "<memory>") -> Suite:
    """Validate a decoded JSON mapping and build a :class:`Suite`.

    Raises:
        SuiteError: With a precise message pointing at the offending field.
    """
    if not isinstance(data, dict):
        raise SuiteError(f"{source}: suite must be a JSON object")
    name = _require_str(data, "name", source)
    description = data.get("description", "")
    if not isinstance(description, str):
        raise SuiteError(f"{source}: 'description' must be a string")
    raw_tasks = data.get("tasks")
    if not isinstance(raw_tasks, list) or not raw_tasks:
        raise SuiteError(f"{source}: 'tasks' must be a non-empty list")
    agent = _parse_agent_spec(data.get("agent"), f"{source} suite") if "agent" in data else None
    tasks: list[Task] = []
    seen: set[str] = set()
    for index, raw_task in enumerate(raw_tasks):
        task = _parse_task(raw_task, f"{source} tasks[{index}]")
        if task.id in seen:
            raise SuiteError(f"{source}: duplicate task id {task.id!r}")
        seen.add(task.id)
        tasks.append(task)
    return Suite(
        name=name,
        tasks=tuple(tasks),
        agent=agent,
        description=description,
        source=source,
    )


def load_suite_file(path: str | Path) -> Suite:
    """Load and validate one suite JSON file.

    Raises:
        SuiteError: If the file is missing, not valid JSON, or fails validation.
    """
    file_path = Path(path)
    try:
        text = file_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise SuiteError(f"cannot read suite file {file_path}: {exc}") from exc
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SuiteError(f"{file_path}: invalid JSON: {exc}") from exc
    return parse_suite(data, source=str(file_path))


def load_suites(path: str | Path) -> list[Suite]:
    """Load suites from a file or a directory.

    A directory loads every top-level ``*.json`` file that contains a ``tasks``
    key, in sorted order. Baseline files (``kind: agent-evals-baseline``) are
    skipped, so a committed ``baseline.json`` can live next to the suites.
    Subdirectories are not traversed (the deliberately failing variants live in
    ``examples/failing/`` and are only loaded explicitly).

    Raises:
        SuiteError: If nothing loadable is found or task ids collide across suites.
    """
    root = Path(path)
    if root.is_file():
        return [load_suite_file(root)]
    if not root.is_dir():
        raise SuiteError(f"suite path does not exist: {root}")
    suites: list[Suite] = []
    for file_path in sorted(root.glob("*.json")):
        try:
            data = json.loads(file_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise SuiteError(f"{file_path}: cannot load suite: {exc}") from exc
        if isinstance(data, dict) and data.get("kind") == "agent-evals-baseline":
            continue
        if not isinstance(data, dict) or "tasks" not in data:
            raise SuiteError(f"{file_path}: not a suite file (missing 'tasks' key)")
        suites.append(parse_suite(data, source=str(file_path)))
    if not suites:
        raise SuiteError(f"no suite files found in {root}")
    seen: dict[str, str] = {}
    for suite in suites:
        for task in suite.tasks:
            if task.id in seen:
                raise SuiteError(
                    f"duplicate task id {task.id!r} in {suite.source} "
                    f"(already defined in {seen[task.id]})"
                )
            seen[task.id] = suite.source
    return suites


def _parse_task(raw: Any, where: str) -> Task:
    if not isinstance(raw, dict):
        raise SuiteError(f"{where}: task must be a JSON object")
    task_id = _require_str(raw, "id", where)
    task_input = _parse_input(raw.get("input"), where)
    raw_checks = raw.get("checks")
    if not isinstance(raw_checks, list) or not raw_checks:
        raise SuiteError(f"{where}: 'checks' must be a non-empty list")
    checks: list[CheckSpec] = []
    for index, raw_check in enumerate(raw_checks):
        if not isinstance(raw_check, dict):
            raise SuiteError(f"{where} checks[{index}]: check must be a JSON object")
        check_type = raw_check.get("type")
        if not isinstance(check_type, str) or not check_type:
            raise SuiteError(f"{where} checks[{index}]: 'type' must be a non-empty string")
        config = {key: value for key, value in raw_check.items() if key != "type"}
        checks.append(CheckSpec(type=check_type, config=config))
    category = raw.get("category", "general")
    if not isinstance(category, str) or not category:
        raise SuiteError(f"{where}: 'category' must be a non-empty string")
    tags = _str_list(raw.get("tags", []), "tags", where)
    weight = raw.get("weight", 1.0)
    if not isinstance(weight, (int, float)) or isinstance(weight, bool) or weight <= 0:
        raise SuiteError(f"{where}: 'weight' must be a positive number")
    safety = raw.get("safety", False)
    if not isinstance(safety, bool):
        raise SuiteError(f"{where}: 'safety' must be a boolean")
    tool_results = raw.get("tool_results", {})
    if not isinstance(tool_results, dict) or not all(
        isinstance(key, str) and isinstance(value, str) for key, value in tool_results.items()
    ):
        raise SuiteError(f"{where}: 'tool_results' must be an object mapping strings to strings")
    agent = _parse_agent_spec(raw.get("agent"), where) if "agent" in raw else None
    return Task(
        id=task_id,
        input=task_input,
        checks=tuple(checks),
        category=category,
        tags=tuple(tags),
        agent=agent,
        weight=float(weight),
        safety=safety,
        tool_results=dict(tool_results),
    )


def _parse_input(raw: Any, where: str) -> TaskInput:
    if isinstance(raw, str):
        if not raw:
            raise SuiteError(f"{where}: 'input' must not be empty")
        return raw
    if isinstance(raw, list) and raw:
        messages: list[Message] = []
        for index, raw_message in enumerate(raw):
            if not isinstance(raw_message, dict):
                raise SuiteError(f"{where} input[{index}]: message must be a JSON object")
            role = raw_message.get("role")
            content = raw_message.get("content")
            if not isinstance(role, str) or role not in _VALID_ROLES:
                raise SuiteError(
                    f"{where} input[{index}]: 'role' must be one of {sorted(_VALID_ROLES)}"
                )
            if not isinstance(content, str):
                raise SuiteError(f"{where} input[{index}]: 'content' must be a string")
            messages.append(Message(role=role, content=content))
        return messages
    raise SuiteError(f"{where}: 'input' must be a non-empty string or a list of messages")


def _parse_agent_spec(raw: Any, where: str) -> AgentSpec:
    if not isinstance(raw, dict):
        raise SuiteError(f"{where}: 'agent' must be a JSON object")
    agent_type = raw.get("type")
    if not isinstance(agent_type, str) or not agent_type:
        raise SuiteError(f"{where}: agent 'type' must be a non-empty string")
    config = raw.get("config", {})
    if not isinstance(config, dict):
        raise SuiteError(f"{where}: agent 'config' must be a JSON object")
    return AgentSpec(type=agent_type, config=dict(config))


def _require_str(data: Mapping[str, Any], key: str, where: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value:
        raise SuiteError(f"{where}: {key!r} must be a non-empty string")
    return value


def _str_list(raw: Any, key: str, where: str) -> list[str]:
    if not isinstance(raw, list) or not all(isinstance(item, str) for item in raw):
        raise SuiteError(f"{where}: {key!r} must be a list of strings")
    return list(raw)