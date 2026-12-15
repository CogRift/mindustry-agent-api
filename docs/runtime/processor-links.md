# Processor link profile

## Два обязательных уровня описания

Link config содержит одновременно:

1. **Количественный inventory:** сколько блоков каждого game content type ожидается.
2. **Конкретные binding records:** какие именованные links должны существовать, какие объекты они должны разрешать и какой символ использует MLOG.

Одного количества недостаточно — два реактора могут быть перепутаны местами. Одних имён недостаточно — отсутствующий/лишний объект не выявится.

## Quantitative inventory

Для каждого стабильного content ID задаётся expected count или диапазон, например reactors=2, memoryBank=4, memoryCell=3. Правило может быть strict или allow-extra. Локализованное отображаемое имя не является ключом.

## Concrete enumeration

Каждый binding включает bindingId, Mlogly symbol (например reactor1), expected content type, ordinal/role, required/optional, optional world coordinate/position constraint, processorId and clusterId, capabilities expected by source program.

Символ может быть именем linked building, экспортированным в MLOG variable namespace. Фактический link index является локальным для конкретного processor и хранится только в runtime-resolved mapping.

## Runtime validation states

- MATCHED — symbol разрешён в нужный тип/объект.
- MISSING — required link не существует.
- TYPE_MISMATCH — имя разрешилось в неправильный тип.
- DUPLICATE — неоднозначное несколько совпадений.
- EXTRA — link не описан inventory.
- STALE — ранее сохранённая привязка изменилась.
- UNVERIFIED — игра недоступна, проверена только проектная декларация.

## Compiler and runtime behavior

Compiler сверяет использование linked symbols в задаче с доступным link profile. Object-тип linked symbol автоматически вызывает static promotion. После запуска game adapter повторно сверяет физические links, потому что порядок/содержимое connections может измениться между world reloads.

Нельзя молча подменять отсутствующий reactor1 другим реактором того же типа, если binding объявлен конкретным.

## OPEN

- Генерировать ли ordinal aliases автоматически из quantitative inventory или требовать явный binding list.
- Насколько стабильны координаты и как использовать их как дополнительный matcher.
- Точная семантика дубликатов имен link в выбранной версии Mindustry.
