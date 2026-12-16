# Variable scopes and automatic type inference

## Иерархия

| Scope | Доступность | Владелец | Хранение |
|---|---|---|---|
| super | вся система, все processors и CodeSpaces | deployment/system | shared memory super region |
| global | все tasks/instances одного CodeSpace | CodeSpace | shared memory region CodeSpace |
| local | один Task Instance | Task Instance | persistent Task Instance context в shared memory для сериализуемых значений; processor-local storage/affinity для native Object |

### super
Переменные уровня системы. Все processors и CodeSpaces обращаются к ним через shared-memory protocol. ID привязаны к project/system, а не к физическому адресу. При нескольких master clusters нужен cross-cluster consistency protocol — OPEN.

### global
Общая область одного CodeSpace. Все tasks и instances внутри этого CodeSpace видят одно значение. Это общая область CodeSpace, не отдельная копия на каждый Task Instance или Worker. Параллельные writers требуют определённой политики: single-writer, versioned record, lock или библиотечный atomic protocol. Нельзя предполагать атомарность составной записи.

### local
Локальные значения принадлежат Task Instance, а не Worker. Число Task Instances определяется запусками/start/spawn и не выводится из threadCount: threadCount задаёт количество Worker ресурсов для Task. Каждый Task Instance имеет независимый persistent context. На каждом scheduler-visible Yield compiler-derived may-write set сохраняет все сериализуемые переменные, которые могли быть изменены с момента загрузки контекста, для static и dynamic одинаково. Restore/read set вычисляется отдельно; liveness может ограничивать загрузку значений при Resume, но не удаляет сохранённые значения из контекста. Worker может по очереди загружать контексты разных Task Instances; Master Kernel назначает их Workers.

## Вывод типов без явных деклараций

Пользователь не ставит тип переменной вручную. Тип выводится из констант и выражений присваивания, output type блока/команды, linked symbols, возвращаемого типа library function и library type provider.

Примеры:
- set a = 1 + 1 → num.
- set a = reactor1 → Building/Object.
- sensor может вернуть num или Object в зависимости от свойства; точный output type берётся из command descriptor.
- сравнение семантически boolean, но в native MLOG truth обычно представлен числами 0/1.

Повторное присваивание может менять runtime category переменной; при анализе учитываются все пути выполнения, а не только первое присваивание.

## Mindustry native type foundation

MLOG использует две базовые категории runtime values: **Number** и **Object**. Number — 64-bit floating-point value; bitwise operations имеют отдельную signed 64-bit integer семантику. К Object относятся string, live Building/Unit references и другие игровые объекты. Параметрические типы команд не равны типам переменных.

| Mlogly type | Native category | Примечание |
|---|---|---|
| num / number | Number | double semantics |
| bool | Number refinement (0/1) | не отдельный native object payload |
| string | Object | текстовый объект |
| Building | Object | live instance building |
| Unit | Object | live instance unit |
| Team | Object/content reference | уточняется registry |
| Content | Object/content reference | concrete subclasses from game |
| BuildingType/UnitType | command parameter descriptor | не live Building/Unit |
| Senseable, Target, Op, Comp | command parameter descriptors | допустимые значения приходят из game schema |
| null/sentinel | command-specific | точные conversion rules из game |

Типы и категории конкретной версии должны быть подтверждены live registry и исходниками игры, а не только этой обзорной таблицей.

## Library-defined types

Library type descriptor обязан объявлять stable type ID/version/namespace, display name и owning library, storage class (native Number, native Object или serializable numeric record), inference/construction rules, compatible block inputs/outputs, conversion/comparison/copy semantics, serializer/deserializer для persistent Task Instance context и shared memory, native object affinity flag и layout/version numeric record.

Library type не может притворяться сериализуемым, если он содержит native Building/Unit reference. Numeric struct/locator может сохраняться в Task Instance context при наличии проверенного serializer и может использоваться dynamic Task при соблюдении остальных migration/splitting constraints.

## Object values and task class

Нативные Object references не могут копироваться в cell/bank как pointer. Любой Object-capable путь в локальной переменной Task автоматически делает Task static и processor-affine. Native Object в super/global запрещён: compile error с предложением использовать serializable locator DTO, не сам объект. При этом обычные сериализуемые local variables static Task Instance всё равно сохраняются на Yield; Object affinity не отменяет общий контекстный протокол. Точное processor-local per-instance хранение native Object при multiplexing нескольких Object-bearing instances на одном Worker остаётся OPEN.

## Locator workaround

Library может передать координаты x/y, expected content type и необязательный стабильный game-side discriminator как числовую запись. Получатель ищет подходящий объект среди собственных links и только после совпадения получает локальный Object. Locator сам по себе не static. Task Instance, сохраняющий настоящий найденный Object, исполняется как часть static/processor-affine Task. Ноль/несколько совпадений дают typed failure, не произвольный выбор.

## Type joins and diagnostics

При нескольких присваиваниях analyzer строит union всех возможных типов. num+num → num. num+Object → mixed union с Object effect; task static. Неподходящий тип на socket аргумента команды даёт ошибку у конкретного consuming block.

IDE отображает inferred type, native storage category, assignment sites и причину static promotion. Типовая модель языка Mlogly не должна смешивать variable value types с parameter-only command types.
