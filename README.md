# Everyone's Game v0.2

A voxel sandbox & companion prototype built with a **6-Crate Rust Engine + Godot 4.7 (`gdext` 0.5.6) + Go Multiplayer Control Plane**.

## Architecture

1. **Data Plane (`data/*.json`, `data/tags/*.json` + `rust/crates/voxel-data`)**:
   `ResourceId` (`everyones_game:*`), `TagRegistry`, `DataComponentMap`, `DataPackLoader`, `.egr` Region storage, `WorldMetaSave`, and `DataFixer`.
2. **Engine & Simulation Plane (`rust/crates/voxel-world`, `voxel-protocol`, `voxel-server`, `voxel-client`, `voxel-gdext`)**:
   - `voxel-world`: `ChunkData`, `DimensionId`, terrain generation, DDA raycast, `Aabb` sweep physics.
   - `voxel-protocol`: `ClientPacket` / `ServerPacket` and zero-copy `LocalTransport`.
   - `voxel-server`: 20 TPS `IntegratedServer`, `ChunkTicketManager` load/unload, async `.egr` Region I/O, `CommandDispatcher` (`/tp`, `/give`, `/setblock`, `/save`, `/companion`, `/dim`, `/help`), companion AI.
   - `voxel-client`: `ClientWorld` chunk cache, multi-threaded `GreedyMesher` + AO, client DDA raycast.
   - `voxel-gdext`: Thin `OurWorld` GDExtension bridge.
3. **Presentation Plane (`godot/`)**:
   Godot scenes (`godot/scenes/OurWorld.tscn`), player controller, HUD (`/` command bar, crafting, hotbar), and pixel-art assets (`assets/`).
4. **Multiplayer Control Plane (`services/multiplayer/`)**:
   Stdlib-only Go HTTP control plane (guest auth, Rust node registry & least-loaded scheduler, HMAC-SHA256 join tickets).

## Build, Run & Verify

```bash
# Fast check (arch_guard, pytest, voxel-data, workspace check, Go vet/test)
python3 scripts/verify.py --fast

# Full verification (Rust fmt/clippy/tests/bench, Godot headless E2E, Go -race)
./scripts/verify.sh --full

# Launch Godot
./scripts/run_game.sh
```

## License Split

- **Code (`rust/`, `godot/`, `services/`, `scripts/`, `tools/`)**: GNU GPL v3.0 ([LICENSE](LICENSE))
- **Assets (`assets/`)**: All Rights Reserved ([assets/LICENSE-ASSETS.md](assets/LICENSE-ASSETS.md))
