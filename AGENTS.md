# AGENTS.md — PixelRealm v0.1

## 1. Authoritative Verification Command
Every code or data change must pass:
```bash
./scripts/verify.sh
```
Which runs:
1. `python3 scripts/arch_guard.py`
2. `cargo test --manifest-path rust/Cargo.toml -p voxel-data`
3. `cargo check --manifest-path rust/Cargo.toml --workspace`

## 2. 3-Plane Boundaries (Enforced by `scripts/arch_guard.py`)
- `voxel-data` must NEVER import `voxel-core`, `voxel-sim`, `voxel-gdext`, or `godot`.
- `voxel-core` must NEVER import `voxel-sim`, `voxel-gdext`, or `godot`.
- `voxel-sim` must NEVER import `voxel-gdext` or `godot`.
- `voxel-gdext` is the ONLY crate that imports `godot` (`godot = { version = "0.5.6", features = ["api-4-7"] }`).
- `godot/scripts/` must NEVER implement simulation rules or chunk persistence; it calls `PixelRealmWorld` and listens to its signals.

## 3. Module Ownership
See [docs/CONTRACT_OWNERSHIP.md](docs/CONTRACT_OWNERSHIP.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
