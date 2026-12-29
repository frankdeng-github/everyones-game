# Sunlit Demo (`sample_project/`)

Official everyones-game sample project (`schema_version: 3`, `extends_base_pack: true`).

## Contents
- `project.json`: Project manifest targeting `sunlit_grove`.
- `blocks/smelter.json`: Custom `smelter` block with `Solid`, `LightEmitter`, `LootDrop`, `Container`, `Interactable`, and `Tickable` components.
- `containers/smelter_3slot.json`: 3-slot (`input`, `fuel`, `output`) container layout.
- `graphs/smelter_interact.json`: Acyclic trigger graph (`on_block_interact` -> `action_open_container`).
- `scripts/smelter_tick.rhai`: Rhai tick script for the smelter block.
