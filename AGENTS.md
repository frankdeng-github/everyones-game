# AGENTS.md — Everyone's Game v0.2

## 1. Authoritative Verification Commands
Fast check (local & Forgejo CI):
```bash
python3 scripts/verify.py --fast
```
Full gate (Rust fmt/clippy/workspace tests + release bench + `voxel-gdext` + Godot headless E2E + Go `-race` tests):
```bash
./scripts/verify.sh --full
```

## 2. 6-Crate & Control-Plane Boundaries (Enforced by `scripts/arch_guard.py`)
- `voxel-data` must NEVER import `voxel-world`, `voxel-protocol`, `voxel-server`, `voxel-client`, `voxel-gdext`, or `godot`.
- `voxel-world` must NEVER import `voxel-protocol`, `voxel-server`, `voxel-client`, `voxel-gdext`, `godot`, `GreedyMesher`, or `ChunkMeshData`.
- `voxel-protocol` must NEVER import `voxel-server`, `voxel-client`, `voxel-gdext`, or `godot`.
- `voxel-server` must NEVER import `voxel-client`, `voxel-gdext`, `godot`, `GreedyMesher`, or `ChunkMeshData`.
- `voxel-client` must NEVER import `voxel-server`, `voxel-gdext`, or `godot`.
- `voxel-gdext` is the ONLY crate that imports `godot` (`godot = { version = "0.5.6", features = ["api-4-7"] }`).
- `godot/scripts/` must NEVER implement simulation rules or chunk persistence; it calls `OurWorld` and listens to its signals.
- `services/multiplayer/` is the stdlib-only Go multiplayer control plane (lobby, node registry, signed join tickets) and must not embed Rust simulation rules.

## 3. Module Ownership
See [docs/CONTRACT_OWNERSHIP.md](docs/CONTRACT_OWNERSHIP.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
