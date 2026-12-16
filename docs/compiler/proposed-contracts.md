# PROPOSED: compiler pipeline, IR and runtime contracts

**Статус документа: PROPOSED.** Это спецификация контрактов и порядка реализации, а не описание уже существующего кода. Наличие описания в проекте не означает, что соответствующий pass, runtime-компонент или Agent API уже реализован. Переход PROPOSED → ACCEPTED требует отдельного подтверждения.

## Область действия и терминология

Документ фиксирует взаимосвязанные контракты compiler pipeline, промежуточных представлений, lowering асинхронных конструкций, контекста динамической задачи, автоматической вставки Yield, сегментации и runtime-интеграции.

Три понятия не взаимозаменяемы:

- **wait** — ожидание времени или условия. Все Mlogly wait-конструкции разворачиваются compiler в polling-логику на основе @second; нативная Mindustry-инструкция WaitI в Mlogly не генерируется.
- **yield** — передача управления RTOS scheduler с фиксацией точки продолжения динамической задачи.
- **safe point / automatic yield** — допустимая граница, которую compiler обнаруживает или вставляет. Для static-задачи safe point сам по себе не выполняет RTOS context switch.

Пути ниже относятся к корню ZIP VFS проекта. IDE, реализация pass'ов, реестр IDE и browser runtime в ZIP проекта не помещаются.

## 1. Compiler pipeline как артефакт проекта

### 1.1. Принцип

Mlogly использует data-driven pipeline. Проект хранит **композицию зарегистрированных pass'ов и конфигурацию конкретного проекта**, но не реализацию compiler pass'ов.

Код pass'ов поставляется IDE. Проект ссылается на реализации через стабильный passId из реестра IDE. Это обеспечивает:

- воспроизводимость: из проекта можно восстановить набор стадий, их конфигурацию и детерминированный порядок;
- инспектируемость: IDE отображает граф pipeline и показывает узел/pass, на котором возникла диагностика;
- расширяемость: MVP допускает только pass'ы из реестра IDE; v2 может разрешить пользовательский JS-модуль в проекте.

Один passId может использоваться в нескольких проектах с разными per-project config. Например, один и тот же Yield Inserter может работать со стратегиями loop-backedge, budget-aware или conservative.

### 1.2. VFS

Предлагаемая компиляторная часть VFS:

    /rtos/compiler/
      compiler.conf
      pipeline.graph.json
      passes/
        <passId>.conf.json
      custom/
      schemas/
        pass-registry.version

Назначение:

