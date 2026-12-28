# Everyone's Game v0.1 Architecture & Frozen Interface Contract

## 1. Data Plane (`data/*.json` + `voxel-data`)

All JSON files use `#[serde(deny_unknown_fields)]`.

### `data/blocks.json`
Array of `BlockDef` with sequential `id` `0..=11`:
- `id: u16`
- `key: String` (e.g. `"air"`, `"grass"`, `"dirt"`, `"stone"`, `"oak_log"`, `"oak_leaves"`, `"sand"`, `"water"`, `"planks"`, `"cobblestone"`, `"coal_ore"`, `"camp_beacon"`)
- `name: String`
- `solid: bool`
- `transparent: bool`
- `hardness: f32`
- `light_emission: u8`
- `textures: { top: String, side: String, bottom: String }`
- `drop_item: Option<String>` (must reference `items.json` `key`)

### `data/items.json`
Array of `ItemDef`:
- `key: String`
- `name: String`
- `max_stack: u16`
- `place_block: Option<String>` (must reference `blocks.json` `key`)

### `data/recipes.json`
Array of `RecipeDef`:
- `key: String`
- `name: String`
- `inputs: Vec<{ item: String, count: u16 }>`
- `output: { item: String, count: u16 }`

### `data/biomes.json`
Array of `BiomeDef`:
- `key: String`
- `name: String`
- `base_height: i32`
- `height_amplitude: i32`
- `surface_block: String`
- `subsurface_block: String`
- `deep_block: String`

### `data/entities.json`
Array of `EntityDef`:
- `key: String`
- `name: String`
- `max_hp: f32`
- `move_speed: f32`
- `width: f32`
- `height: f32`

### `EGMC` Binary Chunk Format (`voxel-data::storage::ChunkBinaryCodec`)
- Magic: `b"EGMC"` (4 bytes)
- Version: `1u8` (1 byte)
- Palette length: `u16` LE
- Palette entries: `u16` LE × palette_len
- RLE pairs: `(run_len: u16 LE, palette_idx: u16 LE)` until `CHUNK_VOLUME` (`16*16*16 = 4096`)
- Trailing IEEE CRC32: `u32` LE over all preceding bytes
- Atomic write: write `.tmp` -> `sync_all()` -> `rename()`

## 2. `voxel-core` Public Contract
- Constants: `CHUNK_SIZE: usize = 16`, `CHUNK_VOLUME: usize = 4096`
- Types: `ChunkPos { x: i32, y: i32, z: i32 }`, `VoxelCoord { x: i32, y: i32, z: i32 }`
- `ChunkData`: `new(pos: ChunkPos)`, `get(x, y, z) -> u16`, `set(x, y, z, id: u16)`, `as_slice() -> &[u16]`
- `MeshBuffer`: `positions: Vec<[f32; 3]>`, `normals: Vec<[f32; 3]>`, `uvs: Vec<[f32; 2]>`, `uv2s: Vec<[f32; 2]>`, `indices: Vec<u32>`
- `GreedyMesher::mesh(chunk: &ChunkData, registry: &GameDataRegistry) -> MeshBuffer`
- `TerrainGenerator::generate_chunk(seed: u64, pos: ChunkPos, registry: &GameDataRegistry) -> ChunkData`

## 3. `voxel-sim` Public Contract
- `SimCommand`:
  - `MovePlayer { dx: f32, dy: f32, dz: f32 }`
  - `BreakBlock { x: i32, y: i32, z: i32 }`
  - `PlaceBlock { x: i32, y: i32, z: i32, item_key: String }`
  - `Craft { recipe_key: String }`
  - `SetCompanionMode { mode: String }`
- `SimEvent`:
  - `ChunkDirty { pos: ChunkPos }`
  - `InventoryChanged`
  - `CompanionUpdated { x: f32, y: f32, z: f32, mode: String }`
  - `Crafted { recipe_key: String }`
  - `Error { message: String }`
- `InventorySlot { item_key: String, count: u16 }`
- `CompanionState { x: f32, y: f32, z: f32, mode: String }`
- `WorldSnapshot { player_pos: [f32; 3], companion: CompanionState, inventory: Vec<InventorySlot> }`
- `CompanionBrain`: `tick(&mut self, player_pos: [f32; 3], dt: f32) -> CompanionState`
- `SimRuntime`: `new(seed: u64, registry: Arc<GameDataRegistry>) -> Self`, `enqueue(&mut self, cmd: SimCommand)`, `tick(&mut self, dt: f32) -> Vec<SimEvent>`, `snapshot(&self) -> WorldSnapshot`

## 4. `OurWorld` GDExtension Contract (`voxel-gdext`)
- Class name: `OurWorld` (inherits `Node3D`, main scene `godot/scenes/OurWorld.tscn`)
- `#[func]` methods:
  - `init_world(&mut self, data_dir: GString, seed: i64) -> bool`
  - `step(&mut self, dt: f64)`
  - `send_command_json(&mut self, cmd_json: GString) -> bool`
  - `get_snapshot_json(&self) -> GString`
  - `get_chunk_mesh_dict(&self, cx: i32, cy: i32, cz: i32) -> Dictionary`
  - `get_texture_layers(&self) -> PackedStringArray`
- Godot Signals:
  - `#[signal] fn chunk_dirty(cx: i32, cy: i32, cz: i32);`
  - `#[signal] fn snapshot_updated(snapshot_json: GString);`
  - `#[signal] fn sim_error(message: GString);`
