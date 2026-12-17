# Mlogly Roadmap

Этапы описывают зависимости и критерии выхода, не календарные обещания. Разработка базового Mindustry-мода, provider core и его автоматическая проверка начинаются вместе с реализацией; финальным остаётся подключение/модификация встроенного Logic Editor и выпуск интегрированного мода. Перед первым implementation PR используется [стартовый checklist](docs/implementation/start-here.md) и заполняется [Mindustry target profile](docs/mindustry/target-profile.md).

## Phase 0 — Architecture baseline
- Утвердить Task / Task Instance / Task-bound Worker model, static Worker exclusivity, dynamic same-Task multiplexing, threadCount, Yield и правила split.
- Утвердить раздельные storage contracts: static processor-resident execution state, static Task-owned data memory, dynamic continuation frames, super/global.
- Утвердить local/global/super scopes, inference, Object promotion и serializable library types.
- Утвердить VFS, project model, link inventory, memory map и первоначальную схему game-side mod/test integration.
- Зафиксировать версии источников и поведение, зависящее от игры.

**Exit:** нет противоречий между task model, compiler, scheduler, memory, game-side mod contract и Agent API.

## Phase 1 — Game-side mod foundation, automated tests and Project/VFS

**С первого дня реализации:** начать разработку базового Mindustry-мода и его автоматического test harness. Это не требует ждать финального этапа модификации встроенного редактора.

- Зафиксировать точный Mindustry target/build/toolchain в `docs/mindustry/target-profile.md` и создать воспроизводимые mod build/test команды, запускаемые в CI.
- Создать минимальный загружаемый game-side mod/provider core без изменения встроенного Logic Editor; начать version handshake, capability discovery и тестовые endpoints/providers для Agent API и command registry.
- Настроить headless/integration test runner для выбранной версии Mindustry и отдельный набор unit/contract/property tests для модовых компонентов.
- На каждом изменении многократно автоматически прогонять регрессионные сценарии: загрузка/выгрузка мода, версии и capabilities, command schema, processor discovery/control, Cell/Bank inventory/read/write, object access, Agent API, permissions, disconnect/reconnect, stale events и error paths.
- Добавить стресс- и негативные проверки: повреждённые/неподдерживаемые данные, неверные индексы/границы, недоступные links, повторные команды, задержки/потери событий, переподключения, несколько processors и длительные запуски.
- Автоматизировать тесты compiler/RTOS против фактического game-side mod/provider, а не только fixtures. Каждый тест фиксирует Mindustry build, mod build, seed/world setup и ожидаемые результаты.
- ZIP adapter, manifest, schema versions, migrations and atomic archive replacement.
- CodeSpace, Task, Task Instance, Task-bound Worker, Library, Processor, Firmware, Asset and project config.
- Explorer показывает все project files, включая системные и служебные.
- Blockly MIPS serialization сохраняет block IDs, links, mutations, comments and shadow blocks.

**Exit:** базовый мод загружается и проверяется автоматически; обязательные сценарии проходят многократные регрессионные прогоны. Проект проходит open/edit/save/reopen без потери структуры и идентификаторов.

## Phase 2 — Blockly language, types and libraries
- Общая base block catalog для каждого CodeSpace.
- Scope resolver super/global/local.
- Автоматический вывод Mindustry-native типов и библиотечных типов.
- Автоматическое static promotion для Object.
- Каталоги libraries с несколькими MIPS и экспортируемыми Toolbox categories.
- Контракты локальных данных: dynamic serializable context; static Task-owned fixed-size arrays/data allocation.

**Exit:** блоки и типы валидируются единообразно; расширения не подменяют базовый язык; storage class каждой local variable/data structure известен компилятору.

## Phase 3 — Compiler frontend and command registry
- Blockly graph → normalized typed IR.
- Symbol/link resolution, inference, effects and source maps.
- Получение полного versioned command schema из game-side mod/provider.
- Проверка arity, argument types, enums, ranges, symbols, memory and processor capabilities.
- Автоматические contract/property tests compiler↔mod schema compatibility.

**Exit:** production compile использует schema активной версии игры/мода; offline cache явно отмечен stale/unverified.

