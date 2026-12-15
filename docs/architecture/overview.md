# Архитектурный обзор

## Назначение

Mlogly объединяет web IDE, проектную модель, ZIP VFS, Blockly MIPS editor, compiler toolchain, RTOS generators и debug Agent API. Результат сборки — отдельные MLOG-программы для назначенных процессоров и firmware outputs. Браузер не эмулирует Mindustry и не подменяет runtime игры.

## Слои

1. **Presentation:** UI shell, tabs, Explorer, Blockly, MLOG text view, diagnostics and debug views.
2. **Design system:** MD3 Expressive tokens, components, state and motion adapters.
3. **Project domain:** Project, CodeSpace, Task, Library, Processor, Firmware, Asset and variable scopes.
4. **Storage:** ZIP VFS, schemas, migrations, project transactions and build cache.
5. **Language:** Blockly MIPS schema, base blocks, library blocks, symbol resolution and type inference.
6. **Compiler:** normalized IR, validation, cost model, partitioner, placement, codegen and source maps.
7. **RTOS:** scheduler, master/mega, slave/micro, watchdog and shared-memory protocol.
8. **Game knowledge:** versioned command registry, type descriptors, processor capabilities and validators.
9. **Debug boundary:** CLI host, Agent API, HTTP/WS transports and game provider.
10. **Mindustry mod:** deferred game editor modification; last ROADMAP phase.

## Execution model

CodeSpace — namespace/workspace containing tasks and global variables. Task — schedulable program unit with executionClass static/dynamic and threadCount.

threadCount=N means N independent copies of one logical task. Each instance has isolated local variables and execution state. Split count is separate: one dynamic instance may be compiled into a sequential chain of segments. Segment k yields before segment k+1; segments of one instance are never concurrent. Different instances may run concurrently on different processors.

Static task remains resident on a pinned processor. It is never split and its context remains processor-resident over Yield. Dynamic task stores and restores resumable state in shared memory on every Yield. Native Mindustry Object values force static classification.

## Processor topology

A deployment contains one or more RTOS clusters. Each cluster has one master/mega and one or more slave/micro processors. The master is a dedicated processor for boot, inventory, dispatch, task lifecycle, watchdog and load decisions. Slaves run assigned program parts and publish heartbeat/load records. Multiple independent masters are supported; cross-cluster coordination is OPEN.

## Ownership

VFS owns project sources/config/system definitions/libraries/firmware/raw assets. IDE-local settings own tabs, panel geometry, theme and transient selection state. Compiler owns IR, split plans, source maps and generated outputs. Game/mod owns authoritative command schemas and live validation. Agent API owns transport requests, responses, operations and debug events. Runtime master owns live queues, task lifecycle, inventory and watchdog state.

## Инварианты

- IDE application files never enter project VFS.
- system, kernel, rtos, tasks, libraries, assets, firmware, build and out remain separate.
- Scheduler source is under system/rtos, not inside kernel.
- Static tasks are unsplittable and never context-swapped through shared memory.
- Dynamic tasks save/restore a complete continuation at Yield.
- Native Object-capable tasks are static.
- Every CodeSpace has the same base blocks; libraries extend them.
- Game/mod is command source of truth.
- Compiler budgets count generated MLOG instructions, not Blockly visual blocks.
- out contains final MLOG only; build contains intermediates.
