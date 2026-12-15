# ADR-0005: Unified cell/bank inventory

**Status: ACCEPTED. Marker location OPEN.**

## Decision
Cell and bank are one logical shared memory. Discover banks first, then cells. Each processor stores a local link table to stable logical memory IDs. Master assigns/verifies marker and sequence on startup.

## Reason
Stable logical addresses must not rely on processor-local link order. One allocation model supports contexts, global/super variables, queues and telemetry.

## Alternatives
- Independent cell and bank allocators — rejected.
- Raw local link index as stable address — rejected.
- Compact address ranges after block removal — rejected because it rebinds live data.

## Cost/risk
Marker consumes one slot per block unless separate metadata storage is used. Missing block cannot physically be zeroed; logical region becomes zero/unavailable and is logged. No silent renumbering.