## Phase 4 — Task planning and RTOS generation
- Раздельный анализ static/dynamic.
- Static placement: one dedicated Worker per active static Task Instance; no multiplexing.
- Dynamic placement: Worker pool bound to one Task; sequential multiplexing только между instances этой Task.
- Cost model с учётом generated instructions и RTOS overhead; отдельный учёт static Task data memory.
- Greedy dynamic task partitioner, safe Yield points, segment map.
- threadCount Worker allocation, Master assignment, Scheduler, master/mega, worker/slave, Global Watchdog, queue and memory protocols.
- Automated tests for Worker↔Task affinity, static exclusivity, dynamic context switches, stale assignments and no cross-Task execution.

**Exit:** generated programs укладываются в проверенные лимиты; static никогда не split и не multiplex-ится; dynamic continuation точна.

## Phase 5 — Shared memory, firmware and output
- Per-processor memory link tables.
- Bank-first/cell-second inventory and marker reconciliation.
- Static Task-owned data allocation for fixed-size arrays, distinct from dynamic continuation frames.
- Dynamic context/global/super allocation and concurrent write protocol.
- Firmware compilation/validation.
- Только финальные MLOG в out; intermediates в build.
- Automated boundary/ownership/overflow/reuse tests for every allocation class.

**Exit:** memory topology mismatch диагностируется до запуска; static arrays и dynamic frames имеют независимые layout/ownership rules; адреса не сдвигаются молча.

## Phase 6 — Web IDE and MD3 Expressive
- UI shell, design-system adapter and tokens.
- Explorer, Blockly, MLOG editor, diagnostics, settings and debug tabs.
- Tabs, split view and independent selection/scroll state.
- Web Workers, virtualized lists and incremental compilation.

**Exit:** UI не содержит разрозненных hardcoded tokens или вложенного dashboard layout.

## Phase 7 — CLI shell and Agent API
- Local CLI host API, HTTP commands and WebSocket event stream.
- Полный mandatory API: memory, variables, processors, object state, trace, build block, list/validate commands.
- Session auth, idempotency, reconnect, event gap and write auditing.
- Continuous automated integration against the Phase 1 mod test harness.

**Exit:** каждая операция имеет машинно-читаемый контракт, результат и повторяемый автоматический тестовый сценарий.

## Phase 8 — Integration and scale validation
- Реальные процессоры разных типов и конфигураций.
- Static one-instance/one-Worker tests, static fixed-array persistence, dynamic same-Task multi-instance dispatch and continuation handoff.
- Task split sizing with measured instruction costs.
- Shared-memory corruption, disconnect, watchdog and recovery tests.
- Browser memory, large Blockly graph, ZIP and trace stress tests.
- Большие циклические прогоны mod + compiler + RTOS integration suite; регрессии блокируют release.

**Exit:** документированное поведение совпадает с проверенной игрой и браузерной платформой; тестовая матрица воспроизводима.

## Phase 9 — Final Mindustry Logic Editor integration and mod completion

**Финальная интеграционная стадия.** Базовый game-side mod, его test harness и автоматическая регрессия уже существуют и развиваются с Phase 1.

- Модифицировать встроенный Logic Editor, подключить редакторские функции к проверенным Agent API и command registry contracts.
- Предоставить полный реестр команд, аргументов, допустимых значений и live validation в интегрированном интерфейсе.
- Завершить доступ к processors, objects, memory cells/banks, variables, pause/stop/restart, trace и build block.
- Согласовать game/mod version negotiation, packaging, update compatibility и автоматические smoke/regression tests для editor integration.

**Последние два пункта roadmap — закрываются только после полной интеграционной валидации:**
1. Финализировать точную топологию Worker-групп и handoff между processors для split dynamic Tasks на реальных processor layouts.
2. Зафиксировать target-specific lease duration, renewal cadence, quorum size и failover thresholds по результатам длительных fault-injection tests; неоднозначность должна приводить к fail-closed.

**Exit:** интегрированный мод выпускается с полной автоматической регрессионной матрицей; Worker-group topology и lease/quorum параметры подтверждены воспроизводимыми испытаниями.
