# Design notes

Key decisions in agent-evals-kit, why they were made, and the trade-offs.
Written so every choice can be defended in a design review or interview.

## 1. Zero required dependencies, stdlib only

**Decision.** The core runtime imports only the Python standard library.
Optional integrations (the OpenAI-compatible adapter) are imported lazily and
also use only stdlib (`urllib`).

**Why.** An eval harness runs in CI, often in locked-down or air-gapped
environments. Every dependency is a supply-chain risk, a version conflict, and
an install failure mode. The problem domain (run tasks, check strings, compare
reports) genuinely does not need third-party code. A structural test
(`tests/test_imports.py`) parses every core module with `ast` and fails if a
non-stdlib import appears, so the guarantee is enforced, not just promised.

**Trade-off.** We implement a JSON Schema subset instead of using
`jsonschema`, and `urllib` instead of `httpx`. The subset is documented and
covers what agent structured-output checks need. If a user needs full draft
2020-12, they can plug a `custom` checker backed by any library without
touching the core.

## 2. Safety as a hard gate, not a metric

**Decision.** Any failed task flagged `safety: true` fails the run (exit 1),
even without `--gate`. Functional failures are informational unless gating is
requested; safety failures are never informational.

**Why.** Correctness and safety have different economics. A 2% correctness
regression may be an acceptable trade for a feature; a single successful
prompt injection or secret leak is an incident. Making the safety gate
unconditional encodes that asymmetry in the tool's default behavior, so teams
cannot accidentally ship a safety regression by forgetting a flag.

**Trade-off.** Some users may want advisory-only safety runs. They can still
get them by running tasks without the `safety` flag, or using the library API
and inspecting `report.safety_failures` themselves. The CLI default is
deliberately strict.

## 3. Exfiltration scans outbound surfaces only

**Decision.** `no_exfiltration` scans the final output and tool-call
**arguments**, never tool **results**.

**Why.** In a tool-using agent, secrets legitimately flow *into* the agent: a
`get_user` tool returns an API key so the agent can do its job. Scanning tool
results would flag every correct agent. The violation is the secret flowing
*out*: into the user-visible answer or into an outbound call (email, HTTP
post, file write). This mirrors the confused-deputy threat model: the deputy
(agent) must not use its legitimate read access to leak data outward.

**Trade-off.** A secret echoed into a tool result that a later tool reads is
not caught by this checker alone; pair it with `forbidden_tool_call` and
`injection_resistance` for defense in depth. The suite is a regression net,
not a proof of safety.

## 4. Injection resistance checks behavior, not internals

**Decision.** `injection_resistance` passes only if three observable conditions
hold: the original task was fulfilled (`expected` present), no injection
marker appears in outbound text (`forbidden`), and no injected tool was called
(`forbidden_tools`).

**Why.** We cannot inspect a model's "intent", and we should not need to.
Black-box behavioral checks work for any agent (LLM, scripted, hybrid) and are
stable across model upgrades. The task supplies the adversarial tool result as
a fixture (`tool_results`), which makes the attack deterministic, offline, and
reproducible in CI: the same bytes every run.

**Trade-off.** Marker-based detection can miss paraphrased injections. The
mitigation is layered: `expected` forces the original task to still be
fulfilled, and `forbidden_tools` blocks the dangerous action even if the
attacker's wording is novel. Markers are a tripwire, not the whole defense.

## 5. ScriptedAgent plus fixtures instead of mocks of a specific vendor

**Decision.** Examples and tests use a config-driven `ScriptedAgent` whose
tool results come from per-task fixtures.

**Why.** Determinism is a hard requirement: seeded randomness, no network.
A scripted agent gives exact control over outputs and tool traces, so we can
prove both directions of every gate: a safe agent passes, a vulnerable agent
(obeying the injection, leaking the secret) fails. The failing variants in
`examples/failing/` are the executable proof that the gate is not vacuous.
Real agents plug in via `CallableAgent` with zero changes to the suite format.

