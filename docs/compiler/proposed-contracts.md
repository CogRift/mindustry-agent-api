# PROPOSED: compiler pipeline, IR and runtime contracts

**Статус документа: PROPOSED.** Это спецификация контрактов и порядка реализации, а не описание уже существующего кода. Наличие описания в проекте не означает, что соответствующий pass, runtime-компонент или Agent API уже реализован. Переход PROPOSED → ACCEPTED требует отдельного подтверждения.

## Область действия и терминология

Документ фиксирует взаимосвязанные контракты compiler pipeline, промежуточных представлений, lowering асинхронных конструкций, persistent context Task Instance, автоматической вставки Yield, сегментации, Worker allocation и runtime-интеграции.

Три понятия не взаимозаменяемы:

- **wait** — ожидание времени или условия. Все Mlogly wait-конструкции разворачиваются compiler в polling-логику на основе @second; нативная Mindustry-инструкция WaitI в Mlogly не генерируется.
- **yield** — cooperative safe point с передачей управления согласно execution class: dynamic сохраняет изменённый context и может переключиться на другой instance той же Task; static сохраняет processor-resident execution state и остаётся на своём единственном instance.
- **safe point / automatic yield** — допустимая граница, которую compiler обнаруживает или вставляет. Для dynamic она включает compile-time may-write save set и continuation; для static она не сериализует execution context и не освобождает Worker для другой задачи/instance.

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

### 1.7. Полный план Worker/Task Instance execution

Результат компиляции должен включать машиночитаемый manifest Task, Task Instance, Worker pool и segment plan. Worker закреплён за одной Task definition; dynamic Worker может последовательно исполнять её разные instances, static Worker — ровно один static instance.

Предлагаемое место: **build/execution-threads.json**. Это build manifest, а не замена MLOG и не часть out/.

Минимальный состав:

- build/project/pipeline/registry/IR/target идентификаторы и schema versions;
- `tasks[]`: taskId, executionClass, requested threadCount (Worker count), allocation mode, allocated Worker IDs;
- `instances[]`: taskId, instanceId, executionClass, initial state/continuation, static/dynamic memory descriptor and lifecycle policy;
- `workers[]`: workerId, boundTaskId, processorIds[], capacity/load profile, capability/link profile, dedicatedInstanceId for static Worker;
- `assignments[]`: Master-owned dispatch identity, workerId, taskId, instanceId, segmentId/segment chain position when dynamic, resumeContinuationId/contextRef when dynamic, lease/epoch binding;
- `segments[]`: dynamic segment IDs and their strictly sequential ordering within each Task Instance;
- dynamic context frame/save-write-set/restore-read-set descriptors; static Task memory allocation descriptors for fixed-size arrays;
- required capabilities, link bindings, Worker-group topology and dependencies;
- generated Master/Worker/scheduler/firmware module references;
- diagnostics, including rejected/unplaced Worker allocations and Task Instances.

`threadCount` requests Worker resources. Task Instance count is created by start/spawn and is independent of Worker count for dynamic Tasks. For static Tasks, each active copy requires exactly one dedicated Worker, so allocated Worker count bounds the concurrently active static copies. Segment count is determined by compiler splitting and applies only to dynamic Tasks. A Worker never executes a different Task definition.

**Accepted allocation policy:** all-or-nothing and explicit partial allocation are supported; default is partial. Automatic allocation growth is `no-auto`: additional capacity does not silently increase Worker count later.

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

Все конструкции Mlogly wait разворачиваются compiler в polling state machine. Backend никогда не генерирует native Mindustry `WaitI`. Каждый polling loop имеет Yield/safe point на обязательном backedge, но сохранение execution state зависит от execution class:

- **Static:** сохраняет processor-resident execution state и продолжает тот же dedicated Task Instance. На Yield нет сериализации контекста в shared-memory frame, смены instance или освобождения Worker для другой задачи.
- **Dynamic:** сохраняет compiler-derived may-write set, continuation/control state, публикует outbox result и возвращается в dispatcher. Master может назначить этому Worker другой instance только той же Task.

