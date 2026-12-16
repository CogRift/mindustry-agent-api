# Mlogly

Mlogly — проектируемая веб-IDE, компилятор и генератор RTOS для Mindustry Logic (MLOG). Назначение — авторинг, сборка и явная отладка многопроцессорных систем Mindustry.

## Статус

**Архитектурное проектирование.** Реализация IDE, компилятора, RTOS и игрового Agent API ещё не начата. Это спецификация архитектуры и контрактов, а не описание уже существующей реализации.

Метки решений: **ACCEPTED** — подтверждено владельцем проекта; **PROPOSED** — архитектурная рекомендация; **OPEN** — требуется решение или проверка; **DEFERRED** — сознательно отложено.

## Архитектурные инварианты

- Один проект — один ZIP VFS. IDE не хранится внутри проекта.
- Blockly MIPS — визуальный исходник. CodeSpace объединяет задачи и global-переменные.
- Library — каталог с несколькими MIPS-модулями, экспортами блоков, функций и типов.
- Static task не делится и не сохраняет контекст на Yield. Dynamic task сохраняет/восстанавливает контекст на каждом Yield и может делиться на последовательные сегменты.
- threadCount — число независимых копий задачи, а не число сегментов.
- Любая переменная с нативным Mindustry Object-типом автоматически переводит задачу в static.
- Переменные имеют уровни super, global и local; тип выводится из присваиваний и контрактов блоков.
- Cell (64) и bank (512) — физические формы общей shared-memory модели.
- Команды и семантическая валидация берутся из активной игры/мода, а не из захардкоженной таблицы IDE.
- UI использует MD3 Expressive через единый design-system adapter.
- Mindustry-мод, модифицирующий встроенный редактор, находится в последней фазе ROADMAP.

## Навигация

- [Архитектура](docs/architecture/overview.md)
- [Модульная карта](docs/architecture/module-map.md)
- [Зависимости](docs/architecture/dependency-rules.md)
- [Модель проекта](docs/project-model/project-model.md)
- [ZIP VFS](docs/project-format/vfs-layout.md)
- [Static/dynamic tasks и потоки](docs/runtime/task-model.md)
- [PROPOSED: dynamic frame schema](docs/runtime/frame-schema.md)
- [Переменные и вывод типов](docs/runtime/variables-and-types.md)
- [Подключённые блоки процессора](docs/runtime/processor-links.md)
- [Shared memory](docs/runtime/shared-memory.md)
- [Пайплайн компиляции](docs/compiler/pipeline.md)
- [Compiler pipeline overview](docs/compiler/pipeline.md)\n- [L0–L8 contracts](docs/compiler/ir/L0-L8.contracts.md)\n- [IR invariants](docs/compiler/ir/invariants.md)
- [Dynamic frame schema](docs/compiler/ir/frame-schema.md)
- [Effects join table](docs/compiler/effects.join.table.md)\n- [Compiler architecture readiness](docs/compiler/architecture-readiness.md)\n- [PROPOSED: formal IR invariants](docs/compiler/ir/invariants.md)
- [PROPOSED: effects join table](docs/compiler/effects.join.table.json)
- [PROPOSED: формальные compiler/IR/runtime-контракты](docs/compiler/proposed-contracts.md)
- [Диагностика и привязка ошибок](docs/diagnostics/diagnostic-contract.md)
- [Контракт RTOS](docs/rtos/kernel-contract.md)
- [Предложения по координации и отказоустойчивости](docs/architecture/proposals/coordination-and-failover.md)
- [Базовые блоки и libraries](docs/blocks/base-blocks-and-libraries.md)
- [Реестр команд](docs/mindustry/command-registry.md)
- [Agent API](docs/debug/agent-api.md)
- [MD3 UI](docs/ui/architecture.md)
- [Drawing assets](docs/assets/drawing-pipeline.md)
- [Производительность и тесты](docs/quality/performance-and-validation.md)
- [Mindustry и Fandom research](docs/research/mindustry-sources.md)
- [ADR](docs/architecture/adr/decision-log.md)
- [Roadmap](ROADMAP.md)

## Именование и форматы

Каталоги и файлы используют **kebab-case**. Поля сериализованных данных — camelCase. Имена сущностей — стабильные opaque IDs, независимые от отображаемых имён. Нативные символы Mindustry сохраняют точное написание.

Контейнер — ZIP. Расширение .mlogly — PROPOSED/OPEN. .mips — версионированное сериализованное Blockly workspace с Mlogly metadata; точная схема envelope — OPEN.

## Источники истины

Активная игра/мод — источник командной схемы, аргументов, значений и runtime-валидации. Исходники Mindustry и официальная Logic Wiki объясняют поведение конкретной версии; Fandom и community wiki — вторичные справочники, требующие проверки версии. См. [исследование источников](docs/research/mindustry-sources.md).
