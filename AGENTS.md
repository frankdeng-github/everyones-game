# AGENTS.md — Everyone's Game (Voxel Studio)

## 1. Authoritative Verification Commands
Fast check (local & Forgejo CI):
```bash
python3 scripts/verify.py --fast
```
Full gate (Rust fmt/clippy/workspace tests + release bench + `voxel-godot` + Godot headless E2E + Go `-race` tests):
```bash
./scripts/verify.sh --full
```

## 2. 5-Crate & Control-Plane Boundaries (Enforced by `scripts/arch_guard.py`)
- `voxel-schema` must NEVER import `voxel-core`, `voxel-mesher`, `voxel-scripting`, `voxel-godot`, `godot`, or `rhai`.
- `voxel-core` must NEVER import `voxel-mesher`, `voxel-scripting`, `voxel-godot`, `godot`, `GreedyMesher`, or `ChunkMeshData`.
- `voxel-mesher` must NEVER import `voxel-scripting`, `voxel-godot`, or `godot`.
- `voxel-scripting` must NEVER import `voxel-mesher`, `voxel-godot`, or `godot`.
- `voxel-godot` is the ONLY crate that imports `godot` (`godot = { version = "0.5.6", features = ["api-4-7"] }`).
- `godot/scripts/` and `godot/runtime/` must NEVER implement simulation rules or chunk persistence; `godot/runtime/` must NEVER import `res://studio/`.
- `services/multiplayer/` is the stdlib-only Go multiplayer control plane (lobby, node registry, signed join tickets) and must not embed Rust simulation rules.

## 3. Module Ownership
See [docs/CONTRACT_OWNERSHIP.md](docs/CONTRACT_OWNERSHIP.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
