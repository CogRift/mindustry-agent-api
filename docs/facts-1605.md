# Mindustry 160.5 API invariants

## `world.query.links`

- **FACT** — link discovery combines `Building.proximity`, `Building.power.links`, and `LogicBuild.links`.
- **FACT** — proximity neighbors are reported as `adjacent`, or `liquid` when both adjacent buildings support liquids.
- **FACT** — power links are stored in `building.power.links` as an `IntSeq` of packed tile positions; iterate by index with `get(i)`, not foreach.
- **FACT** — live verification on Mindustry 160.5 observed committed power and proximity links immediately after commit; no extra-tick delay was observed.
