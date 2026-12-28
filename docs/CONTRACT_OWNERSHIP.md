# Everyone's Game v0.1 Contract Ownership

| Phase / Role | Owned Paths | Forbidden Paths |
|---|---|---|
| Phase 0 (`contract-base`) | `LICENSE`, `CLA.md`, `CONTRIBUTING.md`, `README.md`, `AGENTS.md`, `.gitignore`, `docs/*`, `data/*`, `rust/Cargo.toml`, `rust/crates/voxel-data/*`, `scripts/*`, `tools/*`, `assets/*` | — |
| `voxel-core` | `rust/crates/voxel-core/src/*` | `voxel-data`, `voxel-sim`, `voxel-gdext`, `godot/` |
| `voxel-sim` | `rust/crates/voxel-sim/src/*` | `voxel-data`, `voxel-core`, `voxel-gdext`, `godot/` |
| `voxel-gdext` | `rust/crates/voxel-gdext/src/*` | `voxel-data`, `voxel-core`, `voxel-sim`, `godot/` |
| `godot-ui` | `godot/scenes/*`, `godot/scripts/*`, `godot/project.godot` | `rust/`, `data/` |
