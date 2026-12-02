"""Tests for the optional OpenAI-compatible adapter (urlopen is always mocked)."""

from __future__ import annotations

import io
import json
import urllib.error
from typing import Any

import pytest

from agent_evals.agent import AgentSpec, build_agent
from agent_evals.errors import AgentError
from agent_evals.integrations.openai import OpenAICompatibleAgent


class _FakeResponse(io.BytesIO):
    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()


def _body(content: str = "hello", **extra: Any) -> bytes:
    payload: dict[str, Any] = {"choices": [{"message": {"content": content}}]}
    payload.update(extra)
    return json.dumps(payload).encode("utf-8")


def _agent() -> OpenAICompatibleAgent:
    return OpenAICompatibleAgent(base_url="http://localhost:9/v1/", model="test-model")


def test_run_success(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_urlopen(request: Any, timeout: float = 0) -> _FakeResponse:
        captured["url"] = request.full_url
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["headers"] = dict(request.headers)
        return _FakeResponse(
            _body("hi there", usage={"prompt_tokens": 3, "completion_tokens": 2})
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    result = _agent().run("ping")
    assert result.output == "hi there"
    assert result.usage == {"prompt_tokens": 3, "completion_tokens": 2}
    assert result.latency_ms is not None
    assert captured["url"] == "http://localhost:9/v1/chat/completions"
    assert captured["payload"]["model"] == "test-model"
    assert captured["payload"]["messages"] == [{"role": "user", "content": "ping"}]


def test_run_with_messages_system_prompt_and_auth(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    def fake_urlopen(request: Any, timeout: float = 0) -> _FakeResponse:
        captured["payload"] = json.loads(request.data.decode("utf-8"))
        captured["auth"] = request.headers.get("Authorization")
        return _FakeResponse(_body())

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    agent = OpenAICompatibleAgent(
        base_url="http://localhost:9/v1",
        model="m",
        api_key="sk-test",
        system_prompt="be brief",
    )
    agent.run([{"role": "user", "content": "go"}])
    assert captured["auth"] == "Bearer sk-test"
    assert captured["payload"]["messages"][0] == {"role": "system", "content": "be brief"}


def test_run_parses_tool_calls(monkeypatch: pytest.MonkeyPatch) -> None:
    body = {
        "choices": [
            {
                "message": {
                    "content": None,
                    "tool_calls": [
                        {"function": {"name": "search", "arguments": '{"q": "x"}'}},
                        {"function": {"name": "bad", "arguments": "not json"}},
                        {"function": {"name": "listy", "arguments": "[1, 2]"}},
                        {"function": {"name": 5}},
                        {"function": "nope"},
                        "nope",
                    ],
                }
            }
        ]
    }
    monkeypatch.setattr(
        "urllib.request.urlopen",
        lambda request, timeout=0: _FakeResponse(json.dumps(body).encode()),
    )
    result = _agent().run("x")
    assert result.output == ""
    assert result.tool_calls[0].name == "search"
    assert result.tool_calls[0].arguments == {"q": "x"}
    assert result.tool_calls[1].arguments == {"_raw": "not json"}
    assert result.tool_calls[2].arguments == {"_value": [1, 2]}
    assert len(result.tool_calls) == 3


@pytest.mark.parametrize(
    "body",
    [
        b"[]",
        b"{}",
        b'{"choices": []}',
        b'{"choices": [{}]}',
        b'{"choices": [{"message": {"content": 5}}]}',
        b"not json",
    ],
)
def test_run_malformed_responses(monkeypatch: pytest.MonkeyPatch, body: bytes) -> None:
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda request, timeout=0: _FakeResponse(body)
    )
    with pytest.raises(AgentError):
        _agent().run("x")


def test_run_http_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request: Any, timeout: float = 0) -> _FakeResponse:
        raise urllib.error.HTTPError(
            request.full_url, 500, "server error", {}, io.BytesIO(b"boom")
        )

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(AgentError, match="HTTP 500"):
        _agent().run("x")


def test_run_network_error(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_urlopen(request: Any, timeout: float = 0) -> _FakeResponse:
        raise urllib.error.URLError("connection refused")

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    with pytest.raises(AgentError, match="request failed"):
        _agent().run("x")


def test_from_config_valid(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    agent = OpenAICompatibleAgent.from_config(
        {"base_url": "http://localhost:9/v1", "model": "m", "timeout": 5}
    )
    assert agent._api_key == "sk-env"
    assert agent._timeout == 5.0


@pytest.mark.parametrize(
    "config",
    [
        {},
        {"base_url": "http://x"},
        {"model": "m"},
        {"base_url": "", "model": "m"},
        {"base_url": "http://x", "model": "m", "api_key": 5},
        {"base_url": "http://x", "model": "m", "temperature": "hot"},
        {"base_url": "http://x", "model": "m", "temperature": True},
        {"base_url": "http://x", "model": "m", "max_tokens": 0},
        {"base_url": "http://x", "model": "m", "max_tokens": "many"},
        {"base_url": "http://x", "model": "m", "timeout": -1},
        {"base_url": "http://x", "model": "m", "system_prompt": 5},
    ],
)
def test_from_config_invalid(config: dict[str, Any]) -> None:
    with pytest.raises(AgentError):
        OpenAICompatibleAgent.from_config(config)


def test_build_agent_openai_returns_adapter() -> None:
    spec = AgentSpec(type="openai", config={"base_url": "http://localhost:9/v1", "model": "m"})
    assert isinstance(build_agent(spec), OpenAICompatibleAgent)