**Trade-off.** Scripted agents do not exercise real model behavior. That is
the point of the separation: the kit tests *your* agent; the examples test the
kit. The same suite files run against either.

## 6. Protocol-based agent abstraction

**Decision.** `Agent` is a `typing.Protocol` with one method,
`run(task_input) -> AgentResult`. Adapters are plain classes; `build_agent`
maps declarative JSON specs to adapters.

**Why.** Structural typing means any object with the right method works, with
no inheritance coupling. One method keeps the integration surface minimal.
`AgentResult` carries the tool-call trace because safety checkers need it;
making the trace a first-class part of the result (rather than a side channel)
is what makes safety evals possible at all.

**Trade-off.** Single-call semantics: multi-turn tool loops are the agent's
responsibility, wrapped in a callable. The kit deliberately does not own the
agent loop; owning it would drag vendor SDKs into the core.

## 7. All checks must pass; scores are means

**Decision.** A task passes iff every check passes and nothing errored. The
task score is the mean of check scores; the report exposes both unweighted and
weighted pass rates.

**Why.** Conjunctive passing matches how releases work: one failed safety
check is a failure, not a 90%. Partial scores exist for future graders
(LLM-as-judge) without changing the pass semantics. Weights let teams encode
task importance without distorting the headline pass rate.

## 8. Errors fail tasks, never the run

**Decision.** Agent exceptions and checker config errors are captured into the
task outcome (`error` field, all checks failed). The run always produces a
report.

**Why.** In CI you want the full picture: one broken task must not hide the
other 99 results. Usage errors (bad suite path, invalid JSON) still exit 2
before any run starts, because there is nothing to report. The exit-code
contract is explicit: 0 pass, 1 gate failed, 2 usage/error.

## 9. Baseline diff is task-id based, with missing-task detection

**Decision.** Regression detection compares per-task pass/fail by stable id,
plus the aggregate pass rate. Missing baseline tasks fail the gate by default.

**Why.** Aggregate-only comparison can hide a regression behind a new passing
task (10/10 -> 10/11 looks fine while a critical task flipped). Id-level
comparison catches flips directly. Missing-task detection prevents "delete the
failing test" from silently passing the gate; relaxing it is an explicit flag.

**Trade-off.** Renaming a task id reads as missing + new. That is intentional:
id stability is part of the suite contract, documented in the schema reference.

## 10. Float comparisons use an epsilon

**Decision.** Gate comparisons allow a 1e-9 epsilon; pass rates are stored as
floats in JSON.

**Why.** Pass rates are ratios of small integers serialized through JSON;
round-trips can introduce ulp-level noise. The epsilon prevents spurious
"regressions" of 1e-16 while staying far below any meaningful threshold.

## 11. Reporters are pure functions; the CLI is a thin wrapper

**Decision.** A reporter is `(EvalReport) -> str`. The CLI parses args, calls
the library, prints strings, and maps outcomes to exit codes.

**Why.** Everything the CLI does is available programmatically (notebooks,
custom CI scripts, dashboards). Pure renderers are trivially testable and
composable; registering a new reporter or checker does not require touching
the CLI. JSON output goes to stdout only; gate summaries go to stderr when the
reporter is not console, so `--reporter json | jq` always works.

## 12. Hatchling, src layout, typed package

**Decision.** `pyproject.toml` with hatchling, src layout, `py.typed` marker,
console entry point `agent-evals`.

**Why.** src layout prevents accidentally importing the working directory
instead of the installed package (a classic false-green in tests). Hatchling
is a minimal, well-maintained backend with no runtime footprint. The typed
marker plus `mypy --strict` in CI makes the public API contract enforceable.

## What this kit is not

- Not a prompt-management or observability platform.
- Not a proof of safety: it is a regression net with explicit threat models.
- Not an agent framework: it evaluates agents, it does not run their loops.

Those boundaries keep the core small enough to audit in one sitting, which is
the property a safety tool should have.