# Contributing to Everyone's Game

Welcome! Everyone's Game uses a 3-plane architecture so contributors can work on
data (`data/*.json`), Godot presentation (`godot/scripts/`), or Rust engine
crates (`rust/crates/*`) independently.

## Non-Rust Contributions

- **Blocks, Items, Recipes, Biomes, Entities**: Edit `data/*.json`.
  All JSON files are strictly validated by `voxel-data` (`#[serde(deny_unknown_fields)]`).
  Run `./scripts/verify.sh` to validate your changes.
- **Godot UI, Camera, Input, Audio**: Edit `godot/scripts/` and `godot/scenes/`.
  Keep simulation logic out of GDScript; call `OurWorld` methods and
  listen to its signals.

## Contributor License Agreement (CLA)

All contributions require signing [CLA.md](CLA.md) so the founder retains
commercial and store publishing rights while keeping the codebase open under
GNU GPL v3.0.
