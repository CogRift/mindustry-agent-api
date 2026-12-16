# Shared memory: cell and bank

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

Отдельно выделяются super variables, global variables per CodeSpace, dynamic task contexts per task/instance, scheduler queues, continuation descriptors, master/slave telemetry, watchdog, inventory metadata and firmware-owned ranges. У каждой allocation записи есть owner, size, serializer, schema version and lifetime. Пересечение диапазонов запрещено.

## Concurrency and ownership

Несколько MLOG read/write операций не образуют атомарную транзакцию. read → check → write → reread не является CAS: два worker могут по очереди увидеть собственную запись до того, как второй перезапишет слот, и оба принять claim. Версионирование помогает отбрасывать устаревшие сообщения, но не делает multi-writer claim безопасным.

**PROPOSED default:** single-writer ownership для каждой общей записи:
- active master — единственный writer scheduler queue, dispatch slots, slot generations and master epoch;
- каждый worker — единственный writer своей telemetry/result mailbox;
- master читает worker outbox, затем подтверждает потребление через собственную следующую dispatch generation;
- worker принимает только адресованный ему dispatch с новым sequence и текущим epoch;
- stale result/dispatch с несовпадающей парой (epoch, sequence) игнорируется и диагностируется.

Не использовать общую очередь, из которой несколько worker конкурируют за один FREE слот через read/write/reread. Делать per-worker inbox/outbox, а работу назначать централизованно. Повторное использование mailbox разрешается только после того, как подтверждено потребление предыдущего sequence.

Epoch и generation защищают от ABA/stale records при соблюдении single-writer ownership. Они не заменяют CAS и не служат fencing при двух активных master. Без master fencing переход к другому writer остаётся небезопасным.

Backpressure обязателен: полная очередь не перезаписывается; новая работа остаётся READY, растут pending depth/QUEUE_FULL telemetry. Размер dispatch slots и mailbox рассчитывается из числа workers, in-flight assignments, continuation size и доступной shared memory; фиксированное число не зашивать.

Полный proposed dispatch/worker mailbox protocol — [Coordination proposals](../architecture/proposals/coordination-and-failover.md#1-dispatch-slots-and-worker-mailboxes).

## Master epoch and failover

Master heartbeat includes masterEpoch, sequence and @tick. Timeout sets MASTER_SUSPECTED; epoch increment in shared memory alone does not fence stale master. Standby may become active only after a validated game-side fence disables the previous processor or authoritative provider reports it absent. If fencing cannot be proved, freeze dispatch and require operator/provider recovery. Details: [cold standby and fencing](../architecture/proposals/coordination-and-failover.md#3-master-failover-and-fencing).

## Record consistency

Shared records use fixed schemas and explicit owner. Multi-position records include version/sequence and validity marker. Single-writer reduces overlapping writes but does not make an arbitrary multi-position update atomic to readers; use write-in-progress/committed generations and validate reads before acting. Readers must reject incomplete or inconsistent records.

MLOG memory is numeric. Native Object references are never stored as pointers.


## Frame page allocator — PROPOSED

Dynamic task frames use fixed-size logical pages over the unified shared-memory address space.

- `compiler.conf.sharedMemory.pageCells` is the number of Cell-capacity units per logical page. One unit equals one Memory Cell block (64 numeric slots). Suggested initial profile: 32 units/page (2048 numeric slots); this is configurable, not a universal hardware limit.
- One Memory Bank block contains 512 numeric slots and therefore backs eight Cell-capacity units. The page allocator can back a logical page from Cells, Banks or several physical ranges.
- Frames occupy one or more page-aligned logical pages. `frameRef`/`frameBase` is an opaque logical page reference, never a physical link index or raw Cell/Bank address.
- Page ranges are owned by frame owner/generation; overlap is forbidden. Freeing a frame zeroes released numeric slots before reuse.
- Live-frame compaction requires explicit owner quiescence and relocation/pointer publication; the allocator never silently moves an owned frame.

The sectioned schema, independent sectionVersion, capabilityFlags, migration, compression, liveness and frame access operations are specified in [Frame schema](frame-schema.md). The task instance owning a frame is its only writer of frame sections. Scheduler may read a stable header/directory for dispatch decisions but cannot update frame sections. Allocator metadata is mutated only by the serialized RTOS memory owner.
