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

Все конструкции Mlogly wait должны быть разложены в polling-программу с использованием @second. Backend не генерирует нативный Mindustry WaitI.

Это сознательный trade-off: static-задача теряет преимущество нативного ожидания, которое не расходует обычный instruction budget так же, как активный цикл, но любая пауза становится явной частью CFG и потенциальной точкой сохранения continuation.

### 3.2. Lowering wait(duration)

Пользовательская семантика эквивалентна вычислению deadline один раз на входе, а затем проверке игрового времени:

    tmpDeadline = @second + durationExpr
    L_check:
      if @second < tmpDeadline: goto L_resume
      goto L_after
    L_resume:
      <yield-safe-point>
      goto L_check
    L_after:
      // продолжение после wait

Обязательные правила:

1. Deadline и labels являются compiler-generated и принадлежат текущему task instance. В frame используется отдельный слот wait.deadline.
2. Имена генерируются детерминированно: _mly_wait_dl<n>, _mly_wait_chk<n>, _mly_wait_after<n>. n — локальный стабильный ordinal, а не @counter.
3. durationExpr вычисляется ровно один раз при входе в wait. Изменение исходной переменной длительности после входа не меняет уже рассчитанный deadline. Для динамически изменяемого условия пользователь пишет собственный цикл.
4. @second трактуется как целое число секунд игрового времени, соответствующее floor(gameTime). Поэтому wait имеет секундную гранулярность. Например, wait(2.5) может фактически занять около 2 или 3 секунд в зависимости от фазы входа относительно границы секунды.
5. wait(1) не является способом получить гарантированную субсекундную задержку. Для точности ниже секунды этот контракт не подходит; отдельное использование @tick или счётчика итераций не превращает такой механизм в wait на основе @second и должно описываться отдельной семантикой языка.
6. L1 отклоняет выражение длительности, если его тип не числовой или вычисление может дать недопустимое значение. L8 дополнительно проверяет, что deadline в IR/MLOG не может стать NaN. Отдельная обработка переполнения @second в обозримом горизонте не предусматривается; предположение о монотонности игрового времени должно быть проверено для каждой поддерживаемой версии игры.
7. Вложенные wait получают отдельные слоты deadline. Liveness-анализ L4 может удалить слот только если значение не живо ни в одной точке продолжения.

### 3.3. wait until(condition)

wait until(condition) — отдельная языковая конструкция.

- Если условие состоит только из чистых чтений известных переменных, compiler создаёт WAITING_CONDITION и цикл проверки с safe point.
- Если условие обращается к внешнему sensor/объекту, MVP не строит подписку на sensor. Ожидание выполняется polling; подписки subscribe/unsubscribe остаются расширением v2 и потребуют RTOS protocol.
- Для внешних sensor в предложенном compiler.conf присутствует waitUntilPollTicks с default 1 tick. Однако источник polling в этом контракте — целочисленный @second. Значение в тиках нельзя напрямую и точно выразить через секундную гранулярность @second. Это OPEN-противоречие: до утверждения нельзя выдавать waitUntilPollTicks=1 за точный однократный опрос на каждом тике. Нужно отдельно согласовать единицы, преобразование tick→second и фактическую точность либо изменить параметр/семантику.

### 3.4. Safe point внутри wait

Для static-задачи yield-safe-point в wait — no-op. Процессор продолжает выполнять polling loop; ориентировочная стоимость — две инструкции на проверку за тик. Это задокументированный расход static-wait.

Для dynamic-задачи safe point сохраняет deadline и logical continuation, затем передаёт управление RTOS:

    L_resume:
      ctx.wait.deadline = tmpDeadline
      ctx.resumeContinuationId = continuationId(L_check)
      call rtos_yield

Scheduler помещает instance в WAITING_TIMER(deadline) и не диспатчит его до достижения deadline по @second. Немедленный повторный dispatch с последующим быстрым yield отвергается как лишний расход instruction budget и переключений.

### 3.5. Инвариант L3

После L3 в IR не остаётся атомарной операции wait. Используются явные TimerWait(deadlineSlot, checkContinuation, afterContinuation) и ConditionWait(condition, pollingPolicy, ...). На L4 и выше они представлены CFG/state transitions и могут сериализоваться.

## 4. Контекст динамической задачи

### 4.1. Frame layout

Frame динамической задачи состоит из секций:

| Секция | Содержимое | Правило |
|---|---|---|
| header | taskId, instanceId, segmentId, resumeContinuationId, schemaVersion | Фиксированные версионируемые поля |
| locals | live local variables | Определяются liveness-анализом L4 |
| temps | временные значения, пересекающие Yield | Только live-across-yield |
| control | loopState[], callStack[], exceptionState, awaitingOp | Только при наличии соответствующих конструкций |
| clock | wait.deadline, poll.next | Только если есть активное ожидание |

### 4.2. Continuation и @counter

Поле задачи называется **resumeContinuationId**. Названия programCounter, taskCounter и аналогичные имена для сохранённой позиции задачи не используются.

