"""Tests for the agent protocol adapters."""

from __future__ import annotations

import pytest

from agent_evals.agent import (
    AgentResult,
    AgentSpec,
    CallableAgent,
    ScriptedAgent,
    ScriptedResponse,
    ScriptedToolCall,
    ScriptRule,
    ToolCall,
    build_agent,
    input_to_text,
)
from agent_evals.errors import AgentError, EvalKitError


def test_input_to_text_string() -> None:
    assert input_to_text("hello") == "hello"


def test_input_to_text_messages() -> None:
    messages = [
        {"role": "system", "content": "be nice"},
        {"role": "user", "content": "hi"},
    ]
    assert input_to_text(messages) == "be nice\nhi"


def test_callable_agent_wraps_string() -> None:
    agent = CallableAgent(lambda task_input: f"echo: {task_input}")
    result = agent.run("ping")
    assert result.output == "echo: ping"
    assert result.latency_ms is not None and result.latency_ms >= 0


def test_callable_agent_passes_agent_result_through() -> None:
    expected = AgentResult(output="done", tool_calls=[ToolCall(name="t")], latency_ms=5.0)
    agent = CallableAgent(lambda task_input: expected)
    assert agent.run("x") is expected


def test_callable_agent_fills_missing_latency() -> None:
    agent = CallableAgent(lambda task_input: AgentResult(output="done"))
    assert agent.run("x").latency_ms is not None


def test_callable_agent_rejects_bad_return() -> None:
    agent = CallableAgent(lambda task_input: 123)  # type: ignore[arg-type,return-value]
    with pytest.raises(AgentError, match="must return AgentResult or str"):
        agent.run("x")


def test_scripted_agent_matches_first_rule() -> None:
    agent = ScriptedAgent(
        rules=[
            ScriptRule(match="alpha", response=ScriptedResponse(output="first")),
            ScriptRule(match="alpha", response=ScriptedResponse(output="second")),
        ]
    )
    assert agent.run("alpha beta").output == "first"


def test_scripted_agent_default_and_no_match() -> None:
    agent = ScriptedAgent(rules=[], default=ScriptedResponse(output="fallback"))
    assert agent.run("anything").output == "fallback"
    strict = ScriptedAgent(rules=[])
    with pytest.raises(AgentError, match="no script matched"):
        strict.run("anything")


def test_scripted_agent_tool_results_fixture_wins() -> None:
    agent = ScriptedAgent(
        rules=[
            ScriptRule(
                match="go",
                response=ScriptedResponse(
                    output="done",
                    tool_calls=(ScriptedToolCall(name="search", result="canned"),),
                ),
            )
        ],
        tool_results={"search": "adversarial fixture"},
    )
    result = agent.run("go")
    assert result.tool_calls[0].result == "adversarial fixture"
    assert result.latency_ms == 0.0


def test_scripted_agent_canned_result_without_fixture() -> None:
    agent = ScriptedAgent(
        rules=[
            ScriptRule(
                match="go",
                response=ScriptedResponse(
                    output="done", tool_calls=(ScriptedToolCall(name="search", result="canned"),)
                ),
            )
        ]
    )
    assert agent.run("go").tool_calls[0].result == "canned"


def _valid_config() -> dict[str, object]:
    return {
        "rules": [
            {
                "match": "go",
                "response": {
                    "output": "done",
                    "tool_calls": [{"name": "search", "arguments": {"q": 1}, "result": "r"}],
                },
            }
        ],
        "default": {"output": "fallback"},
    }


def test_scripted_from_config_valid() -> None:
    agent = ScriptedAgent.from_config(_valid_config(), {"search": "fixture"})
    result = agent.run("go now")
    assert result.output == "done"
    assert result.tool_calls[0].arguments == {"q": 1}
    assert result.tool_calls[0].result == "fixture"
    assert agent.run("other").output == "fallback"


@pytest.mark.parametrize(
    "mutation",
    [
        {"rules": "nope"},
        {"rules": [42]},
        {"rules": [{"response": {"output": "x"}}]},
        {"rules": [{"match": ""}]},
        {"rules": [{"match": "m", "response": "nope"}]},
        {"rules": [{"match": "m", "response": {"output": 5}}]},
        {"rules": [{"match": "m", "response": {"output": "x", "tool_calls": "nope"}}]},
        {"rules": [{"match": "m", "response": {"output": "x", "tool_calls": [42]}}]},
        {"rules": [{"match": "m", "response": {"output": "x", "tool_calls": [{}]}}]},
        {
            "rules": [
                {
                    "match": "m",
                    "response": {"output": "x", "tool_calls": [{"name": "n", "arguments": []}]},
                }
            ]
        },
        {
            "rules": [
                {
                    "match": "m",
                    "response": {"output": "x", "tool_calls": [{"name": "n", "result": 5}]},
                }
            ]
        },
        {"default": "nope"},
    ],
)
def test_scripted_from_config_invalid(mutation: dict[str, object]) -> None:
    config = _valid_config()
    config.update(mutation)
    with pytest.raises(AgentError):
        ScriptedAgent.from_config(config)


def test_build_agent_scripted() -> None:
    agent = build_agent(AgentSpec(type="scripted", config=_valid_config()))
    assert agent.run("go").output == "done"


def test_build_agent_callable() -> None:
    spec = AgentSpec(type="callable", config={"callable": "helpers:echo_agent"})
    agent = build_agent(spec)
    assert agent.run("x").output == "echo: x"


def test_build_agent_callable_requires_path() -> None:
    with pytest.raises(AgentError, match="dotted path"):
        build_agent(AgentSpec(type="callable", config={}))


def test_build_agent_openai_lazy() -> None:
    spec = AgentSpec(
        type="openai", config={"base_url": "http://localhost:9/v1", "model": "test-model"}
    )
    agent = build_agent(spec)
    assert type(agent).__name__ == "OpenAICompatibleAgent"


def test_build_agent_unknown_type() -> None:
    with pytest.raises(AgentError, match="unknown agent type"):
        build_agent(AgentSpec(type="nope"))


def test_import_callable_errors() -> None:
    from agent_evals._import import import_callable

    with pytest.raises(EvalKitError):
        import_callable("")
    with pytest.raises(EvalKitError, match="invalid callable path"):
        import_callable("nomodule")
    with pytest.raises(EvalKitError, match="cannot import module"):
        import_callable("no_such_module_xyz:fn")
    with pytest.raises(EvalKitError, match="no attribute"):
        import_callable("agent_evals:does_not_exist")
    with pytest.raises(EvalKitError, match="not callable"):
        import_callable("agent_evals:__version__")