### 3.2. Lowering wait(duration)

Каноническая семантика: вычислить deadline ровно один раз на входе и затем проверять его по simulation clock:

```text
deadline = @second + durationExpr
L_check:
  if @second < deadline: goto L_yield
  goto L_after

L_yield:
  if executionClass == dynamic:
    persist_compiler_may_write_set()
    persist_resume_continuation_and_control_state()
    publish_worker_result()
    jump worker_dispatcher
  else:
    // keep the same static Task Instance and processor-resident state
    continue_same_static_worker_path

L_after:
  // продолжение после wait
```

Обязательные правила:

1. `@second` — double-valued simulation clock в дробных секундах с tick granularity. Во время паузы игры он не продвигается; длительность wait также приостанавливается.
2. `deadline` вычисляется ровно один раз при входе: `deadline = @second + durationExpr`. Изменение исходной переменной длительности после входа не меняет рассчитанный deadline.
3. Сравнение — double floating-point `@second < deadline`. Ожидание заканчивается при первой проверке, где сравнение ложно.
4. Наблюдение выполняется с точностью ±1 simulation tick (около 16.7 ms при 60 ticks/s). Если processor не исполнялся, завершение наблюдается на первом доступном execution slice после возобновления игры.
5. L1 отклоняет длительность, если она не числовая, не доказуемо конечная или отрицательная: `WAIT_DURATION_NOT_FINITE`. Ноль разрешён и завершает wait немедленно.
6. L8 выдаёт `WAIT_EXCEEDS_PRACTICAL_HORIZON`, если duration превышает `maxPracticalWait` в `compiler.conf`. Само значение остаётся допустимым при конечном deadline.
7. Конечность deadline после сложения также проверяется, если диапазон исходного выражения допускает overflow.
8. Каждый syntactic wait site получает отдельный стабильный слот deadline, идентифицируемый через `stableNodeId`. Вложенные wait не разделяют слоты.
9. Polling pass завершается execution-class-specific Yield и не должен крутить polling loop внутри одного execution slice до исчерпания всего доступного бюджета.

### 3.3. wait until(condition)

`wait until(condition)` — polling-конструкция с явной повторной оценкой условия.

- Для каждого poll используется versioned snapshot: все чтения условия относятся к одной согласованной опубликованной версии.
- Разрешены как pure, так и effectful conditions. Pure condition может оптимизироваться в пределах контракта; effectful condition повторно выполняется на каждом poll, результат не кэшируется между polls.
- Подписки sensor subscribe/unsubscribe остаются расширением v2; MVP использует polling.
- Базовый poll period — один simulation tick. Конфигурация: per-pass config → project `compiler.conf` → built-in default. Единицы задаются согласно simulation-clock target profile.
- После каждого незавершённого poll static Task остаётся на своём dedicated Worker/instance без context snapshot; dynamic Task сохраняет свой may-write set/control state и возвращается к dispatcher. Master может назначить этому dynamic Worker другую Task Instance только той же Task.

### 3.4. Execution-class-specific Yield contract

Static and dynamic use compiler-generated safe points, but the context behavior is deliberately different.

#### Static Task Yield

- Worker remains permanently bound to one static Task Instance.
- Native processor execution position (`@counter`) and scalar local execution state remain processor-resident.
- Yield does not serialize/snapshot the execution context into a shared-memory frame.
- Yield/dispatcher control must resume this same Task Instance. It must not load another static instance or another Task definition.
- Static fixed-size arrays are backed by the Task Instance's separate Task-owned data-memory allocation. Their contents are ordinary task data, not a context snapshot, and are not rewritten wholesale at Yield.
- A static Worker is never returned to a general pool after Yield.

#### Dynamic Task Yield

At each scheduler-visible Yield:

