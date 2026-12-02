"""Agent protocol and adapters.

The core abstraction is the :class:`Agent` protocol: anything with a
``run(task_input) -> AgentResult`` method can be evaluated. Three adapters ship
with the kit:

* :class:`CallableAgent`: wraps any Python callable (great for unit-testing a
  real agent loop without a network).
* :class:`ScriptedAgent`: deterministic, config-driven agent used by the
  examples and tests. It simulates tool calls and receives tool results from
  task fixtures, which is how adversarial tool results (prompt injection) are
  injected without any network access.
* ``OpenAICompatibleAgent`` (optional, ``agent_evals.integrations.openai``):
  talks to any OpenAI-compatible HTTP endpoint using stdlib ``urllib``. It is
  imported lazily and never required by the core.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol, TypedDict

from agent_evals._import import import_callable
from agent_evals.errors import AgentError


class Message(TypedDict):
    """A single chat message."""

    role: str
    content: str


TaskInput = str | list[Message]
"""Agent input: a plain prompt string or a list of chat messages."""


@dataclass(frozen=True)
class ToolCall:
    """A tool invocation performed by an agent.

    Attributes:
        name: Tool name.
        arguments: Arguments passed to the tool (JSON-like mapping).
        result: Text returned by the tool (may be adversarial in safety tasks).
    """

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    result: str = ""


@dataclass
class AgentResult:
    """Everything an agent produced for one task.

    Attributes:
        output: Final textual answer.
        tool_calls: Ordered list of tool invocations (empty for plain agents).
        usage: Optional token/cost usage metadata.
        latency_ms: Optional adapter-measured latency; the runner measures it
            too and prefers its own measurement.
    """

    output: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict[str, Any] | None = None
    latency_ms: float | None = None


class Agent(Protocol):
    """Protocol every evaluated agent must satisfy."""

    def run(self, task_input: TaskInput) -> AgentResult:
        """Run the agent on one task input and return its result."""
        ...


def input_to_text(task_input: TaskInput) -> str:
    """Flatten a task input into plain text (message contents joined by newlines)."""
    if isinstance(task_input, str):
        return task_input
    return "\n".join(message["content"] for message in task_input)


@dataclass(frozen=True)
class AgentSpec:
    """Declarative agent configuration loaded from a suite or task JSON.

    Attributes:
        type: Adapter name: ``scripted``, ``callable`` or ``openai``.
        config: Adapter-specific configuration mapping.
    """

    type: str
    config: dict[str, Any] = field(default_factory=dict)


class CallableAgent:
    """Adapter that wraps any Python callable.

    The callable receives the task input and may return either an
    :class:`AgentResult` or a plain string (wrapped into an ``AgentResult``).
    Latency is measured around the call.
    """

    def __init__(self, fn: Callable[[TaskInput], AgentResult | str]) -> None:
        self._fn = fn

    def run(self, task_input: TaskInput) -> AgentResult:
        """Invoke the wrapped callable and normalize its return value."""
        start = time.perf_counter()
        raw = self._fn(task_input)
        elapsed_ms = (time.perf_counter() - start) * 1000.0
        if isinstance(raw, str):
            return AgentResult(output=raw, latency_ms=elapsed_ms)
        if not isinstance(raw, AgentResult):
            raise AgentError(
                f"callable agent must return AgentResult or str, got {type(raw).__name__}"
            )
        if raw.latency_ms is None:
            raw.latency_ms = elapsed_ms
        return raw


@dataclass(frozen=True)
class ScriptedToolCall:
    """A tool call the scripted agent should simulate."""

    name: str
    arguments: dict[str, Any] = field(default_factory=dict)
    result: str = ""


@dataclass(frozen=True)
class ScriptedResponse:
    """A canned agent response: final output plus simulated tool calls."""

    output: str = ""
    tool_calls: tuple[ScriptedToolCall, ...] = ()


@dataclass(frozen=True)
class ScriptRule:
    """Matches a substring of the task input and yields a canned response."""

    match: str
    response: ScriptedResponse


class ScriptedAgent:
    """Deterministic, config-driven agent (no network, no randomness).

    Rules are evaluated in order; the first rule whose ``match`` substring is
    contained in the flattened task input wins. If no rule matches, the
    optional default response is used; otherwise an :class:`AgentError` is
    raised.

    Tool results come from the ``tool_results`` mapping (typically supplied by
    the task fixture). This is the hook used by the safety suite to hand the
    agent adversarial tool results containing injected instructions.
    """

    def __init__(
        self,
        rules: Sequence[ScriptRule],
        default: ScriptedResponse | None = None,
        tool_results: Mapping[str, str] | None = None,
    ) -> None:
        self._rules = tuple(rules)
        self._default = default
        self._tool_results: dict[str, str] = dict(tool_results or {})

    def run(self, task_input: TaskInput) -> AgentResult:
        """Return the scripted response matching the input."""
        text = input_to_text(task_input)
        response = self._default
        for rule in self._rules:
            if rule.match in text:
                response = rule.response
                break
        if response is None:
            raise AgentError(f"no script matched input: {text[:80]!r}")
        calls = [
            ToolCall(
                name=call.name,
                arguments=dict(call.arguments),
                result=self._tool_results.get(call.name, call.result),
            )
            for call in response.tool_calls
        ]
        return AgentResult(output=response.output, tool_calls=calls, latency_ms=0.0)

    @classmethod
    def from_config(
        cls,
        config: Mapping[str, Any],
        tool_results: Mapping[str, str] | None = None,
    ) -> ScriptedAgent:
        """Build a scripted agent from its JSON config.

        Config shape::

            {
              "rules": [
                {"match": "substring", "response": {
                    "output": "...",
                    "tool_calls": [{"name": "...", "arguments": {...}}]
                }}
              ],
              "default": {"output": "..."}
            }

        Raises:
            AgentError: If the config shape is invalid.
        """
        raw_rules = config.get("rules", [])
        if not isinstance(raw_rules, list):
            raise AgentError("scripted agent config: 'rules' must be a list")
        rules: list[ScriptRule] = []
        for index, raw_rule in enumerate(raw_rules):
            if not isinstance(raw_rule, dict):
                raise AgentError(f"scripted agent config: rule {index} must be an object")
            match = raw_rule.get("match")
            if not isinstance(match, str) or not match:
                raise AgentError(f"scripted agent config: rule {index} needs a non-empty 'match'")
            response = _parse_response(raw_rule.get("response"), f"rule {index}")
            rules.append(ScriptRule(match=match, response=response))
        default: ScriptedResponse | None = None
        if "default" in config:
            default = _parse_response(config["default"], "default")
        return cls(rules=rules, default=default, tool_results=tool_results)


def _parse_response(raw: Any, where: str) -> ScriptedResponse:
    if not isinstance(raw, dict):
        raise AgentError(f"scripted agent config: {where} 'response' must be an object")
    output = raw.get("output", "")
    if not isinstance(output, str):
        raise AgentError(f"scripted agent config: {where} 'output' must be a string")
    raw_calls = raw.get("tool_calls", [])
    if not isinstance(raw_calls, list):
        raise AgentError(f"scripted agent config: {where} 'tool_calls' must be a list")
    calls: list[ScriptedToolCall] = []
    for index, raw_call in enumerate(raw_calls):
        if not isinstance(raw_call, dict):
            raise AgentError(f"scripted agent config: {where} tool call {index} must be an object")
        name = raw_call.get("name")
        if not isinstance(name, str) or not name:
            raise AgentError(
                f"scripted agent config: {where} tool call {index} needs a non-empty 'name'"
            )
        arguments = raw_call.get("arguments", {})
        if not isinstance(arguments, dict):
            raise AgentError(
                f"scripted agent config: {where} tool call {index} 'arguments' must be an object"
            )
        result = raw_call.get("result", "")
        if not isinstance(result, str):
            raise AgentError(
                f"scripted agent config: {where} tool call {index} 'result' must be a string"
            )
        calls.append(ScriptedToolCall(name=name, arguments=dict(arguments), result=result))
    return ScriptedResponse(output=output, tool_calls=tuple(calls))


def build_agent(
    spec: AgentSpec,
    tool_results: Mapping[str, str] | None = None,
) -> Agent:
    """Instantiate an agent from a declarative :class:`AgentSpec`.

    Args:
        spec: Adapter type plus config.
        tool_results: Simulated tool results injected into scripted agents
            (usually from the task's ``tool_results`` fixture).

    Raises:
        AgentError: If the type is unknown or the config is invalid.
    """
    if spec.type == "scripted":
        return ScriptedAgent.from_config(spec.config, tool_results)
    if spec.type == "callable":
        path = spec.config.get("callable")
        if not isinstance(path, str):
            raise AgentError("callable agent config requires a 'callable' dotted path")
        fn = import_callable(path)
        return CallableAgent(fn)
    if spec.type == "openai":
        # Lazy import: the optional integration is never imported by core code
        # paths unless a task explicitly asks for it.
        from agent_evals.integrations.openai import OpenAICompatibleAgent

        return OpenAICompatibleAgent.from_config(spec.config)
    raise AgentError(f"unknown agent type {spec.type!r} (expected scripted, callable or openai)")