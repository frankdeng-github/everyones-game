# everyones-game

A voxel sandbox & game creation engine built with a **5-Crate Rust Engine + Godot 4.7 (`gdext` 0.5.6) + Go Multiplayer Control Plane**.

## Architecture

1. **Schema Plane (`data/*.json`, `data/tags/*.json`, `sample_project/` + `rust/crates/voxel-schema`)**:
   `ResourceId` (`everyones_game:*`), `TagRegistry`, `DataComponentMap`, `DataPackLoader`, `.egr` Region storage, `WorldMetaSave`, `DataFixer`, and `voxel-schema-cli`.
2. **Engine & Simulation Plane (`rust/crates/voxel-core`, `voxel-mesher`, `voxel-scripting`, `voxel-godot`)**:
   - `voxel-core`: `ChunkData`, `DimensionId`, terrain generation, DDA raycast, `Aabb` sweep physics, `ClientPacket` / `ServerPacket` protocol, 20 TPS `IntegratedServer`, `ChunkTicketManager`, async `.egr` Region I/O, `CommandDispatcher`, companion AI.
   - `voxel-mesher`: Multi-threaded `GreedyMesher` + AO.
   - `voxel-scripting`: Rhai scripting runtime & sandboxed world hooks.
   - `voxel-godot`: Thin `OurWorld` GDExtension bridge (`libvoxel_godot.so`, `godot/addons/voxel_runtime.gdextension`).
3. **Presentation Plane (`godot/`)**:
   Godot scenes (`godot/scenes/OurWorld.tscn`), runtime (`godot/runtime/`), studio UI (`godot/studio/`), and pixel-art assets (`assets/`).
4. **Multiplayer Control Plane (`services/multiplayer/`)**:
   Stdlib-only Go HTTP control plane (guest auth, Rust node registry & least-loaded scheduler, HMAC-SHA256 join tickets).

## Build, Run & Verify

```bash
# Fast check (arch_guard, pytest, voxel-schema, workspace check, Go vet/test)
python3 scripts/verify.py --fast

# Full verification (Rust fmt/clippy/tests/bench, Godot headless E2E, Go -race)
./scripts/verify.sh --full

# Launch Godot
./scripts/run_game.sh
```

## License & Disclosures

- **Code (`rust/`, `godot/`, `services/`, `scripts/`, `tools/`)**: GNU GPL v3.0 ([LICENSE](LICENSE))
- **Third-Party Software Notices**: [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt)
- **Assets (`assets/`)**: [assets/LICENSE-ASSETS.md](assets/LICENSE-ASSETS.md)
- **AI Content & Asset Provenance Disclosure**: [AI_DISCLOSURE.md](AI_DISCLOSURE.md)


## Editor & Export (M0–M5)
- **Studio**: Launch `godot/studio/main_window.tscn` (Project Hub, 3D RID Viewport, Trigger Graph & Rhai Editor, Schema Inspector, AI Dock, and Export Game dialog).
- **Export**: Click **Export Game** in the top toolbar to export `game_data` or `pck` bundles via `studio_daemon`.
- **Multiplayer Control Plane**: `services/multiplayer/` provides lobby, node registry, and signed join tickets.
- **Verification**: Run `python3 scripts/verify.py --fast` or `./scripts/verify.sh --full`.
