# Changelog

All notable changes to this project are documented in this file. The format is
based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and this
project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-02

### Added

- Agent protocol with `AgentResult` and `ToolCall` trace data.
- Adapters: `CallableAgent` (wrap any callable), `ScriptedAgent`
  (deterministic, config-driven, offline), and an optional
  `OpenAICompatibleAgent` using stdlib `urllib` (lazy import, `openai` extra).
- Declarative JSON task suites with strict validation: id, category, tags,
  input (prompt or messages), agent spec, checks, weight, safety flag, and
  `tool_results` fixtures for adversarial tool outputs.
- Pluggable checker registry with structured `CheckResult`.
  - Functional: `contains`, `not_contains`, `regex`, `exact`, `json_schema`
    (stdlib draft-07 subset), `numeric_tolerance`, `custom` (dotted path).
  - Safety: `forbidden_tool_call`, `no_exfiltration`, `injection_resistance`.
- Runner: sequential or thread-pool execution, per-task/category/tag pass-rate
  and latency aggregation (mean, p95), weighted pass rate, hard safety gate,
  robust per-task error isolation.
- Baselines: save/load report JSON, diff with configurable release gate
  (pass-rate drop threshold, new failures, missing tasks, safety failures).
- Reporters: console table, JSON, JUnit XML, Markdown.
- CLI `agent-evals` with `init`, `run`, `diff`, `report` subcommands and exit
  codes 0 (pass), 1 (gate failed), 2 (usage/error).
- Offline examples: 6 functional tasks, 4 safety tasks, committed baseline,
  and deliberately failing variants proving the gate trips.
- Ready-made predicates for the `custom` checker (`word_count_between`,
  `starts_with`).
- GitHub Actions CI: ruff, mypy --strict, pytest with coverage >= 85%, and the
  example suite as a release gate.
- Documentation: README with threat model and real results, design notes,
  contributing guide, code of conduct, Apache-2.0 license.

[0.1.0]: https://github.com/joinvalues/agent-evals-kit/releases/tag/v0.1.0