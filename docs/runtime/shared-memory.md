# Shared memory: cell and bank

**Status split:** logical ownership and the separation between static Task data regions and dynamic continuation frames are ACCEPTED by ADR-0016. The concrete allocator layouts below remain PROPOSED until their ABI, bounds, initialization and lifetime rules pass the required tests.

## Физические ёмкости

- Memory Cell: 64 числовых позиции, индексы 0–63.
- Memory Bank: 512 числовых позиций, индексы 0–511.

Это одна логическая shared memory с двумя физическими типами блоков. В inventory сначала перечисляются banks, затем cells. Фактические capacity проверяются у активной игры/мода.

## Per-processor connection table

У каждого processor свой link table, потому что link indices локальны для processor. Таблица переводит стабильный logical memory ID в текущий физический link reference и kind. Logical ID не равен link index.

Поля memory record: stable ID, kind, assigned ordinal, logical range/base, processor-local link mapping, marker validity and last observed state.

## Block marker and order

При первом старте master обнаруживает memory blocks, применяет правило bank-first/cell-second и записывает marker: «этот block — управляемая Mlogly память», assigned sequence/ordinal и format version. На последующих стартах проверяется marker и порядок.

**PROPOSED:** зарезервировать одну numeric position в каждом блоке под marker. Это оставляет 63 user positions в cell и 511 в bank. Точный marker index/encoding — OPEN. Альтернатива — отдельный metadata block, сохраняющий все 64/512 positions, но расходующий отдельный физический ресурс.

## Startup reconciliation

1. Master получает inventory через links каждого processor.
2. Проверяет типы, bank/cell kind, marker и ordinal.
3. First boot: создаёт logical IDs и markers, сохраняет canonical inventory.
4. Later boots: сравнивает physical inventory с expected mapping.
5. Если блок существует, но marker повреждён/не совпадает, его logical data area обнуляется, marker переинициализируется, в log записывается событие.
6. Если физического блока нет, записать нули в него невозможно: его логический диапазон представляется как zero/unavailable, генерируется MEMORY_BLOCK_MISSING. Следующие blocks не перенумеровываются и не сдвигаются.
7. Replacement block получает новый ID, если отдельная repair operation не подтвердила замену старого.

Нельзя молча уплотнять адресное пространство: старые адреса могут начать указывать на чужие данные.

## Addressing

Canonical address — (logicalMemoryId, physicalKind, index). Bank index 0–511, cell index 0–63. Flat virtual address может быть дополнительным view, но всегда разрешается через inventory table и сохраняет typed bounds.

## Allocation regions

Отдельно выделяются super variables, global variables per CodeSpace, static Task-owned data regions per static instance (including fixed-size local arrays), dynamic Task Instance continuation contexts per dynamic instance, scheduler queues, continuation descriptors, master/worker telemetry, watchdog, inventory metadata and firmware-owned ranges. У каждой allocation записи есть owner, size, serializer, schema version and lifetime. Пересечение диапазонов запрещено.

## Concurrency and ownership

Несколько MLOG read/write операций не образуют атомарную транзакцию. read → check → write → reread не является CAS. Worker не может безопасно claim-ить общий READY/FREE слот.

**Master Kernel — единственный assignment authority и writer:**
- scheduler queues, dispatch slots, Worker inboxes, Worker allocation records, lease/epoch and assignment generations;
- закрепляет каждый Worker за одной Task definition;
- для static Task назначает ровно один dedicated Worker на каждый активный Task Instance и сохраняет эту привязку на весь срок жизни instance;
- для dynamic Task выбирает Worker только из пула этой Task и публикует туда assignment для READY instance.

**Worker ownership:**
- каждый Worker — writer только своего result/telemetry outbox;
- Worker не claim-ит общую очередь, не делает work stealing и не назначает себе Task Instance;
- Worker никогда не исполняет другую Task definition;
- static Worker закреплён за одним instance и не переключается на другую Task или instance; его execution context остаётся processor-resident и не сохраняется в frame;
- dynamic Worker может последовательно обслуживать несколько instances только своей Task; после dynamic Yield он сохраняет may-write set/control state и возвращается к dispatcher;
- static Worker может писать свою Task data allocation (например fixed-size local arrays), но это не context-frame save.

