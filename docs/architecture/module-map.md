# Модульная карта

| Модуль | Ответственность | Вход | Выход |
|---|---|---|---|
| UI shell | вкладки, панели, навигация, команды | действия пользователя | UI actions |
| Design-system adapter | MD3 tokens/components/states/motion | тема и UI contracts | единая визуальная система |
| Project model | Project/CodeSpace/Task/Library/Processor | VFS documents | domain entities |
| VFS adapter | ZIP read/write, indexing, migration, atomic commit | archive | project entries |
| Block editor adapter | Blockly serialization и editor bridge | MIPS workspace | normalized block graph |
| Base block catalog | общий набор базовых блоков | command/type descriptors | base Toolbox |
| Library manager | зависимости, exports, library types | library folders | дополнительные категории/функции |
| Type inference | вывод и объединение типов, Object effects | block graph/symbols | typed symbols/effects |
| Command registry | загрузка и cache game schema | game provider | command catalog |
| Project validator | scopes/types/links/memory/dependencies | project model | diagnostics |
| Compiler pipeline graph/registry | композиция pass'ов, typed ports, versions и project config | /rtos/compiler + IDE registry | validated pass DAG |
| Block Environment builder | объединение базовых/library/native blocks, types, commands и target capabilities | project + game registry + processor profiles | typed Block Environment |
| Compiler frontend | нормализация и typed IR | Block Environment + graph + contracts | AST / TypedModel |
| IR and async lowering | HIR, state machines, continuation and frame layout | AST / TypedModel | L0–L8 typed artifacts |
| Yield Inserter | safe-point analysis and automatic yield lowering | CFG + effects + budget config | ContinuationIR |
| Task splitter | безопасные границы и fit | ContinuationIR + processor profile | sequential segments + execution manifest |
| Task splitter | безопасные границы и fit | IR + processor profile | sequential segments |
| Placement planner | формирование Worker/Worker-group pool и назначение READY Task Instances | split plan + processor profiles + load model | Worker allocation + processor groups |
| Scheduler generator | queues, task states, dispatch | deployment plan | scheduler MLOG units |
| Master generator | boot, inventory, watchdog, Task Instance lifecycle and sole Worker assignment | cluster + lease/dispatch contract | Master Kernel program |
| Worker generator | load Task Instance context, execute assigned continuation, save may-write set, report outbox and run dispatcher | Master-owned Worker inbox assignment | Worker program / Worker-group members |
| Firmware pipeline | проверка и упаковка firmware | firmware MLOG | firmware output |
| Asset pipeline | raw draw source → points/commands | source assets | hashed compiled assets |
| Diagnostics | stage diagnostics and source mapping | stage outputs | console records |
| Debug bridge | host/game transport | Agent API requests | responses/events |
| Agent API | stable debug operations | typed request | typed result/event |
| Build manager | incremental graph/cache/output commit | hashes and stage outputs | build/out |
| Execution manifest | Task/Task Instance/Worker allocations, assignments, contexts, segments and continuation links | verified build + placement plan | build/execution-threads.json |

Scheduler, master and slave are separate generators and source directories. Они используют общие протоколы, но не импортируют реализацию друг друга. Firmware pipeline не является частью kernel. Agent API не зависит от compiler UI. Command registry schema используется editor/compiler/debug, но registry core не реализует транспорт.
