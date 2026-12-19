# Agent API readiness — 2026-12-19

## Scope and evidence

Проверен исходный код текущего рабочего дерева, API schema catalog, тесты, probe script и доступные audit notes. Живой Mindustry 160.5 в этой итерации не запускался. Перечень live-проверок ниже отражает предоставленный предыдущий отчёт и артефакты проекта, а не повторный запуск сейчас.

## Capability matrix

| Операция | Статус | Файл или метод | Комментарий |
|---|---|---|---|
| Discovery: список процессоров | IMPLEMENTED | `AgentApiV1.listProcessors`, route `processors.list` | Возвращает список доступных logic processors. |
| Discovery: state | IMPLEMENTED | `processorState`, `processors.getState` | Включает enabled/status, programCounter, instructionCount, IPT, accumulator, initialized, variable/link counts и revision. |
| Discovery: topology | IMPLEMENTED | `processorTopology`, `processors.getTopology` | Возвращает ссылки процессора, valid flag и данные подключённых building. |
| Discovery: variables | IMPLEMENTED | `processorVariables`, `processors.getVars` | Возвращает коллекцию переменных, тип, значение, constant/writable. Отдельного getVar нет. |
| Cell/Bank: readCell/writeCell | IMPLEMENTED | `AgentApiV1.readMemory/writeMemory`, routes `memory.readCell/writeCell` | Общий обработчик памяти с лимитом диапазона Cell 64. |
| Cell/Bank: readBank/writeBank | IMPLEMENTED | `AgentApiV1.readMemory/writeMemory`, routes `memory.readBank/writeBank` | Общий обработчик памяти с лимитом диапазона Bank 512. |
| Variables: getVars | IMPLEMENTED | `processorVariables` | Коллекция переменных; отдельного getVar нет. |
| Variables: setVar | IMPLEMENTED | `setProcessorVariable`, `AgentOperationSchemaCatalog` | Schema ограничивает name 1..128 символами; переменная должна существовать, @-символы и constants read-only. Принимаются number/string/boolean/null. |
| Commands: getCommands | IMPLEMENTED | `listCommands`, `discoverCommands`, route `commands.listCommands` | Реестр формируется из активного game/mod registry и manifest/schema расширений. |
| Commands: validateCommand | IMPLEMENTED | `validateCommand`, route `commands.validateCommand` | Проверяет конкретный MLOG-код/команду; полнота semantic validation зависит от зарегистрированных schema validators. |
| Build: buildBlock | PARTIAL | `buildBlock`, route `build.buildBlock` | Валидирует MLOG и поддерживает preview/commit с expectedProgramRevision. Это загрузка программы в processor, а не доказанная универсальная сборка произвольного block-объекта. |
| Build: patch | IMPLEMENTED | `patchProgram`, `patchProgramAst`, `ProgramPatchEngine`, `ProgramAstSupport` | Есть line patch и AST patch, preview/commit, revision guard и повторная validation. |
| Lifecycle: pause/resume/restart | IMPLEMENTED | `controlProcessor`, routes `processors.pause/resume/restart` | Реализованы изменения enabled, counter/stop state; stop также присутствует. |
| Debug: trace | IMPLEMENTED | `getTrace`, `AgentTraceBuffer`, route `debug.getTrace` | Есть bounded pagination/history и trace status. |
| Debug: object schemas | IMPLEMENTED | `ObjectPropertyCatalog`, `objectSchema` | Явные versioned allow-list схемы building/unit/team/content; не reflection всех native полей. |

## Живые проверки Mindustry 160.5

Статус ниже — по предыдущему отчёту пользователя/проектному контексту; в этой итерации не повторялись:

| Проверка | Статус | Примечание |
|---|---|---|
| Discovery | IMPLEMENTED | Ранее проверено на живой 160.5. |
| Cell/Bank read-write | IMPLEMENTED | Ранее проверено на живой 160.5. |
| getCommands / validateCommand | IMPLEMENTED | Ранее проверено на живой 160.5. |
| buildBlock / patch / object schemas / debug trace | IMPLEMENTED | Ранее проверено на живой 160.5. |
| Имена MLOG-переменных длиной 100/500/1000 | IMPLEMENTED | Ранее проверено через validateCommand/buildBlock. Не путать с лимитом setVar. |
| String round-trip в Memory Cell | IMPLEMENTED | Probe script содержит запись/чтение строкового LogicValue; прошлый отчёт сообщает успешный round-trip. |
| Два процессора + общий Bank | IMPLEMENTED | Предыдущий отчёт сообщает проверку общей Bank между двумя MLOG processors. Точные latency/clock выводы отдельно OPEN. |

## Не проверено на живой игре

| Проверка | Статус | Комментарий |
|---|---|---|
| Движение @counter | OPEN | Скрипт probe собирает значения, но доказательство движения/устойчивой семантики не подтверждено доступными результатами. |
| Продвижение @tick | OPEN | Требует отдельного живого измерения. |
| Дробность @second и поведение при pause | OPEN | Требует отдельного живого измерения. |
| Количество MLOG-инструкций на simulation tick | OPEN | Не подтверждено измерением. |
| Задержка видимости Bank между MLOG-процессорами | OPEN | Предыдущая проверка общей Bank не доказывает точную задержку/модель видимости. |
| Точная максимальная длина строки в ячейке | OPEN | String round-trip не устанавливает максимальную длину. |

## Provider startup EAGAIN

Источник: `docs/audit-remediation-19-12-2026/blockers/env-threads.md`. Диагностика различает системный уровень и узкий cgroup процесса Local Commander.

