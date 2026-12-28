# Everyone's Game v0.2 Contract Ownership

## Milestone 1 (Active)
- `voxel-data` (`rust/crates/voxel-data/*`, `data/*`): Data-driven schemas, `ResourceId`, `TagRegistry`, `DataComponentMap`, `DataPackLoader`, `.egr` `RegionStore`, `WorldMetaSave`, `DataFixer`.

## Milestone 2/3 Frozen 6-Crate Ownership Matrix

| Crate / Layer | Owned Paths | Forbidden Dependencies |
|---|---|---|
| `voxel-data` | `rust/crates/voxel-data/*`, `data/*` | `voxel-world`, `voxel-protocol`, `voxel-server`, `voxel-client`, `voxel-gdext`, `godot` |
| `voxel-world` | `rust/crates/voxel-world/*` | `voxel-protocol`, `voxel-server`, `voxel-client`, `voxel-gdext`, `godot` |
| `voxel-protocol` | `rust/crates/voxel-protocol/*` | `voxel-server`, `voxel-client`, `voxel-gdext`, `godot` |
| `voxel-server` | `rust/crates/voxel-server/*` | `voxel-client`, `voxel-gdext`, `godot` |
| `voxel-client` | `rust/crates/voxel-client/*` | `voxel-server`, `voxel-gdext`, `godot` |
| `voxel-gdext` | `rust/crates/voxel-gdext/*` | `rand::`, `tokio::`, `std::fs::write` (thin bridge only) |
| `godot` | `godot/scenes/*`, `godot/scripts/*`, `godot/project.godot` | `OS.execute`, direct simulation rules or chunk persistence |
