# ADR-0001: ZIP VFS

**Status: ACCEPTED. Extension OPEN.**

## Decision
One project is one ZIP container. Archive stores project data only; IDE runtime is separate. Source, config, system, code-spaces, libraries, firmware, assets, build and out are distinct.

## Reason
Single-file portability with inspectable entries and widely available tooling. A custom binary filesystem would add parser and migration burden without a confirmed need.

## Alternatives
- Custom binary container — rejected for initial format.
- Directory-only workspace — rejected as primary portable artifact.

## Cost/risk
ZIP central directory and decompression can cost memory/time on large projects. Need normalized paths, duplicate-path detection, decompression limits, atomic replacement and ZIP64 tests. Proposed .mlogly extension and exact MIPS envelope remain OPEN.
