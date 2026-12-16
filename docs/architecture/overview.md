# Архитектурный обзор

## Назначение

Mlogly объединяет web IDE, проектную модель, ZIP VFS, Blockly MIPS editor, compiler toolchain, RTOS generators и debug Agent API. Результат сборки — отдельные MLOG-программы для назначенных процессоров и firmware outputs. Браузер не эмулирует Mindustry и не подменяет runtime игры.

## Слои

1. **Presentation:** UI shell, tabs, Explorer, Blockly, MLOG text view, diagnostics and debug views.
2. **Design system:** MD3 Expressive tokens, components, state and motion adapters.
3. **Project domain:** Project, CodeSpace, Task, Task Instance, Worker, Library, Processor, Firmware, Asset and variable scopes.
4. **Storage:** ZIP VFS, schemas, migrations, project transactions and build cache.
5. **Language:** Blockly MIPS schema, base blocks, library blocks, symbol resolution and type inference.
6. **Compiler:** normalized IR, validation, cost model, partitioner, placement, codegen and source maps.
7. **RTOS:** scheduler, Master Kernel/mega, Worker/slave, watchdog and shared-memory protocol.
8. **Game knowledge:** versioned command registry, type descriptors, processor capabilities and validators.
9. **Debug boundary:** CLI host, Agent API, HTTP/WS transports and game provider.
10. **Mindustry mod:** deferred game editor modification; last ROADMAP phase.

## Execution model

- **Task** is a logical program definition.
- **Task Instance** is a separately launched execution with its own `instanceId`, continuation and variable context.
- **Worker** is an execution resource consisting of one processor or a processor group determined by the task-splitting/placement plan.
- **Master Kernel** creates and controls Task Instances and is the sole authority that assigns each READY instance to a compatible Worker.

The existing Task field `threadCount` is the requested Worker count, not the number of instances or program copies. Instances are created by start/spawn. Segments are compiler-generated sequential parts of an instance. A Worker executes one instance context at a time and may switch to another context at Yield. A single instance is never duplicated across Workers.

At Yield, compiler-generated code persists every variable that may have been modified since the context was loaded, updates the continuation, and transfers control to the Worker dispatcher. The Master chooses the next assignment; the Worker dispatcher consumes only Master-published work. Context restore loads the values required by the selected continuation.

Static tasks are unsplittable and processor-affine; dynamic tasks may be split into sequential segments and may require a multi-processor Worker group. Native Mindustry Object references are not serialized as raw pointers and retain processor affinity. Exact multiplexing of multiple Object-bearing instances on one Worker remains OPEN.

## Processor topology

A deployment contains one or more RTOS clusters. Each cluster has one Master Kernel/mega and one or more Worker/slave resources. A Worker may contain multiple processors when the split plan requires a group. The Master owns boot, inventory, dispatch, task lifecycle, lease/failover, watchdog and load decisions. Multiple independent masters are supported; cross-cluster coordination is OPEN.

## Ownership

VFS owns project sources/config/system definitions/libraries/firmware/raw assets. IDE-local settings own tabs, panel geometry, theme and transient selection state. Compiler owns IR, split plans, Worker placement, continuation/save/restore plans, source maps and generated outputs. Game/mod owns authoritative command schemas and live validation. Agent API owns transport requests, responses, operations and debug events. Runtime Master Kernel owns live queues, task lifecycle, Worker assignment, inventory and watchdog state. Each Task Instance owns its logical context; only its currently assigned Worker writes it.

## Инварианты

- IDE application files never enter project VFS.
- system, kernel, rtos, tasks, libraries, assets, firmware, build and out remain separate.
- Scheduler source is under system/rtos, not inside kernel.
- Task Instance count, `threadCount` Worker count and segment count are independent.
- One Worker executes at most one Task Instance context at a time; one instance is assigned to at most one Worker.
- Yield persists all compiler-derived modified-variable write-set members before dispatch handoff.
- Master Kernel is the sole assignment authority; Workers do not claim shared work.
- Static tasks are unsplittable and processor-affine; dynamic tasks may use sequential segments.
- Native Object-capable tasks are static; native Object pointers are never written to shared numeric memory.
- Every CodeSpace has the same base blocks; libraries extend them.
- Game/mod is command source of truth.
- Compiler budgets count generated MLOG instructions, not Blockly visual blocks.
- out contains final MLOG only; build contains intermediates.
