# RTOS, scheduler, master and slave contracts

## Source placement

- system/kernel/master — master/mega source and contract-facing templates.
- system/kernel/slave — slave/micro source and templates.
- system/rtos/scheduler — scheduler policies, queues, task states and dispatch protocol.
- system/rtos/watchdog — global watchdog policy.
- system/rtos/shared-memory — memory maps, context records and inventory.
- Firmware is top-level /firmware and is already compiled/ready code; it is not system/kernel source.

Scheduler is not embedded into kernel source. Master/slave consume versioned scheduler and memory contracts.

## Master / mega

Master occupies one dedicated processor within a cluster. Responsibilities: startup and system initialization; discovery/reconciliation of linked memory banks/cells; assign and verify memory markers/order; initialize RTOS memory regions and queues; start/stop task instances and worker programs; dispatch dynamic runnable instances/segments; preserve sequential continuation ordering; monitor worker heartbeat and load; run Global Watchdog; record failure/recovery telemetry.

Master does not execute user task bodies unless a separately defined management operation is created. Its own generated MLOG size must fit its processor's instruction limit.

## Slave / micro

Slave runs assigned user program parts and reports to shared memory: last invocation/completed work marker; last Yield timestamp/tick; recent execution duration or measured instruction throughput; active task/instance/segment IDs; queue depth or ready count; fault/error state; heartbeat sequence.

Exact microprocessor measurement primitives must come from game registry. Where true CPU utilization is unavailable, the metric is called estimated load/throughput, not CPU percentage.

## Scheduler

Scheduler owns task states and queues: CREATED → READY → RUNNING → YIELDED/WAITING → READY → COMPLETED, plus STOPPED/FAILED. State transitions are versioned.

For dynamic task: Yield writes a complete continuation record; another processor may claim the next segment only after validating that continuation and acquiring the next state version. For static task: Yield changes ready/running status, but resident context stays on the pinned processor.

ThreadCount instances have unique instance IDs and independent local contexts. Scheduler can distribute runnable dynamic instances (for example 4/6) according to measured capacity. It does not multiply segment count into instance count.

## Global Watchdog

Global Watchdog tracks worker heartbeat sequence/age, master progress and scheduler liveness. It distinguishes slow, stalled, disconnected and failed. Thresholds depend on processor tick/time semantics and are configurable; no fixed timeout is accepted without target testing.

Recovery must be idempotent. A task may be retried only when its side effects are declared replay-safe or guarded by checkpoints. The watchdog must not duplicate a non-idempotent task after ambiguous completion.

## OPEN

- Multiple master clusters: discovery and cross-cluster super-memory coordination.
- Exact atomic claim/queue protocol on MLOG memory.
- Available processor timing/load counters by processor kind.
- Failover if the master processor itself is lost.
- Static thread clones and resident slot guarantees.
