# Static and dynamic task model

## Два разных параметра

- **Execution class** определяет сохранение состояния и возможность деления: static или dynamic.
- **threadCount** определяет число независимых копий задачи.
- **Segment count** определяется compiler и не равен threadCount.

Например, dynamic task с threadCount=10 создаёт 10 независимых instances с отдельными local variables. Если compiler разбил программу на 3 сегмента, каждый instance проходит собственную последовательность из 3 сегментов; количество сегментов не умножает threadCount.

## Static task — ACCEPTED

- Полная программа размещается на совместимом processor.
- Задача **никогда не делится** на сегменты.
- На Yield scheduler может получить управление, но program counter, local variables и runtime state остаются в processor-resident context.
- Нет serialization в shared memory и последующего restore.
- Экземпляр закреплён за допустимым processor/context slot.
- Любая native Mindustry Object variable, используемая задачей, автоматически делает задачу static.
- Если полная программа вместе с необходимой RTOS/dispatch частью не помещается в доступный program budget, compile/placement завершится диагностикой; splitting запрещён.

### Static threadCount

threadCount=N требует N полных копий с независимыми resident contexts и совместимыми link bindings. Это не означает N физических executors внутри одного processor. В текущей модели Mindustry LogicBuild имеет один LExecutor, одну instruction array и один @counter.

**Baseline:** один static task instance на один физический processor. Размещение нескольких static instances на одном processor допускается только после реализации и проверки composite MLOG image с отдельными processor-resident variable namespaces и независимым control-flow state для каждой копии. Все такие instances совместно используют instruction budget и один executor; это кооперативное multiplexing, а не параллельное исполнение.

Static allocation — compile/deployment phase. Для каждой копии проверяются: generated instruction budget с RTOS overhead; processor eligibility; полная link profile; resident variable/Object storage; конфликт с другими назначенными static allocations. При нехватке ресурса выдаётся STATIC_SLOT_UNAVAILABLE. По умолчанию deployment всех N копий — all-or-nothing; запуск меньшего количества допускается только по явной политике пользователя.

Нативные Object references остаются только в локальном resident контексте назначенного processor. Их нельзя переносить на другой processor как часть dynamic continuation. Потеря link после запуска переводит соответствующий instance в FAILED/degraded; автоматическая миграция запрещена.

