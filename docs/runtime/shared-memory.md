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

## Concurrency

Нельзя предполагать, что несколько MLOG read/write команд образуют атомарную транзакцию. Shared records используют single-writer ownership либо versioned sequence protocol (write-in-progress / completed version). Readers проверяют согласованность multi-cell record. Scheduler queues and task contexts обязаны иметь version/sequence validation.
