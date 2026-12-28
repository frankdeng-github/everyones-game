# Everyone's Game v0.1

A 3-plane voxel sandbox & companion prototype built with Rust + Godot 4.7 (`gdext` 0.5.6).

## Architecture (3-Plane Split)

1. **Data Plane (`data/*.json` + `rust/crates/voxel-data`)**:
   Strict JSON schemas, O(1) dense block/item/recipe/biome/entity registries, and `EGMC` binary chunk codec.
2. **Engine & Simulation Plane (`rust/crates/voxel-core`, `voxel-sim`, `voxel-gdext`)**:
   Pure Rust chunk meshing, terrain generation, simulation runtime, companion brain, and GDExtension bridge (`OurWorld`).
3. **Presentation Plane (`godot/`)**:
   Godot 4.7 scenes (`godot/scenes/OurWorld.tscn`), GDScript HUD/camera/input/player controller, and pixel-art assets (`assets/`).

## Build, Run & Verify

```bash
# Run architecture guard, Rust tests, and workspace check
./scripts/verify.sh

# Launch Godot 4.7
./scripts/run_game.sh
```

## License Split

- **Code (`rust/`, `godot/`, `scripts/`, `tools/`)**: GNU GPL v3.0 ([LICENSE](LICENSE))
- **Assets (`assets/`)**: All Rights Reserved ([assets/LICENSE-ASSETS.md](assets/LICENSE-ASSETS.md))