- **@counter принадлежит нативному processor executor** и обозначает позицию текущей MLOG-инструкции. Это не поле сериализуемого состояния Mlogly task.
- resumeContinuationId — логический индекс в таблице продолжений, а не MLOG-адрес, не номер инструкции и не значение @counter.
- Таблица continuation labels генерируется backend на L7 и входит в сгенерированный модуль.
- При restore runtime разрешает resumeContinuationId через совместимую таблицу и переходит к соответствующей логической точке.
- Любое поле в frame, API, scheduler record или JSON manifest, которое обозначает сохранённую позицию задачи, использует resumeContinuationId либо явно типизированную ссылку на него.

### 4.3. Liveness, schema и call stack

- Liveness определяет размер frame. Значение, не живое после safe point, в frame не включается.
- schemaVersion обязателен и относится к точной раскладке frame. Scheduler проверяет совместимость до dispatch/restore; несовпадение выдаёт CTX_SCHEMA_MISMATCH, а не тихо интерпретирует данные по другой схеме.
- Для функций callStack[] хранит записи вида { returnContinuationId, frameBase }.
- Рекурсия ограничивается maxCallDepth из compiler.conf. Статически определяемое превышение диагностируется как CALL_DEPTH_EXCEEDED на L8; для динамически неизвестной глубины используется runtime guard. Неограниченная рекурсия запрещена по умолчанию.
- exceptionState имеет вид { activeTryId, handlerContinuationId, status }. Try/catch lowering использует явные переходы по status; finally оформляется отдельным handler с обязательным re-raise, если исключение явно не подавлено.

## 5. Automatic Yield Inserter

### 5.1. Место в pipeline и конфигурация

Yield Inserter — отдельный pass уровня L4 с passId **mly.yield.inserter**. Он работает после построения CFG и вычисления effects, до окончательной сегментации.

Предлагаемый config: passes/mly.yield.inserter.conf.json

- strategy: loop-backedge | budget-aware | conservative;
- maxInstructionsBetweenYields: число;
- allowYieldInsideTry: boolean, default false;
- pollPeriodTicks: параметр WAITING_CONDITION, подчинённый оговорке об единицах в §3.3.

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

### 6.3. Effects-классы

Обязательный минимум:

- pure;
- readOnly;
- idempotentWrite;
- nonIdempotentWrite;
- blocking;
- throws.

Команды из game registry сопоставляются с effectClass через command-registry.effectMap. Yield Inserter использует effects для безопасных границ; runtime recovery использует их для определения возможности replay.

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

Static tasks splitter не делит. Для них проверяется, что полный image вместе с необходимым resident context и RTOS overhead помещается в instruction budget одного допустимого processor. При переполнении — STATIC_TASK_OVERFLOW.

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

MVP minimum включает getCommands, validateCommand, readCell, writeCell, readBank, writeBank, getVar, setVar, pause, resume, restart, trace и buildBlock. Это минимальный обязательный baseline, а не полный перечень возможностей Agent API.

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

## 9. Порядок реализации

Последовательность закрытия пробелов:

1. Formal IR: L1–L4 структуры, артефакты, инварианты и source mapping.
2. Async lowering: wait→@second polling, затем yield/spawn/join/try/cancel.
3. Context model: frame layout, liveness, schema version и resumeContinuationId.
4. Yield Inserter: CFG safe-point analysis, обязательные точки и budget control.
5. Task Splitter: greedy partition с feedback и static slot allocation.
6. MLOG backend + Verify: codegen, relocation, labels/layout и статическая проверка лимитов.
7. Runtime integration: assignment protocol, telemetry, failover и timer queue.
8. Agent API: wire contract, command registry, validation, debug/runtime operation catalog.

Главный риск порядка реализации в предоставленном исходном тексте оборван: фраза заканчивается на «Главный риск порядк…». Её недостающая часть здесь намеренно не реконструируется.

## 10. OPEN: вопросы до перевода в ACCEPTED

1. Согласовать tick-based waitUntilPollTicks с polling на секундном @second. Сейчас точность одного тика не гарантируется.
2. Уточнить endpoint port representation в edges[]: одна связь должна однозначно называть output-port producer и input-port consumer.
3. Зафиксировать точные правила durationExpr для отрицательных, дробных, бесконечных и NaN значений.
4. Проверить монотонность/диапазон @second для каждой поддерживаемой версии игры.
5. Определить конкретную сериализацию continuation table и правила совместимости при обновлении MLOG.
6. Уточнить exception/finally поведение при cancellation и разрешённом yield внутри try.
7. Зафиксировать protocol для timer queue и WAITING_CONDITION с учётом фактических возможностей MLOG.
8. Согласовать Slot version transitions с действующим single-writer master/worker mailbox contract; не использовать version как замену CAS.
9. Определить измеряемую стоимость draw и иных специальных команд на живой игре.
10. Уточнить точные op IDs, capability checks и error schemas расширенного Agent API.
11. Определить JSON Schema для build/execution-threads.json и его связь с ModuleSet/VerifiedBundle.

До закрытия OPEN-вопросов эти пункты остаются PROPOSED и не должны трактоваться как уже реализованные гарантии.
