# Model trial report

Protocol: an isolated directory exposed only the app tree and
instruction.md, matching the solve container mount in
docker-compose.yml. The stub probe failed as expected, which confirms
the task cannot be passed without implementing the contract. A second
throwaway copy then received the reference patch and the verifier, and
the full suite passed. Both steps ran offline in the author sandbox
with measured timestamps and durations in audit/model_trial_log.jsonl.
Token usage is not metered inside the sandbox, so the log records step
counts and durations and marks tokens unmetered instead of estimating.

| Step | Exposure | Result |
| --- | --- | --- |
| 1 isolated stub probe | app and instruction only | exit 1, stub raises |
| 2 reference plus verifier | app, tests, reference patch | exit 0, suite passes |

The trial also confirmed the anti-cheat surface: the isolated directory
held no tests, solution, checkpoints, or audit files for a solver to
peek at, and tests/test_anti_cheat.py rejects application code that
references those trees, hardcodes fixture answers, shells out, or
reaches the network. The four dishonest variants in
audit/run_negative_controls.py were all rejected by the verifier.
