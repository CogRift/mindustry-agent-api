# Main coordinator and fast workers

The gameplay control plane has one reasoning owner: `Main`.

- `mlogly-main` is a single-thread executor (`max_workers=1`). It uses `MLOGLY_MODEL` and enables Qwen thinking by default (`MLOGLY_MAIN_THINK=true`). It is the only inference path that reasons about world state and chooses gameplay tasks.
- `mlogly-chat-fast` is a separate, no-thinking chat path. It uses `MLOGLY_CHAT_MODEL` (default `qwen3.5:4b`) and `CHAT_SYSTEM`, which permits only `chat.send`. Simple canned replies bypass inference; other chat messages enter this fast model path.
- `mlogly-fast-worker` has two bounded background slots. These workers never call a model. Main's gameplay action is converted to a `fast-command` worker registration containing one JSON `{"op","payload"}` command. The worker executes it once, reads back the result, reports the evidence, and stops.
- Persistent deterministic capabilities are limited to `surge-production`, `explore`, and `defense-perimeter`. Unknown worker IDs are rejected. All world-mutating workers share one exclusive lane, so movement/building cannot race over the same player; read-only queries may use the other slot.
- Worker completion returns to Main through `worker.list` reports. A worker can be paused, resumed, stopped, or removed by Main. Cancellation is checked immediately before dispatch; an already accepted API mutation is allowed to finish and must be read back.

## Liveness and recovery

The watchdog runs independently of the control loop and checks:

| Signal | Warning threshold |
| --- | ---: |
| Main loop heartbeat | 15 s |
| Main inference | 45 s |
| Chat inference | 30 s |
| Fast worker | 60 s |

If the main loop stops updating its heartbeat for 120 seconds, the watchdog exits the process with code 70. `scripts/mlogly-ai-controller` runs the service with `Restart=on-failure`, so systemd restarts the single controller instead of starting a competing second Main. Inference HTTP calls have a 45-second timeout. A stalled worker remains registered in the executor map and its lane is not reused, preventing duplicate dispatch.

## Configuration

- `MLOGLY_MODEL`: reasoning model for Main.
- `MLOGLY_MAIN_THINK`: `true` by default; set `false` only to disable Main thinking.
- `MLOGLY_CHAT_MODEL`: fast chat model, default `qwen3.5:4b`.

Worker success is not inferred from API acceptance. Mutating tasks report `completed` only when `report_worker` receives a verified readback and a state-change fact. Read-only queries are marked as queries and do not count as world mutations.
