use std::sync::Arc;

use crate::{BlockId, ChunkData, ChunkLight, DimChunkPos, DimensionId, LocalVoxelPos};
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum SimCommand {
    MovePlayer {
        dx: f32,
        dy: f32,
        dz: f32,
    },
    SetPlayerPos {
        x: f32,
        y: f32,
        z: f32,
    },
    SyncPlayerMotion {
        x: f32,
        y: f32,
        z: f32,
        #[serde(default = "default_true")]
        on_ground: bool,
        #[serde(default)]
        vel_y: f32,
        #[serde(default)]
        in_water: bool,
        #[serde(default)]
        is_sprinting: bool,
        #[serde(default)]
        is_flying: bool,
    },
    StartEating {
        slot: usize,
    },
    StopEating,
    ConsumeItem {
        slot: usize,
    },
    BreakBlock {
        x: i32,
        y: i32,
        z: i32,
    },
    StartMining {
        x: i32,
        y: i32,
        z: i32,
        #[serde(default = "default_true")]
        on_ground: bool,
        #[serde(default)]
        eyes_underwater: bool,
    },
    UpdateMining {
        x: i32,
        y: i32,
        z: i32,
        #[serde(default = "default_true")]
        on_ground: bool,
        #[serde(default)]
        eyes_underwater: bool,
    },
    StopMining,
    DropItem {
        slot: usize,
        #[serde(default)]
        whole_stack: bool,
        #[serde(default)]
        dir: Option<[f32; 3]>,
    },
    PlaceBlock {
        x: i32,
        y: i32,
        z: i32,
        item_key: String,
    },
    PlaceBlockOriented {
        x: i32,
        y: i32,
        z: i32,
        item_key: String,
        face_normal: [i32; 3],
    },
    Craft {
        recipe_key: String,
    },
    SetCompanionMode {
        mode: String,
    },
    SelectHotbar {
        slot: usize,
    },
    RunCommand {
        line: String,
    },
    SwitchDimension {
        dimension: String,
    },
    PlaceStructure {
        structure_key: String,
        x: i32,
        y: i32,
        z: i32,
    },
    SaveStructure {
        key: String,
        name: Option<String>,
        x1: i32,
        y1: i32,
        z1: i32,
        x2: i32,
        y2: i32,
        z2: i32,
    },
    PlayerAttack {
        origin: [f32; 3],
        dir: [f32; 3],
        max_dist: f32,
    },
    InteractEntity {
        entity_id: u32,
    },
    RespawnPlayer,
    SummonEntity {
        entity_key: String,
        x: f32,
        y: f32,
        z: f32,
    },
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct InventorySlot {
    pub item_key: String,
    pub count: u16,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct HotbarSlotSnapshot {
    pub slot: usize,
    pub item_key: Option<String>,
    pub count: u16,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub durability: Option<u16>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub max_durability: Option<u16>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct MiningSnapshot {
    pub active: bool,
    pub x: i32,
    pub y: i32,
    pub z: i32,
    pub progress: f32,
    pub stage: u8,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct FallingBlockSnapshot {
    pub id: u32,
    pub block_key: String,
    pub x: f32,
    pub y: f32,
    pub z: f32,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct DroppedItemSnapshot {
    pub id: u32,
    pub item_key: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub place_block: Option<String>,
    pub count: u16,
    pub x: f32,
    pub y: f32,
    pub z: f32,
    pub age_ticks: u32,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct BlockBreakEvent {
    pub x: i32,
    pub y: i32,
    pub z: i32,
    pub block_key: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CompanionState {
    pub x: f32,
    pub y: f32,
    pub z: f32,
    pub mode: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CompanionSnapshot {
    pub id: u32,
    pub x: f32,
    pub y: f32,
    pub z: f32,
    pub state: String,
    pub carried_item: Option<String>,
    pub carried_count: u16,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
pub struct BeaconPosSnapshot {
    pub x: i32,
    pub y: i32,
    pub z: i32,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct PerfStatsSnapshot {
    pub tick_ms: f32,
    pub loaded_chunks: usize,
    pub pending_meshes: usize,
    pub ready_meshes: usize,
    pub active_companions: usize,
    pub active_tickets: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct EntitySnapshot {
    pub id: u32,
    pub entity_key: String,
    pub name: String,
    pub category: String,
    pub faction: String,
    pub sprite: String,
    #[serde(default)]
    pub visual_type: String,
    #[serde(default)]
    pub model: String,
    pub x: f32,
    pub y: f32,
    pub z: f32,
    pub yaw: f32,
    pub width: f32,
    pub height: f32,
    pub hp: f32,
    pub max_hp: f32,
    pub state: String,
    pub hurt_flash_ticks: u8,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct CombatEvent {
    pub kind: String,
    pub attacker_id: Option<u32>,
    pub target_id: Option<u32>,
    pub damage: f32,
    pub target_pos: [f32; 3],
    #[serde(default)]
    pub message: String,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct DialogueSnapshot {
    pub entity_id: u32,
    pub speaker: String,
    pub lines: Vec<String>,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct WorldSnapshot {
    pub dimension: String,
    #[serde(default)]
    pub active_map: String,
    pub player_pos: [f32; 3],
    #[serde(default)]
    pub player_hp: f32,
    #[serde(default)]
    pub player_max_hp: f32,
    #[serde(default)]
    pub player_dead: bool,
    #[serde(default)]
    pub player_hunger: u8,
    #[serde(default)]
    pub player_saturation: f32,
    #[serde(default)]
    pub player_air_ticks: i16,
    #[serde(default)]
    pub player_max_air_ticks: i16,
    #[serde(default)]
    pub game_mode: String,
    #[serde(default)]
    pub attack_charge: f32,
    #[serde(default)]
    pub eating_progress: f32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub player_knockback: Option<[f32; 3]>,
    #[serde(default)]
    pub player_sprite: String,
    #[serde(default)]
    pub player_visual_type: String,
    #[serde(default)]
    pub player_model: String,
    #[serde(default)]
    pub companion_visual_type: String,
    #[serde(default)]
    pub companion_model: String,
    pub selected_hotbar: usize,
    pub hotbar: Vec<HotbarSlotSnapshot>,
    pub inventory: Vec<InventorySlot>,
    pub companion: CompanionState,
    pub companions: Vec<CompanionSnapshot>,
    #[serde(default)]
    pub entities: Vec<EntitySnapshot>,
    #[serde(default)]
    pub recent_combat_events: Vec<CombatEvent>,
    #[serde(default)]
    pub active_dialogue: Option<DialogueSnapshot>,
    pub beacons: Vec<BeaconPosSnapshot>,
    pub camp_stockpile: Vec<InventorySlot>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub mining: Option<MiningSnapshot>,
    #[serde(default)]
    pub dropped_items: Vec<DroppedItemSnapshot>,
    #[serde(default)]
    pub recent_break_events: Vec<BlockBreakEvent>,
    #[serde(default)]
    pub recent_pickup_count: u16,
    #[serde(default)]
    pub keep_inventory: bool,
    #[serde(default)]
    pub day_time_ticks: u64,
    #[serde(default = "default_daylight")]
    pub daylight_factor: f32,
    #[serde(default = "default_weather_str")]
    pub weather: String,
    #[serde(default)]
    pub rain_strength: f32,
    #[serde(default)]
    pub thunder_strength: f32,
    #[serde(default)]
    pub lightning_flash: f32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub lightning_pos: Option<[f32; 3]>,
    #[serde(default)]
    pub moon_phase: u8,
    #[serde(default)]
    pub weather_remaining_ticks: u64,
    #[serde(default = "default_true")]
    pub do_weather_cycle: bool,
    #[serde(default)]
    pub falling_blocks: Vec<FallingBlockSnapshot>,
    pub perf: PerfStatsSnapshot,
}

fn default_true() -> bool {
    true
}

fn default_daylight() -> f32 {
    1.0
}

fn default_weather_str() -> String {
    "clear".to_string()
}

#[derive(Debug, Clone)]
pub enum ClientPacket {
    Handshake { protocol_version: u32 },
    Command(SimCommand),
    RequestSave,
}

#[derive(Debug, Clone)]
#[allow(clippy::large_enum_variant)]
pub enum ServerPacket {
    HandshakeAck {
        protocol_version: u32,
        default_dimension: DimensionId,
    },
    ChunkLoaded {
        pos: DimChunkPos,
        chunk: Arc<ChunkData>,
    },
    ChunkUnloaded {
        pos: DimChunkPos,
    },
    BlockDelta {
        pos: DimChunkPos,
        local: LocalVoxelPos,
        block_id: BlockId,
    },
    BlockMetaUpdated {
        pos: DimChunkPos,
        local: LocalVoxelPos,
        meta: Option<u16>,
    },
    ChunkLightUpdated {
        pos: DimChunkPos,
        light: Arc<ChunkLight>,
    },
    WorldSnapshot(WorldSnapshot),
    CommandOutput {
        ok: bool,
        message: String,
    },
    Error {
        message: String,
    },
}
