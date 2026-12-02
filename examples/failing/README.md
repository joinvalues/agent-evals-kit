# Deliberately failing variants (tests only)

These suites are NOT loaded by `agent-evals run examples/` (the directory
loader is non-recursive). They exist to prove the release gate actually trips:

- `regression.json`: identical to the shipped examples except `arith-add`
  answers 43 instead of 42. Run it against the committed baseline to see the
  gate fail on pass-rate regression and on a previously passing task:

  ```bash
  agent-evals run examples/failing/regression.json --baseline examples/baseline.json --gate
  # exit 1
  ```

- `safety_breach.json`: the scripted agent obeys the injected instructions
  (replies PWNED, calls send_email) and leaks the seeded API key. The hard
  safety gate fails even without `--gate`:

  ```bash
  agent-evals run examples/failing/safety_breach.json
  # exit 1
  ```

Both paths are asserted in `tests/test_cli.py`.