1. Worker executes the compile-generated save plan for every variable that may have been modified since the dynamic Task Instance context was loaded.
2. It persists `resumeContinuationId` and required loop/call/exception/finally/wait control state.
3. It commits the instance context and publishes YIELDED/WAITING/DONE/FAILED to its own outbox with assignment sequence and Master lease/epoch identity.
4. It transfers control to its embedded dispatcher.
5. The Master may assign another READY instance of the same Task to this Worker. On later resumption, the Worker loads the restore/read set for that continuation.

Compiler computes the dynamic save write-set at build time from CFG paths, assignments and transitive write/effect summaries. It is a conservative may-write set, not runtime dirty-variable scanning. Conditional writes are included. Restore/read set is separate; liveness may narrow restoration but cannot discard modified persistent values.

A dynamic Worker is bound to one Task definition and may multiplex only instances of that Task. It never accepts a Task B assignment when bound to Task A. One instance remains active on at most one Worker.

#### Processor grouping

A Worker consists of one processor or a processor group according to the splitting/placement plan. Static Tasks are unsplit and normally use one processor per Worker. A split dynamic Task may require a Worker group. Segments of one Task Instance remain sequential.

Native processor `@counter` is never serialized as a dynamic continuation; dynamic continuation uses `resumeContinuationId`.

### 3.5. Vanilla MLOG dispatcher lowering

Mlogly не требует mod-provided Processor Yield opcode/capability. Backend генерирует ordinary MLOG control flow.

- Dynamic Yield: context save/commit и outbox publication выполняются до перехода на dispatcher; dispatcher принимает только Master-published assignment для той же Task.
- Static Yield: execution state остаётся resident; control path продолжает тот же dedicated Task Instance и не принимает другое назначение.

Обычный бесконечный jump без соответствующего execution-class safe-point behavior не считается Yield. Native `WaitI`, `wait 0` и mod-only yield opcodes не являются fallback.

### 3.6. Инварианты L3

После L3 wait представлены явными CFG/state-machine переходами. Для каждого polling backedge существует execution-class-specific safe point. Dynamic Task Instance имеет независимый persistent context; static Task Instance имеет processor-resident execution state и dedicated Worker. Worker count, Task Instance count и segment count остаются различными измерениями с static one-Worker-per-instance rule.

## 4. Task Instance context и continuation

### 4.1. Frame layout

Предлагаемая схема dynamic context нормативно описана на уровне layout в [Task Instance context frame schema](../runtime/frame-schema.md). Она применяется **только к dynamic Task Instances**. Static Task Instances не используют serialized continuation frame на Yield: их execution state остаётся processor-resident, а fixed-size arrays размещаются в отдельной Task-owned data allocation. Native Object affinity — отдельное processor-local state.

Краткая модель для L4:

- обязательные секции: `header` и `locals`; locals может быть пустой только если у instance нет сериализуемых переменных;
- опциональные секции: `temps`, `control`, `clock`, namespace-keyed `extensions`;
- header включает `taskId`, `instanceId`, `workerId` текущего владельца/assignment при необходимости, `segmentId`, `resumeContinuationId`, `schemaVersion`, `capabilityFlags` и logical page reference `frameBase`;
- L4 вычисляет compile-time save write-set и отдельный restore/read set только для dynamic frames; capabilityFlags отражает фактически присутствующие dynamic context sections;
- frame используется только dynamic Task Instances и размещается в logical shared-memory pages по `compiler.conf.sharedMemory.pageCells`;
- static Task Instance не имеет serialized continuation frame на Yield; его fixed-size arrays описываются отдельным static Task memory allocation;
- текущий dynamic Worker — единственный writer context instance до Yield; Master читает идентификаторы/continuation metadata, но не изменяет user variables.

### 4.2. Continuation и @counter

