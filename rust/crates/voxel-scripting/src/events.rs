use std::collections::HashMap;

use voxel_schema::TriggerNodeKind;

#[derive(Debug, Clone, PartialEq)]
pub enum TriggerEvent {
    BlockInteract {
        pos: [i32; 3],
        block_key: String,
    },
    BlockBreak {
        pos: [i32; 3],
        block_key: String,
    },
    BlockTick {
        pos: [i32; 3],
        block_key: String,
        tick: u64,
    },
    ContainerChanged {
        pos: [i32; 3],
        layout_id: String,
    },
    EntityDeath {
        entity_key: String,
        pos: [f32; 3],
    },
}

impl TriggerEvent {
    pub fn origin_pos(&self) -> [i32; 3] {
        match self {
            Self::BlockInteract { pos, .. }
            | Self::BlockBreak { pos, .. }
            | Self::BlockTick { pos, .. }
            | Self::ContainerChanged { pos, .. } => *pos,
            Self::EntityDeath { pos, .. } => [
                pos[0].floor() as i32,
                pos[1].floor() as i32,
                pos[2].floor() as i32,
            ],
        }
    }

    pub fn matches_node_kind(&self, kind: &TriggerNodeKind) -> bool {
        matches!(
            (self, kind),
            (Self::BlockInteract { .. }, TriggerNodeKind::OnBlockInteract)
                | (Self::BlockBreak { .. }, TriggerNodeKind::OnBlockBreak)
                | (Self::BlockTick { .. }, TriggerNodeKind::OnBlockTick)
                | (
                    Self::ContainerChanged { .. },
                    TriggerNodeKind::OnContainerChanged
                )
                | (Self::EntityDeath { .. }, TriggerNodeKind::OnEntityDeath)
        )
    }
}

#[derive(Debug, Clone, PartialEq)]
pub enum WorldAction {
    OpenContainer { pos: [i32; 3], layout_id: String },
    SetBlock { pos: [i32; 3], block_key: String },
    GiveItem { item_key: String, count: u16 },
    SpawnEntity { entity_key: String, pos: [f32; 3] },
    EmitToast { message: String },
    SetMeta { key: String, value: String },
}

#[derive(Debug, Clone, Default)]
pub struct ExecutionContext {
    pub origin_pos: [i32; 3],
    pub inventory_counts: HashMap<String, u16>,
    pub meta: HashMap<String, String>,
    pub rng_roll: f32,
}
