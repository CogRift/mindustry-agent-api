# ADR-0002: Naming conventions

**Status: ACCEPTED.**

## Decision
kebab-case for folders and files; camelCase for serialized fields; PascalCase for type names; stable opaque IDs for entities; preserve native Mindustry symbol spelling.

## Reason
One predictable cross-platform path convention, separated from language and display-name conventions.

## Alternatives
snake_case everywhere or paths derived from display names.

## Cost/risk
Adapters must map stable IDs to human labels; native names cannot be normalized when doing so changes Mindustry symbol resolution.
