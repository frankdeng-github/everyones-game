use std::sync::Arc;

use serde::{Deserialize, Serialize};
use voxel_core::ChunkPos;
use voxel_data::GameDataRegistry;

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum SimCommand {
    MovePlayer { dx: f32, dy: f32, dz: f32 },
    BreakBlock { x: i32, y: i32, z: i32 },
    PlaceBlock { x: i32, y: i32, z: i32, item_key: String },
    Craft { recipe_key: String },
    SetCompanionMode { mode: String },
}

#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum SimEvent {
    ChunkDirty { pos: ChunkPos },
    InventoryChanged,
    CompanionUpdated { x: f32, y: f32, z: f32, mode: String },
    Crafted { recipe_key: String },
    Error { message: String },
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct InventorySlot {
    pub item_key: String,
    pub count: u16,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct CompanionState {
    pub x: f32,
    pub y: f32,
    pub z: f32,
    pub mode: String,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct WorldSnapshot {
    pub player_pos: [f32; 3],
    pub companion: CompanionState,
    pub inventory: Vec<InventorySlot>,
}

pub struct CompanionBrain {
    pub state: CompanionState,
}

impl CompanionBrain {
    pub fn new() -> Self {
        Self {
            state: CompanionState {
                x: 2.0,
                y: 20.0,
                z: 2.0,
                mode: "follow".to_string(),
            },
        }
    }

    pub fn tick(&mut self, _player_pos: [f32; 3], _dt: f32) -> CompanionState {
        self.state.clone()
    }
}

impl Default for CompanionBrain {
    fn default() -> Self {
        Self::new()
    }
}

pub struct SimRuntime {
    pub seed: u64,
    pub registry: Arc<GameDataRegistry>,
    pub companion: CompanionBrain,
    pub player_pos: [f32; 3],
    pub inventory: Vec<InventorySlot>,
    queue: Vec<SimCommand>,
}

impl SimRuntime {
    pub fn new(seed: u64, registry: Arc<GameDataRegistry>) -> Self {
        Self {
            seed,
            registry,
            companion: CompanionBrain::new(),
            player_pos: [0.0, 20.0, 0.0],
            inventory: Vec::new(),
            queue: Vec::new(),
        }
    }

    pub fn enqueue(&mut self, cmd: SimCommand) {
        self.queue.push(cmd);
    }

    pub fn tick(&mut self, _dt: f32) -> Vec<SimEvent> {
        self.queue.clear();
        Vec::new()
    }

    pub fn snapshot(&self) -> WorldSnapshot {
        WorldSnapshot {
            player_pos: self.player_pos,
            companion: self.companion.state.clone(),
            inventory: self.inventory.clone(),
        }
    }
}
