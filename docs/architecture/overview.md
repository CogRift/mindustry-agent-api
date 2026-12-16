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
10. **Mindustry mod:** editor-facing game modification remains the final integration stage; its testable core/mod harness is developed from the beginning and automatically tested throughout implementation.

## Execution model

- **Task** is a logical program definition.
- **Task Instance** is one running copy/activation with its own local state.
- **Worker** is an executor bound to one Task definition, consisting of one processor or a processor group determined by splitting/placement.
- **Master Kernel** owns Task lifecycle, Worker allocation and assignment.

A Worker never executes a different Task definition. For a dynamic Task, one Worker may sequentially load multiple Task Instances of that same Task, saving/restoring their contexts at Yield. For a static Task, one Worker is dedicated to exactly one Task Instance; it never multiplexes another task or instance. Therefore three static copies require three dedicated Workers.

`threadCount` is the requested Worker count. For dynamic Tasks it defines the executor pool, while Task Instance count is independent. For static Tasks each active copy requires its own Worker, so Worker count bounds the number of concurrently running copies.

Static execution retains its processor-resident context and does not serialize it at Yield. Static Task Instances can still allocate Task-owned data memory, including fixed-size local arrays that vanilla MLOG cannot represent natively. That data allocation is not a context frame. Dynamic Task Instances persist compiler-derived modified-variable write sets and continuation/control state at Yield; their restore/read sets are analyzed separately.

Static Tasks are unsplittable and processor-affine. Dynamic Tasks may be divided into sequential segments and may require a multi-processor Worker group. Native Mindustry Object references are not serialized as raw pointers and retain processor affinity.

## Processor topology

A deployment contains one or more RTOS clusters. Each cluster has one Master Kernel/mega and one or more Worker resources. The Master owns boot, inventory, dispatch, task lifecycle, lease/failover, watchdog and load decisions. Worker groups are placement resources for split dynamic Tasks; exact topology and handoff are final-roadmap validation items.

## Ownership

VFS owns project sources/config/system definitions/libraries/firmware/raw assets. IDE-local settings own tabs, panel geometry, theme and transient selection state. Compiler owns IR, split plans, Worker placement, dynamic continuation/save/restore plans, static Task memory allocation descriptors, source maps and generated outputs. Runtime Master Kernel owns live queues, task lifecycle, Worker allocation/assignment, inventory and watchdog state. Each Task Instance owns its logical local state and Task memory; only its dedicated/static or currently assigned/dynamic Worker may mutate it.

## Инварианты

- IDE application files never enter project VFS.
- system, kernel, rtos, tasks, libraries, assets, firmware, build and out remain separate.
- Scheduler source is under system/rtos, not inside kernel.
- Task Instance count, `threadCount` Worker count and segment count are distinct; for static Tasks one active instance is bound to one Worker.
- A Worker never executes an unrelated Task definition.
- A dynamic Worker multiplexes only instances of its own Task, one at a time; a static Worker is dedicated to one instance.
- Dynamic Yield persists compiler-derived modified-variable write-set members before dispatch handoff; static Yield does not serialize its resident execution context.
- Static fixed-size local arrays are stored in allocated Task-owned data memory, not in a resumable context frame.
- Master Kernel is the sole assignment authority; Workers do not claim shared work.
- Static tasks are unsplittable and processor-affine; dynamic tasks may use sequential segments.
- Native Object-capable tasks are static; native Object pointers are never written to shared numeric memory.
- Every CodeSpace has the same base blocks; libraries extend them.
- Game/mod is command source of truth.
- Compiler budgets count generated MLOG instructions, not Blockly visual blocks.
- out contains final MLOG only; build contains intermediates.