Подробный контракт — [Static clone allocation proposal](../architecture/proposals/coordination-and-failover.md#4-static-task-clone-allocation).

## Dynamic task — ACCEPTED

- Каждый instance имеет отдельный serializable context.
- При каждом scheduler-visible Yield сохраняются все live values, логическая точка продолжения resumeContinuationId, task/instance ID, текущий сегмент, control-flow state, loop/call state, wait/status/error state и schema version. Нативный @counter принадлежит processor executor и не сериализуется как continuation задачи.
- При возобновлении processor загружает context и продолжает с сохранённой точки.
- Dynamic task можно делить на цепочку последовательных segments, если все split-boundary значения сериализуемы и доступна безопасная точка передачи.
- Instance последовательно исполняет segment 0, Yield/save, segment 1, Yield/save, далее. Два сегмента одного instance не исполняются одновременно.
- Разные instances могут работать параллельно на разных processors.
- Scheduler может распределять новые runnable instances по processor queues согласно измеренной загрузке.

## Object → automatic static promotion

Типы не указываются пользователем вручную. Compiler анализирует все присваивания и типы выходов блоков. Если любой путь присваивает native Mindustry Object, задача автоматически становится static.

Примеры:
- set a = 1 + 1 → num; static promotion нет.
- set a = reactor1 → linked Building/Object; задача становится static.
- Если ветви присваивают number и Object, объединённый тип — mixed/union, содержащий Object; задача становится static.
- Library wrapper над настоящим Building/Unit Object наследует Object semantics.
- Числовой сериализуемый locator record (например, x/y + kind) не является Object; задача может оставаться dynamic, пока не разрешит ссылку в настоящий Object.

Promotion действует на всю task, не только на одну ветвь. IDE показывает блок-причину и присваивание, из-за которого task стала static.

## threadCount — instances, не OS threads

threadCount — положительное целое, количество копий логической задачи. В UI лучше показывать «Потоки / instances» с пояснением «создаёт независимые экземпляры задачи».

- Dynamic N: N отдельных contexts; local variables изолированы по instance. Scheduler распределяет runnable instances по совместимым processor queues. Сегменты каждой копии проходят последовательно.
- Static N: N полных resident instances, закреплённых за совместимыми processor allocations. По умолчанию один instance на физический processor; composite multiplexing — отдельная проверяемая возможность.
- Default 1 — рекомендация, не архитектурное ограничение.
- Глобального искусственного лимита threadCount нет; реальная вместимость определяется игрой, processor topology, generated program sizes и shared memory.

## Eligibility dynamic splitting

Task остаётся dynamic/splittable только если:
1. Все live values на boundary сериализуемы.
2. Нет native Object reference.
3. Program counter и control-flow continuation можно восстановить точно.
4. Side effects имеют определённый порядок при handoff.
5. Следующий processor обладает нужными capabilities и link bindings.
6. Нет неявной привязки к processor-resident object или состоянию, которое не входит в context.
7. Существует безопасная граница до превышения instruction budget.

Static tasks не делятся даже если Object-переменных нет.

## Yield contract

Yield отдаёт управление RTOS scheduler и фиксирует точку продолжения через resumeContinuationId. @counter остаётся внутренней позицией текущего MLOG executor. Для dynamic: полное сохранение context в shared memory. Для static: только смена scheduling state; контекст остаётся в resident slot. Compiler не может вставлять Yield, меняющий наблюдаемую последовательность/временные свойства, без явного safe-point contract.

## Распределение и миграция

Пример dynamic threadCount=10, два подходящих processor: scheduler может распределить 4 instances на один и 6 на другой в зависимости от загрузки. Если одна копия задачи разделена на два сегмента, processor B выполняет второй сегмент только после Yield первого; это не параллелизм внутри одного instance.

Миграция dynamic instance допустима только через complete context handoff. Static instance не мигрирует. Load balancing не меняет threadCount — он меняет размещение runnable copies.

## OPEN

- Максимальная static clone capacity на каждом processor profile и feasibility composite resident multiplexing.
- Требование user-authored Yield vs безопасные compiler-generated Yield points.
- Recovery dynamic context при исчезновении processor после save/до restore.
- Какие global/super operations имеют определённую атомарность/ordering.


## Timer queue, dispatch ownership and reconciliation — PROPOSED

Dynamic waits use the monotonic wall-clock deadline produced by the Mlogly @second target contract. The scheduler records a versioned timer entry containing at least:

- taskId, instanceId and current segmentId;
- waitKind (timer or condition polling);
- deadline or nextPollDeadline in fractional seconds;
- resumeContinuationId and frame schemaVersion;
- dispatch identity/masterEpoch or equivalent generation;
- entry state and cancellation/version metadata.

The scheduler does not dispatch a WAITING_TIMER instance before @second reaches its deadline. WAITING_CONDITION uses the configured waitUntilPollSeconds and re-evaluates the condition after each scheduled poll. The deadline continues to elapse during game pause. Stock Mindustry @second is simulation-time and pauses; the Mlogly target must supply a wall-clock override capability before this contract can be used.

Dispatch assignment ownership remains single-writer: active master writes dispatch slots and scheduler ownership; workers publish to their own inbox/result/telemetry mailboxes. Version fields reject stale messages but do not provide CAS or atomic multi-writer claiming.

On reconciliation after worker/master loss, an old RUNNING assignment is replayed only when its effect set is replay-safe or a checkpoint proves the last committed point. Otherwise the outcome is FAILED/OUTCOME_UNKNOWN; non-idempotent effects must not be duplicated automatically. See [proposed runtime contracts](../compiler/proposed-contracts.md#8-runtime-integration) and [readiness checks](../compiler/architecture-readiness.md#5-live-game-specification-validation).


## Sectioned dynamic frame — PROPOSED

Dynamic contexts use the sectioned, independently versioned frame defined in [frame-schema.md](frame-schema.md). Page size is configured by `sharedMemory.pageCells` in Cell-capacity units. The scheduler validates header schemaVersion, capabilityFlags and required sectionVersion values before restore. Page references are logical frameRef values, not processor-local link indexes. Frame writes are owned by the instance; the scheduler is a read-only header consumer. Page sizing, migration, compression, liveness and zeroing rules are specified in that canonical document.


## Processor Yield inside wait — PROPOSED

Every compiler-generated timed/condition polling backedge ends with an explicit Processor Yield operation. A static task keeps its resident executor and resumes from its processor-local `@counter` on the next execution slice. A dynamic task performs the RTOS frame/queue handoff first and uses Processor Yield as the terminal MLOG instruction of that handoff. A plain `jump` never substitutes for Processor Yield. Each supported processor profile must advertise the separate target/mod capability `processor.yield`; Mlogly never falls back to native WaitI or `wait 0`. Missing support fails compilation/deployment with `PROCESSOR_YIELD_UNSUPPORTED`.