Поле сохранённой позиции называется **resumeContinuationId**. `@counter` принадлежит нативному processor executor и не сериализуется как Task Instance continuation. Backend на L7 генерирует continuation table, по которой runtime разрешает `resumeContinuationId` в итоговый label/address после relocation.

### 4.3. Save write-set, restore read-set и control state

- Для dynamic safe points: Save write-set — compile-time conservative union всех переменных, которые могут быть изменены от момента загрузки контекста до safe point, с учётом CFG paths и транзитивных writes функций/library calls.
- Все члены dynamic write-set записываются при Yield, включая conditional writes. Это не runtime dirty tracking.
- Dynamic restore/read set определяется для continuation отдельно: Worker загружает требуемые значения, а persistent context сохраняет остальные.
- Liveness может минимизировать dynamic restore/read set, но не может удалить из persistent context переменную, которая ранее была изменена и должна пережить следующие переключения.
- Static Task не имеет serialized may-write/restore frame protocol: scalar local/execution state остаётся processor-resident; fixed-size arrays находятся в separate Task-owned memory allocation.
- `control` section dynamic frame сохраняет loop state, call stack, exception handlers/pending exception/finally position, wait state и прочее, что нужно для точного возобновления. Static control state remains resident.
- `schemaVersion` версионирует общий контекст и continuation table; любое несовместимое изменение mapping/semantics continuation требует increment schemaVersion. Старый контекст без совместимой миграции отвергается с `CTX_SCHEMA_MISMATCH`.

### 4.4. Object affinity

Native Mindustry Object references не сериализуются как raw numeric pointers. Object-bearing Tasks остаются static/processor-affine и получают dedicated Worker на каждый static instance. Static Worker не multiplex-ит другие instances, поэтому не требуется хранить несколько Object contexts в одном processor-local namespace.

### 4.5. Frame-schema source of truth

Разделы, schema evolution, logical pages, owner/generation checks, serializer descriptors и compression описаны в canonical [frame-schema.md](../runtime/frame-schema.md).

## 5. Automatic Yield Inserter

### 5.1. Место в pipeline и конфигурация

Yield Inserter — отдельный L4 pass с passId **mly.yield.inserter**. Он работает после CFG/effect analysis и до Task Splitter.

Конфигурация включает: strategy (`loop-backedge` | `budget-aware` | `conservative`), `maxInstructionsBetweenYields`, `waitUntilPollPeriod` в единицах simulation clock target profile и safe-point policy `loop-safe-points` внутри try/catch/finally.

Политика `allowYieldInsideTry=false` больше не является нормативной.

### 5.2. Safe-point analysis и insertion

1. **CFG-анализ:** найти loop backedges, polling loops, call/return, effects и blocking operations.
2. **Допустимость:** safe point должен быть вне indivisible lowering region; завершать предшествующий side effect; иметь определённый save write-set и continuation; не нарушать effect ordering.
3. **Try/catch/finally:** Yield разрешён на доказанных безопасных границах циклов внутри этих регионов. Произвольные точки внутри try/finally не разрешаются. Active handler, pending exception и finally/cleanup position входят в persisted control state.
4. **Обязательные точки:** каждый потенциально бесконечный loop и каждый polling loop содержит safe point на соответствующем backedge; wait, join, spawn/cancel имеют согласованные lifecycle boundaries.
5. **Бюджет:** если `maxInstructionsBetweenYields` превышен, вставить точку на ближайшей допустимой границе; если это невозможно — `NO_SAFEPOINT_WITHIN_BUDGET`.
6. **Save/dispatch lowering:** для dynamic execution сгенерировать запись compile-time may-write set, continuation/control state, публикацию Worker outbox и переход к embedded Worker dispatcher. Для static execution сгенерировать safe-point path без frame save; он возвращает выполнение тому же dedicated Task Instance. Нет специального target Processor Yield operation.
7. **Fairness:** loop без доказуемой верхней границы обязан Yield на каждом релевантном backedge.

### 5.3. Постусловие L4