**Memory ownership:**
- static Task data region принадлежит паре `taskId + instanceId`; backing values fixed arrays хранятся непосредственно в этом регионе;
- dynamic continuation context принадлежит Task Instance и содержит serializable locals/control state для multiplexing/migration;
- Master читает стабильные identity/continuation metadata, но не пишет пользовательские данные Task или dynamic context sections;
- статический и динамический виды allocation не alias-ят один и тот же live range.

Version/sequence/epoch отбрасывают stale messages, но сами по себе не создают CAS или атомарность. Mailbox reuse разрешён только после подтверждения потребления предыдущего результата. Queue-full применяет backpressure; in-flight records не перезаписываются.

См. [Task / Task Instance / Worker architecture](task-model.md), [RTOS kernel contract](../rtos/kernel-contract.md) и [coordination proposals](../architecture/proposals/coordination-and-failover.md).


## Master lease, epoch and quorum

Master ownership uses a lease tied to monotonically increasing `masterEpoch` and a simulation-tick expiry. Worker quorum confirms current lease state. A standby may promote only after expiry and required quorum confirmation. Timeout alone is not promotion permission.

Workers validate lease/epoch at assignment acceptance and before protected result/state/effect transitions. If lease or quorum state is ambiguous, dispatch freezes. The protocol is logical fencing only: shared memory cannot physically stop a stale processor from making arbitrary unguarded writes. Every protected operation must validate the current token; bypass writes are outside the guarantee.

No external watchdog mod or other non-vanilla game modification is required. Recovery policy for ambiguous non-idempotent side effects remains fail-closed. See [Master lease and quorum](../architecture/adr/0012-async-and-failover-tradeoffs.md).


## Record consistency

Shared records use fixed schemas and explicit owner. Multi-position records include version/sequence and validity marker. Single-writer reduces overlapping writes but does not make an arbitrary multi-position update atomic to readers; use write-in-progress/committed generations and validate reads before acting. Readers must reject incomplete or inconsistent records.

MLOG memory is numeric. Native Object references are never stored as pointers.


## Static Task data allocator ABI — PROPOSED

Static Task data is separate from dynamic continuation frames.

- Every static Task Instance may declare fixed-size local arrays and other compiler-described data structures.
- The allocator reserves a Task-owned logical data region with owner `taskId + instanceId`, size, element/layout descriptor, validity/initialization state, schema/layout revision and lifetime.
- The array's backing values live directly in this allocation. They are not serialized from processor-local execution state on Yield.
- Only the dedicated Worker bound to that static Task Instance may access its data while the instance is active. The Master/allocator owns allocation metadata and lifetime transitions, not ordinary array element writes.
- Allocation failure, out-of-bounds index, stale owner/generation and use-after-free require explicit diagnostics. Memory must not be silently aliased or shrunk.
- Exact descriptor ABI, zero/initialization policy, bounds-check lowering and free/reuse protocol remain PROPOSED and require automated tests against the selected Mindustry build.

## Dynamic Task Instance context page allocator — PROPOSED

Dynamic Task Instance context frames use fixed-size logical pages over the unified shared-memory address space.

- `compiler.conf.sharedMemory.pageCells` is the number of Cell-capacity units per logical page. One unit equals one Memory Cell block (64 numeric slots). Suggested initial profile: 32 units/page (2048 numeric slots); this is configurable, not a universal hardware limit.
- One Memory Bank block contains 512 numeric slots and therefore backs eight Cell-capacity units. The page allocator can back a logical page from Cells, Banks or several physical ranges.
- Frames occupy one or more page-aligned logical pages. `frameRef`/`frameBase` is an opaque logical page reference, never a physical link index or raw Cell/Bank address.
- Page ranges are owned by frame owner/generation; overlap is forbidden. Freeing a frame zeroes released numeric slots before reuse.
- Live-frame compaction requires explicit owner quiescence and relocation/pointer publication; the allocator never silently moves an owned frame.

The sectioned dynamic Task Instance context schema, independent sectionVersion, capabilityFlags, migration, compression, compiler-derived may-write save sets and frame access operations are specified in [Frame schema](frame-schema.md). The assigned dynamic Worker is the sole context writer until Yield/handoff. Static Task data regions do not use the frame schema. Allocator metadata is mutated only by the serialized RTOS memory owner.
