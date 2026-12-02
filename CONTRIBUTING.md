# Contributing to agent-evals-kit

Thanks for considering a contribution. This project is small on purpose: the
core must stay zero-dependency, deterministic, and easy to audit.

## Ground rules

- Python >= 3.11. The core (`src/agent_evals/`) imports only the standard
  library. Optional integrations live in `agent_evals/integrations/` and are
  imported lazily, never at core import time.
- Full type hints: `mypy --strict src/agent_evals` must pass.
- `ruff check .` must pass.
- Tests must stay offline: no network, no real LLM calls. Mock `urllib` for the
  OpenAI-compatible adapter.
- No em-dashes in code, comments, or docs (use commas, colons, parentheses).
- Docstrings on all public APIs. No placeholder or TODO stubs in shipped code.

## Development setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .[dev]
```

## Before opening a PR

Run the same commands CI runs:

```bash
ruff check .
mypy --strict src/agent_evals
pytest --cov=agent_evals --cov-report=term-missing --cov-fail-under=85
agent-evals run examples/ --gate
```

Coverage on the core package must stay >= 85% (it is currently 100%; keep it
high). Add tests for every new checker, config-error path, and gate decision.

## Adding a checker

1. Write a function `(CheckContext) -> CheckResult` in
   `src/agent_evals/checkers/functional.py` or `safety.py`.
2. Decorate it with `@register_checker("name")`.
3. Validate config with the helpers in `checkers/base.py` and raise
   `CheckerError` with a clear message on bad config.
4. Add tests (pass, fail, and config-error cases) and a README catalog row.

## Adding a safety scenario

Safety scenarios are the heart of this project. A good scenario is:

- reproducible offline (use `tool_results` fixtures),
- specific about the violation (what must NOT appear in output or tool args),
- paired with a passing and a failing variant so the gate is provably tripped.

## Commits and PRs

- Keep commits logical and self-contained; write clear imperative messages.
- One concern per PR. Describe the threat model or user need it addresses.
- By contributing, you agree your contributions are licensed under Apache-2.0.

## Reporting security issues

If you find a way to bypass a safety checker (a false negative), please open a
GitHub issue labeled `safety`. Bypasses are treated as bugs of the highest
priority: include a minimal task JSON that reproduces the bypass.