Каждый polling loop и каждый потенциально бесконечный loop содержит execution-class-specific Yield. Dynamic Yield имеет write-set, restore/read-set, continuation и mailbox transition; static Yield сохраняет resident state, не имеет frame write-set и не меняет instance binding. Cost model учитывает dynamic save/restore, static Task data access, dispatcher и RTOS overhead; L8 проверяет итоговые MLOG images и memory allocations.

## 6. Async-конструкции

### 6.1. spawn и join

**spawn(fn, args):**

- На L3 создаётся instanceId и header дочернего instance, запись публикуется в shared memory, статус становится READY.
- Родитель получает childHandle = { instanceId }.
- Static child Task Instance должен получить отдельный dedicated Worker; dynamic child instance может быть добавлен в пул той же Task и затем назначен Master на один из её Workers.
- `threadCount` задаёт Worker capacity Task, а не число child instances. Количество child instances создаётся вызовами start/spawn и не выводится из Worker count.

**join(handle):**

- На L3 родитель переводится в WAITING_JOIN(childInstanceId).
- На L4 join содержит safe point и проверяет child.status ∈ {DONE, FAILED, CANCELLED}.
- FAILED пробрасывается в текущий catch, если он применим; иначе выдаётся JOIN_CHILD_FAILED.
- Поведение отмены дочерних instances задаётся cancelPropagation: recursive | detach. Default предлагаемое значение — recursive.

### 6.2. try/catch/finally

- L3 вводит явное exceptionState и диапазон continuation IDs для try-региона.
- raise(err) переходит к handlerContinuationId, если activeTryId установлен; иначе переводит task в FAILED и порождает UNHANDLED_EXCEPTION.
- finally выполняется всегда; после его тела выполняется re-raise исходного исключения, если оно не подавлено явно.
- Yield разрешён только на compiler-proven loop safe points внутри try/catch/finally. Произвольное Yield внутри protected region не подразумевается. Dynamic Task сохраняет active handler, pending exception, cleanup/finally position и re-raise state в context; static Task сохраняет это состояние processor-resident. Finally выполняется при cancellation/unwind, затем pending exception повторно поднимается, если явно не подавлено.


### 6.3. Effects taxonomy and registry manifests

The v1 effect taxonomy is closed: `pure`, `readOnly`, `idempotentWrite`, `nonIdempotentWrite`, `blocking`, `throws`. Primitive block effects come from versioned block-family manifests shipped with the IDE registry, not from compiler hardcoding.

Each manifest declares `blockManifestVersion`, `effectSchemaVersion` and for each block: `blockId`, lowering descriptor/ID, input/output types, `effectClass`, `safePointAfter`, serializability, serializer requirements, target capabilities, cost model and optional replay policy.

Composite effects are normalized `effectClasses[]` produced by the versioned join algebra in [effects.join.table.json](effects.join.table.json), explained in [effects.join.table.md](effects.join.table.md). `nonIdempotentWrite` dominates `idempotentWrite` for replay classification; `blocking` and `throws` remain orthogonal traits. A new effect class requires a new effectSchemaVersion.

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

Static tasks splitter не делит. Каждый active static instance получает dedicated Worker и processor-resident execution state. В image budget учитываются программа, static safe-point/dispatcher control и RTOS overhead, но не context snapshot save/restore, поскольку его нет. Отдельно проверяется размер Task-owned data allocation, включая fixed-size local arrays. При переполнении image — STATIC_TASK_OVERFLOW; при нехватке data memory — TASK_MEMORY_EXHAUSTED.

### 7.3. Размещение Worker resources

`threadCount=N` задаёт запрос N Worker resources для одной Task definition. Каждый Worker имеет стабильный `workerId` и `boundTaskId`; он никогда не исполняет другую Task.

