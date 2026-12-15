# Mlogly Roadmap

Этапы описывают зависимости и критерии выхода, не календарные обещания. Mindustry-мод, модифицирующий редактор игры, намеренно оставлен последним этапом.

## Phase 0 — Architecture baseline
- Утвердить task model, threadCount, Yield и правила split.
- Утвердить super/global/local, inference, Object promotion и serializable library types.
- Утвердить VFS, project model, link inventory и memory map.
- Закрыть критические OPEN ADR проверяемыми опытами на выбранной версии Mindustry.
- Зафиксировать версии источников и поведение, зависящее от игры.

**Exit:** нет противоречий между task model, compiler, scheduler, memory и Agent API.

## Phase 1 — Project model and ZIP VFS
- ZIP adapter, manifest, schema versions, migrations and atomic archive replacement.
- CodeSpace, Task, Library, Processor, Firmware, Asset and project config.
- Explorer показывает все project files, включая системные и служебные.
- Blockly MIPS serialization сохраняет block IDs, links, mutations, comments and shadow blocks.

**Exit:** проект проходит open/edit/save/reopen без потери структуры и идентификаторов.

## Phase 2 — Blockly language, types and libraries
- Общая base block catalog для каждого CodeSpace.
- Scope resolver super/global/local.
- Автоматический вывод Mindustry-native типов и библиотечных типов.
- Автоматическое static promotion для Object.
- Каталоги libraries с несколькими MIPS и экспортируемыми Toolbox categories.

**Exit:** блоки и типы валидируются единообразно; расширения не подменяют базовый язык.

## Phase 3 — Compiler frontend and command registry
- Blockly graph → normalized typed IR.
- Symbol/link resolution, inference, effects and source maps.
- Получение полного versioned command schema из game-side provider.
- Проверка arity, argument types, enums, ranges, symbols, memory and processor capabilities.

**Exit:** production compile использует schema активной версии игры/мода; offline cache явно отмечен stale/unverified.

## Phase 4 — Task planning and RTOS generation
- Раздельный анализ static/dynamic.
- Cost model с учётом generated instructions и RTOS overhead.
- Greedy dynamic task partitioner, safe Yield points, segment map.
- threadCount expansion и распределение runnable dynamic instances.
- Scheduler, master/mega, slave/micro, Global Watchdog, queue and memory protocols.

**Exit:** generated programs укладываются в проверенные лимиты; static никогда не split; dynamic continuation точна.

## Phase 5 — Shared memory, firmware and output
- Per-processor memory link tables.
- Bank-first/cell-second inventory and marker reconciliation.
- Context/global/super allocation and concurrent write protocol.
- Firmware compilation/validation.
- Только финальные MLOG в out; intermediates в build.

**Exit:** memory topology mismatch диагностируется до запуска; адреса не сдвигаются молча.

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

**Exit:** каждая операция имеет машинно-читаемый контракт, результат и тестовый сценарий.

## Phase 8 — Integration and scale validation
- Реальные процессоры разных типов и конфигураций.
- Static clones, dynamic thread distribution and continuation handoff.
- Task split sizing with measured instruction costs.
- Shared-memory corruption, disconnect, watchdog and recovery tests.
- Browser memory, large Blockly graph, ZIP and trace stress tests.

**Exit:** документированное поведение совпадает с проверенной игрой и браузерной платформой.

## Phase 9 — Mindustry editor modification mod

**DEFERRED — ПОСЛЕДНИЙ ЭТАП.**
- Создать Mindustry-мод, модифицирующий встроенный editor logic.
- Подключить мод к уже определённым Agent API и command registry contracts.
- Предоставить полный реестр команд, аргументов, допустимых значений и live validation.
- Реализовать доступ к processors, objects, memory cells/banks, variables, pause/stop/restart, trace и build block.
- Согласовать game/mod version negotiation и совместимость с обновлениями Mindustry.

Этот этап всегда остаётся последним. До него допускаются только test fixtures/adapters с явной пометкой, что это не live game integration.