- **compiler.conf** — общие параметры сборки и target: версия игры/мода, доступные профили процессоров, instruction budgets или правила их получения, настройки ожидания и ограничения lowering/runtime.
- **pipeline.graph.json** — узлы и направленные связи pass'ов, entry points, явный порядок и гарантируемые версии контрактов.
- **passes/<passId>.conf.json** — per-project overrides defaults конкретного pass'а.
- **custom/** — резерв для пользовательских pass'ов v2. В MVP каталог отсутствует либо пуст.
- **schemas/pass-registry.version** — версия реестра IDE, с которой проект совместим.

Реализация pass'ов и базовые defaults остаются частью IDE. Проект хранит только ссылки, локальную конфигурацию и выбранную композицию.

### 1.3. Контракт pipeline.graph.json

Основные поля:

- **nodes[]**: { id, passId, configRef, enabled }. id уникален в пределах графа; passId ссылается на реестр IDE; configRef указывает на проектный файл в passes/.
- **edges[]**: { from, to, port }. Связь направлена от producer к consumer. port обозначает именованный контракт порта, например in.hir, out.hir, in.diag или out.diag.
- **entry** — список nodeId, с которых начинается обход.
- **order** — полный явный топологический порядок узлов. Compiler обязан соблюдать его, даже если существует несколько допустимых топологических сортировок.
- **guarantees**: { irVersion, diagSchemaVersion } — версии IR и диагностического контракта, которые гарантирует этот граф.

При фиксации JSON Schema необходимо однозначно определить, как edge связывает output-порт источника и input-порт получателя. В текущей записи с единственным полем port это не полностью выражено, поскольку имена out.* и in.* относятся к разным концам связи. До утверждения схемы нельзя молча трактовать неоднозначность по-разному в разных реализациях.

### 1.4. Проверка графа

При загрузке проекта compiler обязан проверить:

1. Каждый passId существует в реестре IDE и совместим с заявленными irVersion и schemaRef.
2. Конфигурация каждого узла соответствует схеме pass'а и находится в допустимом configRef-пути внутри VFS.
3. Порты соединены по типам и направлениям. У каждого обязательного input-порта ровно один producer; у output-порта не более одного consumer, если fan-out явно не разрешён контрактом pass'а.
4. В графе нет циклов.
5. order содержит согласованный топологический порядок и не противоречит edges.
6. Все обязательные стадии Frontend, Semantic, Backend и Verify присутствуют, включены и достижимы из entry.
7. Отключение обязательного pass или обязательной стадии является ошибкой загрузки/валидации проекта, а не поводом молча пропустить обработку.
8. Стадии и связи не нарушают порядок уровней L0–L8. Например, результат L2 не может быть подключён как вход L0.

### 1.5. Реестр pass'ов IDE

IDE поставляет статический манифест pass'ов. Запись pass'а включает:

- passId и version;
- stage — один из логических уровней L0–L8;
- inputPorts[] и outputPorts[] с типами/версиями артефактов;
- requiredCapabilities[];
- schemaRef;
- defaults и правила совместимости конфигурации.

Реестр отвечает за то, **что и как реализует pass**. pipeline.graph.json отвечает за то, **как проект соединяет pass'ы**. Эти обязанности не смешиваются.

### 1.6. Артефакты на границах pass'ов

У каждого pass есть типизированные входные и выходные артефакты. В частности, Frontend получает Block Environment — собранное описание доступного языка и target-среды, а не только сырые Blockly blocks.

Block Environment как минимум агрегирует:

- базовые блоки Mlogly;
- блоки и exports подключённых libraries;
- library functions и library-defined types;
- реестр нативных команд активной игры/мода и версии его схемы;
- нативные типы, параметры и ограничения команд;
- capabilities и instruction-budget profile допустимых процессоров;
- system, memory и link definitions;
- target game/mod version и идентификаторы применённых schema snapshots.

Выходы стадий должны быть самостоятельными версионируемыми структурами данных. Склеивание нескольких стадий в один физический процесс в MVP допустимо, но не отменяет межстадийные контракты и возможность инспектировать промежуточные артефакты.

### 1.7. Полный план потоков выполнения

Результат компиляции должен включать машиночитаемый JSON-объект всех созданных execution threads/instances/segments, а не только набор MLOG-файлов.

Предлагаемое место: **build/execution-threads.json**. Это build manifest, а не замена MLOG и не часть out/.

Минимальный состав:

- идентификаторы сборки и ревизии проекта;
- hash pipeline graph, версии реестра pass'ов, IR и target game/mod schema;
- target и processor profiles;
- executionThreads[] — полный список созданных логических потоков/instances;
- для каждой записи: threadId, taskId, instanceId, cloneOrdinal, executionClass, threadCount, processor assignment, segment chain, entry continuation, continuation table reference, frame schema/version, yield points, wait states, required capabilities, link bindings и зависимости;
- ссылки на сгенерированные scheduler/master/slave/firmware modules;
- diagnostics и причины отклонённого/неразмещённого instance.

threadCount и segment count — разные измерения: один instance может иметь последовательную цепочку сегментов; сегменты одного instance не исполняются одновременно. Несколько instances одной задачи независимы друг от друга.

## 2. Формальный IR

### 2.1. Контрактные уровни L0–L8

Уровни задают логические границы данных. Они не требуют отдельного процесса или отдельного JS-модуля на каждый уровень.

| Уровень | Стадия | Вход | Выход | Обязательные инварианты |
|---|---|---|---|---|
| L0 | Frontend | Blockly MIPS / MLOG text | AST | Сохраняются blockId и span |
| L1 | Semantic | AST | TypedModel | Типы выведены, effects присвоены, symbols разрешены |
| L2 | HIR | TypedModel | CFG + HIR basic blocks | Явные def-use; нет неявных переходов |
| L3 | Async lowering | HIR | StateMachineIR | wait/spawn/join/try/cancel представлены явными состояниями/переходами |
| L4 | Scheduling | StateMachineIR | ContinuationIR | Safe points расставлены, frame layout зафиксирован |
| L5 | Processor lowering | ContinuationIR | ProcessorIR | Инструкции привязаны к типу процессора, link references разрешены |
| L6 | RTOS generation | ProcessorIR + kernel contract | ModuleSet | Scheduler/master/slave/firmware представлены отдельными модулями |
| L7 | Backend | ModuleSet | MLOG text + source map | Labels, jumps и layout финализированы |
| L8 | Verify | MLOG + metadata | VerifiedBundle | Проверены лимиты, переходы, ссылки и source maps |

MVP может физически объединить L0+L1 и L5+L6+L7. Структуры данных, входы/выходы и инварианты соответствующих границ всё равно должны существовать.

### 2.2. Общие инварианты IR

**Source mapping обязателен на всех уровнях.** Каждый IR-узел и сгенерированная инструкция несут origin, включающий blockId и source span. Для синтетических узлов сохраняется связь с породившим их исходным узлом/конструкцией. Потеря происхождения — дефект pass'а и диагностируется на L8.

**Effects присваиваются на L1.** Каждый вызов/команда получает effectClass. Effects сохраняются как минимум до L4, поскольку Yield Inserter и Task Splitter используют их для определения безопасных границ и replay policy.

**Deterministic naming.** Имена tmp_*, lbl_* и ctx_* детерминированы от passId, stableNodeId и локального ordinal. Термин ordinal используется для порядкового номера генерации и не смешивается с нативным @counter процессора. Повторная сборка одинаковых входов и версий должна порождать идентичный MLOG.

**CFG-инвариант L2.** Каждый basic block имеет явный terminator: jump, branch, return, yield или raise. Неявный fall-through запрещён.

### 2.3. Минимальные семейства семантики и lowering

Это перечень семейств операций, для которых compiler должен иметь определённую семантику и стратегию lowering. Он не утверждает, что все соответствующие блоки уже входят в текущий каталог Mlogly.

- Выражения: literals, arithmetic, comparisons, boolean logic, casts/conversions, bitwise operations, selectors.
- Переменные и символы: initialization, assignment, scope resolution, type joins, lifetime, storage class, aliasing.
- Управление потоком: if/else, switch, loops, break, continue, return, labels и jumps.
- Функции: call, arguments, return values, call frames, recursion и inlining.
- Асинхронность и задачи: wait, wait-until, yield, automatic yield, spawn, join, fork, cancel, stop и lifecycle transitions.
- Синхронизация: barriers, queues, channels, shared protocols и synchronization points.
- Исключения: try/catch/finally, raise, propagation, cleanup и failure states.
- Shared memory: cell/bank allocation, read/write, consistency, record layout и validation.
- Objects и links: native object affinity, linked-object resolution, locator DTO, bindings и capabilities.
- Sensing/environment: sensor, radar, lookup, fetch, query и weather operations.
- Building control: state, config, properties и control operations.
- Units: bind, control, locate, radar и spawn.
- World operations: bullets, waves, explosions, effects, status и rules.
- Drawing: primitives, buffers, colors, markers и flush.
- Text/print: formatting, text buffers, print/flush, locale и character operations.
- Audio: sound и music.
- Native synchronization/client operations: sync и client data.
- Libraries: module calls, expansion/inlining, intrinsic blocks, exports и serializers.
- Instrumentation: trace, profiling, diagnostics и source maps.
- Runtime support: context save/restore, dispatch, continuation lookup, scheduler communication и watchdog integration.

Набор нативных команд и точные аргументы берутся из активной command registry, а не фиксируются вручную в compiler.

## 3. wait и yield


### 3.1. Нативный WaitI запрещён

Все конструкции Mlogly wait разворачиваются compiler в polling-программу на основе `@second`. Backend не генерирует нативный Mindustry `WaitI`.

Это сознательный trade-off: static-задача теряет эффективность нативного ожидания и во время ожидания может расходовать весь доступный ей instruction-throughput на busy loop. Выигрыш — единая, явная и сериализуемая семантика wait; динамическая задача может сохранить deadline и быть помещена в RTOS timer queue без активного polling до наступления срока.


### 3.2. Lowering wait(duration)

Каноническая семантика: вычислить absolute deadline один раз на входе и затем проверять его сравнением числовых значений double:

```text
deadline = @second + durationExpr
L_check:
  if @second < deadline: goto L_resume
  goto L_after
L_resume:
  ProcessorYield
  goto L_check
L_after:
  // продолжение после wait
```

Обязательные правила:

1. `@second` в Mlogly language contract — double-значение монотонного wall-clock в дробных секундах. Оно продолжает увеличиваться во время паузы игры. Это целевой контракт Mlogly runtime/target profile, а не утверждение о неизменённом vanilla Mindustry.
2. `deadline` вычисляется ровно один раз при входе: `deadline = @second + durationExpr`. Изменение исходной переменной длительности после входа не меняет уже рассчитанный deadline.
3. Сравнение — floating-point comparison в double domain: `@second < deadline`. Ожидание заканчивается при первой проверке, где сравнение ложно.
4. Контрактная точность — не хуже ±1 processor tick; для профиля 60 ticks/s это примерно ±16.7 ms. Это свойство языка для совместимых target profiles. Во время паузы wall-clock deadline продолжает истекать; если processor не исполняется, завершение наблюдается на первом execution slice после возобновления.
5. L1 отклоняет длительность, если она не числовая, не доказуемо конечная или отрицательная. Диагностический код для отрицательных, NaN и infinite значений — `WAIT_DURATION_NOT_FINITE`; diagnostics.details.reason различает `NEGATIVE`, `NAN`, `POSITIVE_INFINITY`, `NEGATIVE_INFINITY` и `NOT_PROVABLY_FINITE`. Ноль разрешён и завершает wait немедленно.
6. L8 выдаёт предупреждение `WAIT_EXCEEDS_PRACTICAL_HORIZON`, если `duration > maxPracticalWait` из `compiler.conf`. Само значение остаётся допустимым при конечном deadline.
7. Конечность deadline после сложения также проверяется, если диапазон исходного выражения допускает overflow.
8. Каждый syntactic wait site получает отдельный стабильный слот deadline, идентифицируемый через `stableNodeId`. Вложенные wait никогда не делят один слот и не переиспользуют слоты друг друга. Повторный запуск того же wait site после завершения предыдущей активации может использовать его собственный слот.
9. Повторное чтение `@second` в одном processor execution slice может вернуть то же значение. Это не меняет семантику deadline; Processor Yield на обратном ребре обеспечивает следующую проверку на новом slice.

**Target compatibility note.** В текущем upstream Mindustry `GlobalVars.update()` присваивает `@second` из `state.tick / 60f`, а `Logic.update()` увеличивает `state.tick` только внутри ветви `!state.isPaused()`. Поэтому stock upstream не удовлетворяет wall-clock-through-pause контракту. Mlogly target profile обязан предоставить monotonic wall-clock override/adapter для `@second`; без capability `clock.second.monotonic-wall` target несовместим с этой семантикой и сборка/деплой не должны обещать требуемую точность. Источники stock-поведения: [GlobalVars.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/logic/GlobalVars.java), [Logic.java](https://github.com/Anuken/Mindustry/blob/master/core/src/mindustry/core/Logic.java).

### 3.3. wait until(condition)

`wait until(condition)` — отдельная языковая конструкция.

- Если условие состоит только из чистых чтений известных переменных, compiler создаёт `WAITING_CONDITION` и цикл проверки с safe point.
- Если условие обращается к внешнему sensor/object, MVP не строит подписку на sensor. Ожидание выполняется polling; подписки subscribe/unsubscribe остаются расширением v2 и потребуют RTOS protocol.
- Конфигурация периода внешнего polling задаётся в дробных секундах через `waitUntilPollSeconds`, а не в тиках. Рекомендуемое исходное значение для 60-tick/s профиля — `0.0166666667` секунды; целевое значение должно быть согласовано с фактическим профилем игры. Единицы параметра обязаны совпадать с единицами `@second`.
- Для dynamic task scheduler хранит `nextPollDeadline` и не диспатчит instance раньше наступления этой точки; после dispatch условие проверяется повторно. Для static task safe point не переключает RTOS context, поэтому polling остаётся активным и может потреблять instruction-throughput процессора.


### 3.4. Safe point внутри wait

Для static-задачи yield-safe-point — no-op. Processor продолжает исполнять polling loop. Это не означает фиксированные две инструкции на тик или одну итерацию на тик: Logic processor исполняет инструкции до исчерпания доступного per-tick allowance, если instruction не вызвала yield. Поэтому статический wait может занять практически весь доступный `@ipt` throughput на каждом simulation update в течение ожидания. Реальная стоимость зависит от processor profile и должна измеряться.

Для dynamic-задачи safe point сохраняет deadline и logical continuation, затем передаёт управление RTOS:

```text
L_resume:
  ctx.wait.deadline = tmpDeadline
  ctx.resumeContinuationId = continuationId(L_check)
  call rtos_yield
```

Scheduler помещает instance в `WAITING_TIMER(deadline)` и не диспатчит его до достижения deadline по wall-clock `@second`, даже если game simulation paused. Для condition polling аналогично используется `WAITING_CONDITION(nextPollDeadline)`. Если во время pause processor не исполняет MLOG, просроченный wait становится READY и завершается на первом доступном execution slice после resume.

### 3.5. Инвариант L3

После L3 в IR не остаётся атомарной операции wait. Используются явные TimerWait(deadlineSlot, checkContinuation, afterContinuation) и ConditionWait(condition, pollingPolicy, ...). На L4 и выше они представлены CFG/state transitions и могут сериализоваться.

## 4. Контекст динамической задачи


### 4.1. Frame layout

Dynamic frame — a versioned, serializable, section-composed structure. Sections are independently addressable by name and independently versioned.

| Section | Required | Contents | Presence/version rule |
|---|---|---|---|
| header | yes | taskId, instanceId, segmentId, resumeContinuationId, schemaVersion, capabilityFlags, frameBase | Fixed header; its own section version |
| locals | yes | live local variables at safe point | Present even when empty; own sectionVersion |
| temps | no | temporaries live across Yield | Present only when required; own sectionVersion |
| control | no | loopState[], callStack[], exceptionState, awaitingOp | Present only when required; own sectionVersion |
| clock | no | wait.deadline slots, poll.next, timerQueueRef | Present only when required; own sectionVersion |
| extensions | no | namespace-keyed extension payloads | Present only when required; per-namespace version |

Presence is computed by L4 from the continuation's constructs and liveness. L4 records section-presence capability bits in `header.capabilityFlags`; runtime/scheduler reads only the sections required by the continuation. A missing required section is `CTX_SCHEMA_MISMATCH`, not an empty default.

### 4.1.1. Schema evolution

- `header.schemaVersion` is a monotonically increasing integer identifying the frame schema revision.
- A runtime supporting version N accepts compatible frames with `schemaVersion <= N). A frame with a higher version is rejected with `CTX_SCHEMA_TOO_NEW`.
- Additive evolution may add optional sections/fields. New runtimes must continue to read older compatible frames; optional unknown extension sections may be ignored only when not required by the frame's capabilityFlags/continuation.
- Removing a field, changing its meaning, changing numeric encoding or making an optional section mandatory requires a new incompatible schema revision and an explicit migration path.
- Each section carries its own `sectionVersion`; a mismatch reports `CTX_SCHEMA_MISMATCH` with the section name and expected/actual versions.
- Automatic migration is restricted to additive changes (supply zero/default for absent optional fields/sections). A semantic migration is never guessed; runtime rejects with a section-specific mismatch.
- Runtime never reads a frame with a schema version newer than it supports, even if the producer claims the new fields are optional.

### 4.1.2. Page-based shared-memory layout

Frame storage is allocated in fixed-size logical pages over the unified shared-memory address space, not as one flat contiguous Cell record.

- `compiler.conf.framePageSizeSlots` defines the number of numeric shared-memory slots per page; proposed default is 32 slots.
- One physical Memory Cell provides 64 numeric positions; one Memory Bank provides 512. The page allocator abstracts both, and may place pages across either physical kind.
- A frame consumes one or more pages and is aligned to a page boundary. `header.frameBase` is an opaque reference to the first logical page, not a physical link index or raw processor-local address.
- `frameRef` remains stable at the logical allocator layer while page-to-physical bindings are resolved through the per-processor memory inventory.
- Exhaustion returns `FRAME_MEMORY_EXHAUSTED`; the allocator never silently overlaps regions or compacts a live frame without an explicit relocation protocol.

### 4.1.3. Liveness, compression and zeroing

- Backward liveness analysis puts into locals/temps only values defined before a safe point and used after it.
- Native Building/Unit/Object references are never serialized. A live native Object promotes the task to static under the existing task model.
- Optional compression runs through `mly.frame.compress`, configured at `passes/mly.frame.compress.conf.json`. It is disabled by default. A compressed frame sets `COMPRESSED` in capabilityFlags; a runtime without that capability returns `CTX_COMPRESSION_UNSUPPORTED`.
- Unused/released slots are zeroed before page reuse. Numeric shared memory does not contain native null pointers; null-like values must use a schema-defined validity tag plus zeroed payload.

### 4.2. Continuation и @counter

Поле задачи называется **resumeContinuationId**. Названия programCounter, taskCounter и аналогичные имена для сохранённой позиции задачи не используются.

- **@counter принадлежит нативному processor executor** и обозначает позицию текущей MLOG-инструкции. Это не поле сериализуемого состояния Mlogly task.
- resumeContinuationId — логический индекс в таблице продолжений, а не MLOG-адрес, не номер инструкции и не значение @counter.
- Таблица continuation labels генерируется backend на L7 и входит в сгенерированный модуль.
- При restore runtime разрешает resumeContinuationId через совместимую таблицу и переходит к соответствующей логической точке.
- Любое поле в frame, API, scheduler record или JSON manifest, которое обозначает сохранённую позицию задачи, использует resumeContinuationId либо явно типизированную ссылку на него.

### 4.3. Liveness, schema и call stack

- Liveness определяет размер frame. Значение, не живое после safe point, в frame не включается.
- schemaVersion обязателен; каждый секционный layout имеет sectionVersion. Scheduler проверяет schemaVersion, capabilityFlags и версии требуемых секций до dispatch/restore. Слишком новая схема даёт CTX_SCHEMA_TOO_NEW, несовпадение секции — CTX_SCHEMA_MISMATCH.
- Для функций callStack[] хранит записи вида { returnContinuationId, frameBase }.
- Рекурсия ограничивается maxCallDepth из compiler.conf. Статически определяемое превышение диагностируется как CALL_DEPTH_EXCEEDED на L8; для динамически неизвестной глубины используется runtime guard. Неограниченная рекурсия запрещена по умолчанию.
- exceptionState имеет вид { activeTryId, handlerContinuationId, status }. Try/catch lowering использует явные переходы по status; finally оформляется отдельным handler с обязательным re-raise, если исключение явно не подавлено.


### 4.4. Scalable frame schema

Dynamic frame is a named-section, versioned structure with the following contract:

- Mandatory `header`: `taskId`, `instanceId`, `segmentId`, `resumeContinuationId`, `schemaVersion`, `capabilityFlags` and `frameBase`.
- Mandatory `locals`: the live local values; it may be empty.
- Optional `temps`, `control`, `clock` and namespace-keyed `extensions` sections. A section is present only when required by the continuation at that safe point.
- Each section has `sectionVersion`. L4 determines section presence and sets header capability flags. Runtime reads only the sections indicated by the directory/flags.
- A runtime rejects frame schema versions newer than its supported maximum with `CTX_SCHEMA_TOO_NEW`; incompatible known sections produce `CTX_SCHEMA_MISMATCH`. Automatic migration is limited to additive fields with deterministic defaults.
- Frame memory is page-based. `frameBase` is a logical reference to the first page; page size comes from `compiler.conf: sharedMemory.pageCells`. Cell/bank are backing forms, not public frame addresses.
- Backward liveness stores only live-across-yield values. Native Object references promote the task to static and are never serialized.
- Each syntactic wait site receives its own stable frame slot; nested wait slots are not aliased or reused across wait sites.
- Optional compression uses `mly.frame.compress`, the `COMPRESSED` capability flag and a declared codec. Unsupported codecs fail explicitly.
- Unused slots are zero/null initialized before a page is reused.

The complete field, migration, allocator and ownership contract is in [frame schema](../runtime/frame-schema.md).

## 5. Automatic Yield Inserter

### 5.1. Место в pipeline и конфигурация

Yield Inserter — отдельный pass уровня L4 с passId **mly.yield.inserter**. Он работает после построения CFG и вычисления effects, до окончательной сегментации.

Предлагаемый config: passes/mly.yield.inserter.conf.json

- strategy: loop-backedge | budget-aware | conservative;
- maxInstructionsBetweenYields: число;
- allowYieldInsideTry: boolean, default false;
- waitUntilPollSeconds: положительный конечный дробный интервал polling для WAITING_CONDITION; единица совпадает с @second.

### 5.2. Алгоритм

**Шаг 1 — CFG-анализ.** Найти basic blocks, back edges, циклы, call/return, участки с effects и потенциально блокирующие операции (wait, join, внешние sensor).

**Шаг 2 — кандидаты safe point.** Граница блока допустима, если:

- она не находится внутри неделимого lowering-блока;
- предшествующая операция с side effect завершена;
- все live values сериализуемы; нативный @counter и transient-регистры не сериализуются как continuation;
- восстановление не меняет порядок наблюдаемых effects;
- граница не находится внутри try-региона, если allowYieldInsideTry=false.

**Шаг 3 — обязательные точки.**

- Каждая back edge потенциально бесконечного цикла должна иметь safe point; отсутствие приводит к UNBOUNDED_LOOP_WITHOUT_SAFEPOINT.
- Каждый wait имеет safe point по построению.
- Каждый join имеет safe point для WAITING_JOIN.
- spawn имеет согласованную safe point/lifecycle boundary для публикации нового instance и передачи управления.

**Шаг 4 — бюджет.** Для budget-aware оценивается стоимость инструкций между соседними safe points. Если превышен maxInstructionsBetweenYields, вставить дополнительный safe point на ближайшей допустимой границе. Если это невозможно, завершить сборку с NO_SAFEPOINT_WITHIN_BUDGET.

**Шаг 5 — инструментация.**

- Static task: safe point — no-op либо отладочная yield-hint без RTOS-вызова.
- Dynamic task: сохранить live frame, записать resumeContinuationId следующей точки и вызвать RTOS yield.
- Стоимость save/restore/dispatch добавляется к модели стоимости до Task Splitter. Splitter пересчитывает бюджет с учётом этой стоимости.

**Шаг 6 — fairness.** Для цикла с доказанной верхней границей итераций дополнительный safe point может быть опущен, если N × cost(body) меньше maxInstructionsBetweenYields. При conservative safe point ставится всегда.

### 5.3. Постусловие L4

Для каждого dynamic execution segment количество инструкций между любыми двумя соседними safe points не превышает maxInstructionsBetweenYields после учёта save/restore overhead. L8 проверяет это по окончательному MLOG, а не только по предварительной оценке.

## 6. Async-конструкции

### 6.1. spawn и join

**spawn(fn, args):**

- На L3 создаётся instanceId и header дочернего instance, запись публикуется в shared memory, статус становится READY.
- Родитель получает childHandle = { instanceId }.
- Для static-задачи spawn допустим только когда child также static и для него заранее зарезервирован resident slot. Иначе SPAWN_REQUIRES_DYNAMIC либо отдельная allocation-диагностика.
- threadCount задаётся в project config или task annotation. Резервирование static slots выполняется на этапе compile/deployment, а не произвольным runtime-клонированием.

**join(handle):**

- На L3 родитель переводится в WAITING_JOIN(childInstanceId).
- На L4 join содержит safe point и проверяет child.status ∈ {DONE, FAILED, CANCELLED}.
- FAILED пробрасывается в текущий catch, если он применим; иначе выдаётся JOIN_CHILD_FAILED.
- Поведение отмены дочерних instances задаётся cancelPropagation: recursive | detach. Default предлагаемое значение — recursive.

### 6.2. try/catch/finally

- L3 вводит явное exceptionState и диапазон continuation IDs для try-региона.
- raise(err) переходит к handlerContinuationId, если activeTryId установлен; иначе переводит task в FAILED и порождает UNHANDLED_EXCEPTION.
- finally выполняется всегда; после его тела выполняется re-raise исходного исключения, если оно не подавлено явно.
- Yield внутри try запрещён по умолчанию через allowYieldInsideTry=false. При разрешении yield внутри try исключение может быть обработано только на следующем safe point; это часть выбранной семантики, а не прозрачное продолжение обычного call stack.


### 6.3. Effects taxonomy and registry manifests

The v1 effect taxonomy is closed: `pure`, `readOnly`, `idempotentWrite`, `nonIdempotentWrite`, `blocking`, `throws`. Primitive block effects come from versioned block-family manifests shipped with the IDE registry, not from compiler hardcoding.

Each manifest declares `blockManifestVersion`, `effectSchemaVersion` and for each block: `blockId`, lowering descriptor/ID, input/output types, `effectClass`, `safePointAfter`, serializability, serializer requirements, target capabilities, cost model and optional replay policy.

Composite effects are normalized `effectClasses[]` produced by the versioned join algebra in [effects.join.table](effects.join.table.md). `nonIdempotentWrite` dominates `idempotentWrite` for replay classification; `blocking` and `throws` remain orthogonal traits. A new effect class requires a new effectSchemaVersion.

The safe-point policy values are `always`, `afterCommit`, `never` and `conditional`. Yield Inserter combines this metadata with CFG, liveness, atomic lowering regions, effect ordering and try-region rules; a manifest candidate is not an unconditional insertion command.

### 6.4. cancel и stop

- cancel(instanceId) переводит instance в CANCELLING. Изменение scheduler state должно проходить через сериализованного владельца состояния и version validation; версия сама по себе не является hardware CAS.
- На следующем safe point task видит cancellation request, выполняет обязательную cleanup/finally-логику и переходит в CANCELLED.
- Отмена WAITING_TIMER удаляет или инвалидирует соответствующую timer-queue запись; instance становится CANCELLED.
- При cancelPropagation=recursive родитель инициирует отмену живых дочерних instances.
- stop processor/task и cancel instance — разные операции: stop не должен молча обходить cleanup-контракт задачи.

## 7. Task Splitter и размещение

### 7.1. Вход

ContinuationIR после Yield Inserter, estimates instruction cost, effects, safe points, frame layout, processor profiles и command registry.

### 7.2. Greedy partition с обратной связью

Для каждого dynamic segment:

1. Вычислить budget = processor.instructionBudget − rtosOverhead(processor) − dispatchOverhead(processor) − saveRestoreOverhead(segment).
2. Упаковать максимальный безопасный последовательный префикс, заканчивающийся на safe point.
3. Не разрывать неделимую операцию, try-регион, join/spawn transition или другой контрактный участок.
4. При переполнении откатиться к предыдущему safe point. Если подходящей границы нет, выдать CANNOT_SPLIT_SAFELY; нельзя разрезать код посреди операции.
5. Пересчитать saveRestoreOverhead для нового разбиения и повторять до тех пор, пока каждый сегмент помещается.
6. Окончательную корректность подтверждает L8 по сгенерированному MLOG; оценки не заменяют проверку готового кода.

Static tasks splitter не делит. Для них проверяется, что полный image вместе с необходимым resident context и RTOS overhead помещается в program-size instruction limit одного допустимого processor. При переполнении — STATIC_TASK_OVERFLOW.

### 7.3. Размещение static instances

threadCount=N требует N полных program images и N совместимых resident slots.

Предлагаемая форма Slot:

    {
      processorId,
      instructionBudgetRange,
      linkBindings[]
    }

Slot allocation — compile/deployment phase. Для каждой копии проверяются processor eligibility, budget, resident storage и link bindings.

Если slots недостаточно, STATIC_SLOT_UNAVAILABLE должен сообщать requested count, available count и причины недоступности. По умолчанию назначение N копий all-or-nothing; запуск меньшего количества требует явной policy пользователя.

Каждая копия может иметь собственный physicalLink на processor, но общий logicalMemoryId. L8 проверяет, что физическая привязка не используется одновременно для разных logical IDs. Static clone capacity не выводится из количества task segments.

### 7.3A. Разделение program-size budget и runtime throughput

Program-size limit — максимальное число инструкций в загруженном MLOG image. Runtime throughput — число инструкций, которое processor исполняет за simulation tick, задаваемое его @ipt/processor profile. Это разные ресурсы и разные измерения; Task Splitter не должен путать размер MLOG с объёмом исполнения за тик.

Static wait содержит короткий код, поэтому сам по себе почти не увеличивает program-size limit. Но его polling loop может непрерывно расходовать доступный runtime throughput: в актуальном upstream LogicBlock execution loop вызывает executor.runOnce(), пока accumulator позволяет исполнить инструкцию, и останавливается раньше только при executor.yield. Поэтому оценка «две инструкции на тик» неверна как общая модель использования ресурса. Для длительного static wait нужно измерять фактическое количество исполнений и долю доступного @ipt. Dynamic wait, помещённый в timer queue, не должен spin-исполняться на протяжении ожидания.

### 7.4. Command registry как вход

Task Splitter получает effectMap и costModel из актуального command registry, включая данные активной игры/мода и процессорного профиля. Нельзя хардкодить стоимость команды в splitter. Стоимость обычной команды может оцениваться одной инструкцией, но draw и другие специальные команды могут иметь дополнительную фактическую стоимость. Cost model калибруется на живой игре; estimates перепроверяются по финальному output.

## 8. Runtime integration

### 8.1. Assignment slots и version checks

Запись назначения может включать state, version, taskId, instanceId, segmentId, owner, continuationRef и dispatch identity.

Требуется сохранить уже принятый принцип RTOS: **master — единственный writer dispatch slots и scheduler ownership**; worker пишет только собственные result/telemetry mailboxes. MLOG не предоставляет CAS, поэтому конкурентная схема multi-worker read→check→write→re-read не считается атомарным claim-протоколом и не должна возвращаться как решение гонки.

Version используется для обнаружения устаревших сообщений/записей и отклонения событий, не соответствующих текущему assignment. Изменения slot state сериализуются через active master. Завершение может выставить DONE; перевод в FREE с увеличением version выполняет scheduler/master по установленному протоколу.

### 8.2. Телеметрия

Базовый уровень телеметрии включает:

- lastInvocationTick;
- lastYieldTick;
- workUnitsCompleted;
- queueDepth;
- heartbeat/progress sequence.

Дополнительно может считываться изменение @counter между измерениями, если target это позволяет. @counter — позиция следующей MLOG-инструкции, а не непосредственный счётчик реально исполненных инструкций; @counter-delta является только косвенным сигналом продвижения и не может без калибровки называться CPU utilization или точным instruction count.

Нормированная нагрузка может оцениваться через instructionsPerTick / calibrationCoefficient. Коэффициент привязан к типу процессора и периодически калибруется повторно, поскольку нагрузка игрового мира меняет фактический throughput. В интерфейсе показатель называется estimated load/capacity, а не CPU percentage, если нет прямого достоверного измерения.

### 8.3. Failover и replay

Используется cold-standby master. Epoch переносится монотонно и детерминированно из подтверждённого состояния, но сам по себе epoch не fencing-механизм.

Перед promotion standby обязан доказать, что прежний master fenced/disabled либо authoritative provider подтвердил его отсутствие. Только после этого разрешается стать единственным writer и назначить следующий epoch. При невозможности доказать fencing dispatch остаётся frozen/degraded.

При recovery RUNNING assignments умершего owner могут быть возвращены в READY только при наличии checkpoint либо replay-safe effects. Предлагаемое replay-safe множество: pure, readOnly, idempotentWrite. nonIdempotentWrite не переигрывается автоматически. Неоднозначный результат non-idempotent операции переводится в FAILED/OUTCOME_UNKNOWN, если checkpoint не доказывает безопасное продолжение.

### 8.4. Wire-level Agent API

Общая форма сообщения:

    request:
      apiVersion
      op
      requestId
      payload

    response:
      apiVersion
      requestId
      status
      payload | error

Transport — сменный adapter (HTTP/WS); core API не зависит от транспорта. Несовместимый apiVersion отклоняется как UNSUPPORTED_API_VERSION до частичного выполнения операции.

MVP minimum включает processor discovery/state, commands list/argument metadata/validation, cell/bank read/write, variable get/set, supported object state get/set, processor stop/pause/resume/restart, bounded trace/history, build/upload, debug session, capability negotiation и operation status. Namespaced operation IDs и wire envelope определены в §8.5.

Полный API каталог должен охватывать как минимум следующие домены:

- discovery и state: processors, processor capabilities, processor state, topology, active game/mod schema;
- processor lifecycle: load/deploy, pause, resume, stop, restart, reset и control state;
- memory: cell/bank inventory, logical/physical mapping, read/write, allocation, reservation, consistency diagnostics;
- variables: get/set/list для super/global/local, metadata, inferred types и scopes;
- objects и links: enumerate/resolve links, inspect linked object, validate bindings и link profiles;
- task/runtime: list/create/start/spawn/join/cancel/stop instances, task state, queues, assignments, segments и scheduler state;
- telemetry: heartbeats, invocation/yield ticks, throughput, queue depth, capacity estimates, faults и watchdog state;
- debug: trace/history, snapshots, source mapping block→IR→segment→MLOG range, diagnostics и runtime events;
- build/deploy: validate project, build/compile, inspect build, query artifacts, buildBlock, validate deployment и report placement;
- command/game domains: sensors, radar, lookup/fetch/query, building control/config/properties, unit bind/control/locate, world/effect/rule operations, drawing, text/print, audio, sync и client data;
- libraries and metadata: enumerate modules/exports/types, inspect descriptors, serializers, dependencies и command schemas.

Этот перечень задаёт домены проектирования API. Точные op IDs, payload schemas, permissions/capabilities и error codes должны быть объявлены в отдельном versioned API registry; нельзя считать приведённые домены исчерпывающим списком конкретных операций.


## 8.5. Namespaced Agent API v1 wire contract

This section formalizes the existing HTTP/WebSocket Agent API as a transport-agnostic, versioned protocol. Compiler domain contracts remain separate from the Agent API transport/service implementation. The API can be implemented by the target Agent/game integration without requiring the in-game editor UI modification phase to move earlier in the roadmap.

### Message envelope

Every request uses:

```json
{
  "apiVersion": "1.0",
  "requestId": "uuid",
  "op": "commands.validateCommand",
  "payload": {},
  "meta": {
    "timeoutMs": 5000,
    "idempotencyKey": "optional-for-reads-required-for-writes",
    "clientVersion": "ide-version",
    "sessionId": "optional-session-id",
    "target": "optional-processor-or-runtime-target"
  }
}
```

Every response uses:

```json
{
  "apiVersion": "1.0",
  "requestId": "uuid",
  "status": "ok",
  "payload": {},
  "error": null
}
```

Allowed response status values are `ok`, `error` and `partial`. On error, `error` contains `code`, `message`, optional structured `details` and `retryable`. A partial response contains the completed portion plus a structured continuation/operation identity.

Server-to-client events use:

```json
{
  "apiVersion": "1.0",
  "event": "debug.trace",
  "payload": {},
  "sequence": 123
}
```

Event sequence is monotonically increasing within its event stream/subscription. A sequence gap is explicit; the client must recover retained events or request a snapshot rather than silently pretending the stream is complete.

### Namespaces and operations

| Namespace | MVP operations | Extension operations |
|---|---|---|
| `core` | `ping`, `getCapabilities`, `getVersion`, `getOperationStatus` | `versionChanged` event, operation cancellation |
| `processors` | `list`, `getState`, `getVars`, `setVar`, `pause`, `resume`, `restart`, `stop` | `step`, `trace`, `getInstructionCount` |
| `commands` | `listCommands`, `getCommandArgs`, `validateCommand` | `subscribeCommandChanges`, `unsubscribeCommandChanges` |
| `memory` | `readCell`, `writeCell`, `readBank`, `writeBank` | `bulkRead`, `bulkWrite`, `watchMemory`, `unwatchMemory` |
| `objects` | `getState`, `setState` for provider-exposed fields | property discovery and revision inspection |
| `debug` | `createSession`, `getState`, `getTrace` | `subscribeTrace`, `unsubscribeTrace`, `setBreakpoint` |
| `build` | `buildBlock` | `destroyBlock`, `buildProgram`, `patchProgram` |

The previous mandatory MVP inventory remains binding: processor discovery/state; cell/bank read/write; variable get/set; supported object state get/set; stop/pause/restart; bounded trace/history; block/program build/upload; command listing/argument metadata/validation; debug session creation; capability negotiation; and operation-status inspection.

Unknown operations return `UNSUPPORTED_OP` with `retryable=false`. The client must call `core.getCapabilities` before using optional operations.

### Capability discovery

`core.getCapabilities` returns:

- `supportedVersions[]`;
- `namespaces` mapping each namespace to supported operation names and versions;
- `limits` such as `maxTraceEvents`, `maxBulkRead`, `maxTimeoutMs` and `idempotencyTtlMs`;
- `gameVersion`, `modVersion`, provider identity and schema revision.

The IDE caches capabilities and invalidates the cache when a `core.versionChanged` event announces a game/mod/provider schema change.

### Idempotency, timeouts and retry

- `meta.idempotencyKey` is mandatory for every mutating operation, including memory writes, variable/object writes, processor lifecycle changes and build/destroy/patch operations.
- The server stores completed write responses by idempotency key for at least the advertised `idempotencyTtlMs`; a duplicate key returns the original outcome and does not execute the mutation twice.
- Read operations are naturally idempotent; a key is optional.
- A mutation timeout is an ambiguous outcome, not proof of failure. The client queries `core.getOperationStatus` using the operation identity before attempting any retry.
- `retryable=true` is reserved for explicitly transient failures. Validation errors, stale identity and unsupported operations are not retryable without changing the request.
- When the server cannot finish before `meta.timeoutMs`, it returns `TIMEOUT` or `partial` with an operation identity and progress; it must not silently discard a completed mutation.

### Backpressure and subscriptions

- Push subscriptions return a `subscriptionId`; closing a panel/client subscription requires the matching unsubscribe operation.
- On a sequence gap, the client requests trace/event history from the last accepted sequence. If retention has expired, the server declares the gap and supplies the earliest retained sequence/snapshot.
- Server backpressure returns `BACKPRESSURE`, `retryable=true` and `details.retryAfterMs`; the client respects that delay.
- Rate limits return `RATE_LIMITED` with a retry hint.

### Command validation

`commands.validateCommand` validates against the active game/mod command registry, not an IDE-hardcoded table. A successful response includes `valid`, normalized operation/arguments, `effectClass` or `effectClasses[]`, `effectSchemaVersion`, estimated cost and required capabilities. Invalid responses identify `argIndex`, expected type and allowed values where applicable.

### Versioning, transport and security

- `apiVersion` uses major.minor. Major versions are incompatible; minor versions add optional fields or operations.
- Every request/response/event carries apiVersion. A major mismatch returns `UNSUPPORTED_API_VERSION` before any partial mutation.
- HTTP/JSON is the MVP request/response transport (POST `/api/v1/agent`). WebSocket carries the same versioned event envelope and subscription streams.
- The core protocol depends on request/response and event abstractions, not HTTP or WebSocket internals.
- Authentication token is scoped to the paired local Agent. It is not stored in the project VFS or logged. The default CLI host binds to loopback, validates browser Origin, authorizes operations by capability and audits mutations. LAN access requires explicit pairing and transport protection.


## 9. Порядок реализации

Последовательность закрытия пробелов:

1. Formal IR: L1–L4 структуры, артефакты, инварианты и source mapping.
2. Async lowering: wait→@second polling с float/clock semantics и duration validation, затем yield/spawn/join/try/cancel.
3. Context model: frame layout, liveness, schema version и resumeContinuationId.
4. Yield Inserter: CFG safe-point analysis, обязательные точки и budget control.
5. Task Splitter: greedy partition с feedback и static slot allocation.
6. MLOG backend + Verify: codegen, relocation, labels/layout и статическая проверка лимитов.
7. Runtime integration: assignment protocol, telemetry, failover и timer queue.
8. Agent API: wire contract, command registry, validation, debug/runtime operation catalog.

Главный риск порядка реализации: начать Task Splitter или Scheduler до фиксации IR, effects, safe points, frame layout и assignment/claim protocol. В таком случае разбиение и runtime начнут опираться на несовместимые предположения, а последующая переделка затронет сразу несколько уровней. Это ограничение реализации подробно зафиксировано в [критериях архитектурной готовности](architecture-readiness.md).


## 10. OPEN: оставшиеся вопросы до перевода в ACCEPTED

1. Уточнить endpoint port representation в edges[]: одна связь должна однозначно называть output-port producer и input-port consumer.
2. Определить конкретную сериализацию continuation table и правила совместимости при обновлении MLOG.
3. Уточнить exception/finally поведение при cancellation и разрешённом yield внутри try.
4. Зафиксировать timer queue и WAITING_CONDITION protocol с учётом фактических возможностей MLOG.
5. Согласовать Slot version transitions с действующим single-writer master/worker mailbox contract; не использовать version как замену CAS.
6. Определить измеряемую стоимость draw и иных специальных команд на живой игре.
7. Уточнить оставшиеся op IDs, permission/capability binding и provider-specific error details Agent API registry.
8. Определить JSON Schema для build/execution-threads.json и его связь с ModuleSet/VerifiedBundle.
9. Для каждого target processor profile измерить runtime throughput и стоимость Processor Yield; не смешивать @ipt и generated program-size limit.
10. Проверить, насколько стабилен @counter-delta как telemetry signal; он не является прямым счётчиком реально исполненных инструкций.

До закрытия OPEN-вопросов эти пункты остаются PROPOSED и не должны трактоваться как уже реализованные гарантии.

## 11. Связанные формальные документы и критерии приёмки

Контракты каждого уровня и обязательные переходы вынесены в [L0–L8 contracts](ir/L0-L8.contracts.md). Сквозные инварианты и требования к property-тестам — в [IR invariants](ir/invariants.md). Критерии готовности, trade-offs, проверки на реальной игре, анти-паттерны и scope следующего архитектурного PR — в [architecture readiness](architecture-readiness.md).

Все эти документы остаются PROPOSED. Написанный контракт не означает, что соответствующая стадия уже реализована.


## 12. Frame schema, effect manifests and Agent API wire contract

The scalable frame schema is normatively specified in [Frame schema](../runtime/frame-schema.md). The machine-readable closed effect taxonomy and composition artifact is [effects.join.table.json](effects.join.table.json), with its human-readable explanation in [effects.join.table.md](effects.join.table.md). Block-family manifests are defined in [base blocks and libraries](../blocks/base-blocks-and-libraries.md). The transport-neutral Agent API envelope, namespaces, retries, capabilities and events are defined in [Agent API](../debug/agent-api.md).

All additions remain PROPOSED. The wait clock language contract is resolved at the semantic level; target conformance still requires a provider that satisfies the wall-clock-while-paused requirement.


Подробные версии динамического frame и effects join algebra вынесены в [frame schema](../runtime/frame-schema.md) и [effects.join.table](effects.join.table.md). Wire-level Agent API v1 расширяет существующий [Debug bridge and Agent API](../debug/agent-api.md). Эти решения остаются PROPOSED.