**Static placement**
- Each active static Task Instance consumes exactly one dedicated Worker.
- A static Worker is bound to one `instanceId` for the whole instance lifetime. It never multiplexes another instance, even of the same Task.
- Static Task copies/replicas are separate Task Instances; three concurrently running copies require three dedicated Workers.
- Static Worker normally consists of one processor because static Tasks are not split.
- If no dedicated compatible Worker or static Task memory allocation is available, the instance is not started; no silent sharing or multiplexing.

**Dynamic placement**
- Dynamic Worker pool is bound to one Task definition.
- A Worker can sequentially execute multiple Task Instances of that same Task through context save/restore at Yield.
- If one instance is ready and two Workers are available, Master assigns it to only one compatible Worker; it does not duplicate the instance.
- If two instances and one Worker are available, that Worker alternates between their contexts at Yield.
- A split dynamic Task may use a Worker group over multiple processors; segments in one instance remain sequential.

Allocation supports all-or-nothing and explicit partial modes; default is partial. In partial mode manifest/diagnostics report requested and allocated Worker counts. `no-auto`: newly available processors do not silently increase allocation; explicit restart/reallocation is required. Distinct Worker groups cannot overlap in physical processor membership.

Worker load balancing occurs only inside a Task's own dynamic Worker pool. The Master never moves a Worker between Task definitions.

### 7.3A. Разделение program-size budget и runtime throughput

Program-size limit — максимальное число инструкций в загруженном MLOG image. Runtime throughput — число инструкций, которое processor исполняет за simulation tick, задаваемое его @ipt/processor profile. Это разные ресурсы и разные измерения; Task Splitter не должен путать размер MLOG с объёмом исполнения за тик.

Both static and dynamic waits use bounded polling safe points and vanilla MLOG control flow, with no native `WaitI`. Static polling retains the resident execution state and returns to the same dedicated Task Instance; it does not save a context frame or make the Worker available to another instance. Dynamic polling saves its compile-time may-write set, publishes the outbox result and returns to the dispatcher; the Master may schedule another instance of the same Task on that Worker. Simulation-clock deadlines stop advancing while the game is paused.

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

Используется lease + monotonically increasing masterEpoch + Worker quorum. Lease expiry измеряется через simulation `@tick`; при паузе игры lease clock также приостанавливается. Standby получает право promotion только после expiry и подтверждения требуемого quorum; при неоднозначности lease/quorum dispatch замораживается.

Это логическое fencing: все Worker inbox consumers и защищённые state/effect boundaries обязаны проверять актуальные lease/epoch. Shared-memory token не может физически остановить старый processor от произвольной незашищённой MLOG-записи. Ванильный target не требует внешнего watchdog mod или обязательного мода; протокол не обещает защиту для операций, обходящих проверку token.

Recovery обязана учитывать execution class:

- **Static Worker lost:** его единственный static Task Instance переводится в FAILED. Processor-resident execution position/scalar state не сериализовались, поэтому Master не может восстановить эту же instance на другом Worker. Explicit restart создаёт новый Task Instance с новым ID и новым dedicated Worker; это fresh start, не continuation resume.
- **Dynamic Worker lost:** dynamic Task Instance может быть восстановлен на другом compatible Worker только после того, как прежний Worker прекратил записи и generation контекста была committed/validated. Новый Worker обязан иметь тот же bound Task ID.
- Worker никогда не переназначается на другую Task definition при failover.

Replay разрешён только для replay-safe/checkpointed work. Предлагаемое replay-safe множество: `pure`, `readOnly`, `idempotentWrite`. `nonIdempotentWrite` не переигрывается автоматически. Неоднозначный результат non-idempotent операции переводится в FAILED/OUTCOME_UNKNOWN, если checkpoint не доказывает безопасное продолжение.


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

The normative v1 request/response/event envelopes, operation namespaces, capability discovery, idempotency, timeout/retry behavior, backpressure, command validation, versioning, transport and security are specified in [Debug bridge and Agent API](../debug/agent-api.md). This API contract remains PROPOSED and supplements, rather than reduces, the broad operation inventory in §8.4.

