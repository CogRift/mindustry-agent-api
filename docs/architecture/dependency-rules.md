# Правила зависимостей

## Допустимое направление

- UI → application services → domain contracts.
- Project services → VFS adapter interface; VFS implementation не знает о UI и game API.
- Blockly adapter → Blockly runtime + normalized block contracts; compiler frontend видит только normalized graph.
- Compiler frontend → project domain, registry interface, library type registry, diagnostics contracts.
- Task splitter → typed IR, processor capabilities and instruction cost model.
- Scheduler/master/slave generators → deployment and protocol contracts + MLOG emitter.
- Command registry core → provider interface; game/CLI adapter реализует provider.
- Agent API → transport adapters and debug operation contracts.
- UI components → design-system adapter, не raw controls разных библиотек.

## Запрещено

- Kernel импортирует scheduler implementation: только контракт.
- Master generator импортирует slave generator implementation или наоборот.
- Compiler зависит от DOM, Blockly rendering objects или component state.
- VFS обращается к live processor, game API или UI.
- Production command registry содержит hardcoded command table как источник истины.
- Agent API требует compiler internals для выполнения debug operations.
- Library переопределяет семантику base block.
- UI элемент хардкодит свой цвет, отступ, радиус, типографику или анимацию.
- Project archive хранит IDE runtime и личные UI preferences.

## Защита от циклов

- Общие типы помещаются в небольшие pure schema/domain contracts без side effects.
- Library dependencies образуют DAG; цикл приводит к диагностике с полным dependency path.
- Build graph хранит зависимости этапов и инвалидирует только потомков изменённого узла.
- CodeSpace/task call graph может содержать recursion только при явно определённой семантике stack/cycle; неподдерживаемая recursion диагностируется.
- Generator interfaces отделены от конкретного backend.
- Любое новое межмодульное ребро требует ADR: решение → причина → альтернативы → цена/риск.
