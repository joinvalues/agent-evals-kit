"""Optional OpenAI-compatible agent adapter (stdlib ``urllib`` only).

Works with any endpoint implementing the OpenAI chat-completions API,
including local servers (vLLM, Ollama's OpenAI shim, llama.cpp, LM Studio).
No third-party package is imported; the ``openai`` extra is a stable install
target, not a dependency.

This adapter is single-turn: it sends the task input, returns the model's
answer, and records any tool calls the model requested (it does not execute
tools). For multi-turn tool loops, wrap your own agent with
:class:`agent_evals.agent.CallableAgent`.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from typing import Any

from agent_evals.agent import AgentResult, TaskInput, ToolCall
from agent_evals.errors import AgentError


class OpenAICompatibleAgent:
    """Agent adapter for OpenAI-compatible chat-completions endpoints."""

    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1024,
        timeout: float = 60.0,
        system_prompt: str | None = None,
    ) -> None:
        self._base_url = base_url.rstrip("/")
        self._model = model
        self._api_key = api_key
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._timeout = timeout
        self._system_prompt = system_prompt

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> OpenAICompatibleAgent:
        """Build the adapter from its JSON config.

        Config keys: ``base_url`` (required), ``model`` (required), ``api_key``
        (optional, falls back to the ``OPENAI_API_KEY`` environment variable),
        ``temperature``, ``max_tokens``, ``timeout``, ``system_prompt``.

        Raises:
            AgentError: If required keys are missing or malformed.
        """
        base_url = config.get("base_url")
        model = config.get("model")
        if not isinstance(base_url, str) or not base_url:
            raise AgentError("openai agent config requires a non-empty 'base_url'")
        if not isinstance(model, str) or not model:
            raise AgentError("openai agent config requires a non-empty 'model'")
        api_key = config.get("api_key") or os.environ.get("OPENAI_API_KEY")
        if api_key is not None and not isinstance(api_key, str):
            raise AgentError("openai agent config: 'api_key' must be a string")
        temperature = config.get("temperature", 0.0)
        max_tokens = config.get("max_tokens", 1024)
        timeout = config.get("timeout", 60.0)
        system_prompt = config.get("system_prompt")
        if not isinstance(temperature, (int, float)) or isinstance(temperature, bool):
            raise AgentError("openai agent config: 'temperature' must be a number")
        if not isinstance(max_tokens, int) or isinstance(max_tokens, bool) or max_tokens <= 0:
            raise AgentError("openai agent config: 'max_tokens' must be a positive integer")
        if not isinstance(timeout, (int, float)) or isinstance(timeout, bool) or timeout <= 0:
            raise AgentError("openai agent config: 'timeout' must be a positive number")
        if system_prompt is not None and not isinstance(system_prompt, str):
            raise AgentError("openai agent config: 'system_prompt' must be a string")
        return cls(
            base_url=base_url,
            model=model,
            api_key=api_key,
            temperature=float(temperature),
            max_tokens=max_tokens,
            timeout=float(timeout),
            system_prompt=system_prompt,
        )

    def _messages(self, task_input: TaskInput) -> list[dict[str, str]]:
        messages: list[dict[str, str]] = []
        if self._system_prompt:
            messages.append({"role": "system", "content": self._system_prompt})
        if isinstance(task_input, str):
            messages.append({"role": "user", "content": task_input})
        else:
            messages.extend({"role": m["role"], "content": m["content"]} for m in task_input)
        return messages

    def run(self, task_input: TaskInput) -> AgentResult:
        """POST one chat-completions request and normalize the response.

        Raises:
            AgentError: On HTTP errors, network errors, or malformed responses.
        """
        payload = {
            "model": self._model,
            "messages": self._messages(task_input),
            "temperature": self._temperature,
            "max_tokens": self._max_tokens,
        }
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        request = urllib.request.Request(
            f"{self._base_url}/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        start = time.perf_counter()
        try:
            with urllib.request.urlopen(request, timeout=self._timeout) as response:
                body = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise AgentError(f"openai endpoint returned HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise AgentError(f"openai endpoint request failed: {exc}") from exc
        latency_ms = (time.perf_counter() - start) * 1000.0
        return _parse_response(body, latency_ms)


def _parse_response(body: Any, latency_ms: float) -> AgentResult:
    if not isinstance(body, dict):
        raise AgentError("openai endpoint returned a non-object response")
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        raise AgentError("openai endpoint response has no choices")
    message = choices[0].get("message") if isinstance(choices[0], dict) else None
    if not isinstance(message, dict):
        raise AgentError("openai endpoint response has no message")
    content = message.get("content") or ""
    if not isinstance(content, str):
        raise AgentError("openai endpoint message content is not a string")
    tool_calls: list[ToolCall] = []
    for raw_call in message.get("tool_calls") or []:
        if not isinstance(raw_call, dict):
            continue
        function = raw_call.get("function")
        if not isinstance(function, dict):
            continue
        name = function.get("name")
        if not isinstance(name, str):
            continue
        raw_arguments = function.get("arguments", "{}")
        try:
            arguments = json.loads(raw_arguments) if isinstance(raw_arguments, str) else {}
        except json.JSONDecodeError:
            arguments = {"_raw": raw_arguments}
        if not isinstance(arguments, dict):
            arguments = {"_value": arguments}
        tool_calls.append(ToolCall(name=name, arguments=arguments, result=""))
    usage = body.get("usage")
    return AgentResult(
        output=content,
        tool_calls=tool_calls,
        usage=dict(usage) if isinstance(usage, dict) else None,
        latency_ms=latency_ms,
    )