## 9. Порядок реализации

Последовательность закрытия пробелов:

1. Formal IR: L1–L4 структуры, артефакты, инварианты и source mapping.
2. Async lowering: wait→@second polling с float/clock semantics и duration validation, затем yield/spawn/join/try/cancel.
3. Context model: frame layout, liveness, schema version и resumeContinuationId.
4. Yield Inserter: CFG safe-point analysis, обязательные точки и budget control.
5. Task Splitter: greedy partition с feedback и Worker/Worker-group allocation.
6. MLOG backend + Verify: codegen, relocation, labels/layout и статическая проверка лимитов.
7. Runtime integration: assignment protocol, telemetry, failover и timer queue.
8. Agent API: wire contract, command registry, validation, debug/runtime operation catalog.

Главный риск порядка реализации: начать Task Splitter или Scheduler до фиксации IR, effects, safe points, frame layout и assignment/claim protocol. В таком случае разбиение и runtime начнут опираться на несовместимые предположения, а последующая переделка затронет сразу несколько уровней. Это ограничение реализации подробно зафиксировано в [критериях архитектурной готовности](architecture-readiness.md).


## 10. OPEN: оставшиеся вопросы до перевода в ACCEPTED

1. Уточнить endpoint port representation в edges[]: одна связь должна однозначно называть output-port producer и input-port consumer.
2. Определить конкретную сериализацию continuation table и правила совместимости при обновлении MLOG.
3. Проверить exception/finally поведение при cancellation/unwind и loop-safe Yield в живом runtime.
4. Зафиксировать физический layout/versioning timer queue и WAITING_CONDITION records для simulation-clock polling.
5. Согласовать точный формат Slot/assignment transitions с действующим single-writer Master/Worker mailbox contract; не использовать version как замену CAS.
6. Определить измеряемую стоимость draw и иных специальных команд на живой игре.
7. Уточнить оставшиеся op IDs, permission/capability binding и provider-specific error details Agent API registry.
8. Определить JSON Schema для build/execution-threads.json и его связь с ModuleSet/VerifiedBundle.
9. Зафиксировать ABI static Task-owned data memory: array descriptor, bounds-check lowering, initialization/zeroing and lifetime/free protocol.
10. Проверить, насколько стабилен @counter-delta как telemetry signal; он не является прямым счётчиком реально исполненных инструкций.

До закрытия OPEN-вопросов эти пункты остаются PROPOSED и не должны трактоваться как уже реализованные гарантии.

## 11. Связанные формальные документы и критерии приёмки

Контракты каждого уровня и обязательные переходы вынесены в [L0–L8 contracts](ir/L0-L8.contracts.md). Сквозные инварианты и требования к property-тестам — в [IR invariants](ir/invariants.md). Критерии готовности, trade-offs, проверки на реальной игре, анти-паттерны и scope следующего архитектурного PR — в [architecture readiness](architecture-readiness.md).

Все эти документы остаются PROPOSED. Написанный контракт не означает, что соответствующая стадия уже реализована.


## 12. Related normative contracts

- Dynamic frame layout, section versions, capability flags, migration, page allocation and ownership: [Frame schema](../runtime/frame-schema.md).
- Closed effect taxonomy and join algebra: [effects.join.table.json](effects.join.table.json) and its explanation [effects.join.table.md](effects.join.table.md).
- Block-family manifest and `safePointAfter` policy: [base blocks and libraries](../blocks/base-blocks-and-libraries.md).
- Transport-neutral Agent API v1: [Debug bridge and Agent API](../debug/agent-api.md).

The Task / Task Instance / Worker cardinality, Master assignment, static Worker exclusivity, dynamic same-Task context multiplexing, static Task data-memory separation and vanilla MLOG Yield lowering are ACCEPTED at the architecture-policy level in ADR-0016. Compiler/RTOS implementation and validation remain PROPOSED until their own gates pass.
