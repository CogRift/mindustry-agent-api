# Controller test telemetry contaminates live activity log

**Status:** Fix applied; live controller running; failed saved plan remains explicitly BLOCKED
**Reported:** 2026-12-23

## Symptoms

A test run emits controller-looking records such as `WORKER_PLAN_SELECTED`, `ACTION worker:test`, `METRICS reason=execute_actions:worker:test`, and `REJECT test-fast-chat`. These records can be mistaken for real gameplay activity. Test-labelled mutations are correctly rejected, but their attempts and test inference counters still appear in the shared controller telemetry.

## Root cause

`tests/test_controller_reliability.py` imports the production controller module, whose `ROOT`, `LOG`, feedback paths and `METRICS` are process globals. Tests must isolate those globals so mocked calls cannot append synthetic records to the live controller log or alter runtime metrics.

The live log also exposed related runtime telemetry defects:
- `CHAT_DEDUPE_WINDOW=5s` allowed the same chat batch to re-enter inference after a short delay when event-feed envelopes changed.
- A chat-triggered inference could execute gameplay operations such as `plan.activate` instead of restricting the turn to `chat.send`.
- Already-active `plan.activate` was marked `verified=true` despite `stateChanged=false`; metrics counted this no-op as verified progress.
- `choose_production_build()` logged `WORKER_PLAN_SELECTED` when it had only produced a candidate; that wording implied execution that had not happened.
- A saved thorium plan reported API `status=ok` and `placed=[{x:379,y:472,type:thorium-reactor,submitted:true}]`, but `world.query.tile(379,472)` remained `air/team=-1`; `plan.restore` had no readback and could be repeated.
- A world-bounds refresh cleared every in-bounds `blockedGoal`, including unrelated plan-restore failures.
- A thorium-reactor turn could emit unrelated `unit.controlMultiple`/movement commands; these should be rejected unless the active goal actually contains a unit task.

## Required behavior

- Every test gets a temporary controller root, log, snapshot, memory, feedback and metrics dictionary.
- Test execution must not modify the live controller log, live memory/feedback or production counters.
- A proposed worker action is logged as a candidate, not as selected/executed; execution and readback get separate records.
- `actions` counts dispatched API operations only; `verified_actions` counts only independently verified state changes; rejected preflight/test mutations do not count as executed actions.
- `plan.restore` must read back every submitted tile/queue change; API `status=ok` or `submitted=true` is not success. A mismatch blocks the same saved plan.
- Refreshing world dimensions clears only out-of-bounds blocks, never unrelated `blockedGoal` records.
- Unit/player movement and control are rejected during a thorium-reactor goal unless a unit subtask is explicitly active.
- Test output must clearly remain test output and must never be used as evidence of live gameplay.

## Verification

- Run `python3 -m pytest -q tests/test_controller_reliability.py`.
- Compare the live `ai-controller.log` size/hash before and after the test run; it must remain unchanged.
- Verify no `worker:test` or `test-fast-chat` records are appended to the live log.
- Verify production metrics are unchanged by tests.

## Applied verification

- Python syntax check passed; reliability suite: **81 passed, 6 subtests passed**.
- Gradle `test` passed with a single worker and serial GC after the default JVM hit host thread-creation limits. The requested root-broker executable/tool was not available; `sudo -n` was not authorized, so Gradle ran unprivileged.
- Live controller restarted and is RUNNING. After restart it submitted one `game.schematicSearch`, logged it as `QUERY`, and reported `actions=0 verified_actions=0`; it then returned to event-feed idle wait.
- Live `plan.list` reported `blockCount=2`; `plan.restore` had submitted one reactor at `(379,472)`, while `world.query.tile` still reported `air/team=-1`. The plan is therefore BLOCKED; no repeat `plan.restore` calls were observed after restart.
- The blocked goal survives world-bounds refresh. The controller rejects repeat activation/restoration of the failed plan and unrelated unit/player-control actions during this reactor goal.
