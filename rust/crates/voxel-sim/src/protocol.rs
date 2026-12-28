use serde::{Deserialize, Serialize};
use voxel_core::ChunkPos;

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
    BreakBlock {
        x: i32,
        y: i32,
        z: i32,
    },
    PlaceBlock {
        x: i32,
        y: i32,
        z: i32,
        item_key: String,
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
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum SimEvent {
    ChunkDirty {
        pos: ChunkPos,
    },
    MeshReady {
        pos: ChunkPos,
    },
    InventoryChanged,
    CompanionUpdated {
        x: f32,
        y: f32,
        z: f32,
        mode: String,
    },
    Crafted {
        recipe_key: String,
    },
    Error {
        message: String,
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

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct PerfStatsSnapshot {
    pub tick_ms: f32,
    pub loaded_chunks: usize,
    pub pending_meshes: usize,
    pub ready_meshes: usize,
    pub active_companions: usize,
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq)]
pub struct WorldSnapshot {
    pub player_pos: [f32; 3],
    pub selected_hotbar: usize,
    pub hotbar: Vec<HotbarSlotSnapshot>,
    pub inventory: Vec<InventorySlot>,
    pub companion: CompanionState,
    pub companions: Vec<CompanionSnapshot>,
    pub camp_stockpile: Vec<InventorySlot>,
    pub perf: PerfStatsSnapshot,
}