| Гипотеза/лимит | Что проверено | Статус вывода |
|---|---|---|
| `vm.max_map_count` | Значение 1,048,576; у Mindustry PID было 817 maps. | OPEN как универсальная причина; текущие измерения не показывают насыщения. |
| `ulimit -v` | unlimited; виртуальный memory RLIMIT не задан. | Проверено: это ограничение не объясняет сбой. |
| Java VSZ | У активного Mindustry PID VSZ около 11,519,784 kB (~11.0 GiB). Снимок после сбоя, не peak. | OPEN: само значение не доказывает причину EAGAIN. |
| `-Xss` | JDK 17 default ThreadStackSize 1024 KiB; `-Xss512k` отдельно не помог. Ранее успешные headless логи использовали `-Xss256k` плюс ограничения JIT/GC worker threads. Комбинация с `-Xss512k` и worker caps позволяла provider дойти до ready, но shell затем не мог fork Python probe. | Частично проверено; не единственная причина. |
| `pid_max` | 4,194,304 при ~1,427 задачах в системном снимке. | Текущие данные против исчерпания PID space. |
| systemd `TasksMax` | user-1000.slice TasksMax=84,382 при ~1,091 задачах. | Родительский slice не близок к лимиту. |
| Локальный cgroup `pids.max` | Для дочерних процессов `command_run` обнаружен leaf `lc-command-*.service` с pids.max=32. Mindustry provider с ограниченным числом JVM worker threads доходил до ready, но последующий fork probe упирался в лимит. | CONFIRMED узкий execution-cgroup blocker для запусков через command_run. |

Вывод: EAGAIN в данном контексте объяснён лимитом pids=32 на leaf cgroup Local Commander command process; это не доказывает, что всякая возможная EAGAIN-причина исключена. В audit note предложен отдельный user-session systemd unit/scope с достаточным TasksMax, но в этой итерации такой запуск не выполнялся.

## Файлы мода и граница проекта

**Код Agent API мода (переносить вместе с модом):**
- `src/main/java/com/cogrift/mlogly/MloglyAgentMod.java`, `AgentTokenStore.java`, `GameIdentity.java`, `TargetBuild.java`.
- Весь пакет `src/main/java/com/cogrift/mlogly/agent/` (HTTP/WebSocket/API, schemas, command manifest/registry, object catalog, trace, operation/session stores, patch/AST, schematic support).
- `src/main/java/com/cogrift/mlogly/testing/HeadlessTestFixtures.java`.
- `src/main/java/com/cogrift/mlogly/ui/LogicEditorBridge.java` — интеграционный UI bridge мода, не Mlogly editor.
- `src/main/resources/agent-api/v1/*.json`.
- Тесты `src/test/java/com/cogrift/mlogly/**`.
- Build/launch assets мода: `build.gradle`, `settings.gradle`, `gradlew`, `gradle/`, `config/`, `mod.hjson`, `scripts/` (перед переносом определить нужные smoke/launch scripts).

**Не реализованный компилятор/RTOS/блочный редактор:** в текущем дереве нет отдельной реализованной реализации этих подсистем. `LogicEditorBridge` — узкий bridge к native LogicDialog, не полноценный блочный редактор. Остальные архитектурные описания относятся к удаляемой документации, а не к реализованному продукту.

## Итог готовности и перенос

Перенос в новый репозиторий `mindustry-agent-api`: код мода и его тесты/ресурсы/build-launch assets, а также **только** `docs/agent-api.md` как канонический контракт.

Что доделать до полной готовности:
1. **Средний объём:** довести и документировать контракт API в одном каноническом `docs/agent-api.md`; сейчас этот путь отсутствует. Текущий `docs/debug/agent-api.md` — 18,638 bytes, содержит явный `Status: PROPOSED`, утверждение, что наличие контракта не означает реализацию, и OPEN по build semantics; он не подтверждён как готовый актуальный контракт.
2. **Средний объём:** живые измерения @counter/@tick/@second, pause clock semantics, instructions-per-simulation-tick и Bank visibility latency.
3. **Малый/средний объём:** измерить точный предел строки Memory Cell и зафиксировать поведение ошибок/границ.
4. **Средний объём:** повторить provider startup/probe в отдельном user-session cgroup с достаточным pids budget; зафиксировать воспроизводимый launch recipe. Не менять глобальные sysctl/TasksMax на основании текущего аудита.
5. **Средний объём:** закрыть semantic validation completeness для native/mod commands, где schema validator отсутствует; определить явно unsupported/incomplete cases.
6. **Средний объём:** провести чистый end-to-end regression на Mindustry 160.5 для текущего незакоммиченного состояния и проверить lifecycle/restart, mutations/idempotency и debug streaming после рестарта provider.

Удаляемые категории документации: архитектурные ADR/decision logs; audit-remediation и blocker/audit отчёты; compiler contracts/pipeline/IR/proposed contracts; runtime/RTOS topology, coordination, frame/mailbox/worker ABI, kernel/task/shared-memory contracts; Mindustry target facts/profiles/command registries; project model/format/sync; UI architecture; debug docs кроме будущего канонического Agent API; quality/performance/validation; roadmap и общие проектные блокеры.

**Исключение:** `docs/agent-api.md` должен остаться. Фактически такого файла в текущем дереве нет. Единственный найденный кандидат `docs/debug/agent-api.md` не проходит проверку актуального контракта (PROPOSED/OPEN). Поэтому удаление документации остановлено до уточнения/подготовки корректного канонического файла. Никакие существующие документы не удалены.
