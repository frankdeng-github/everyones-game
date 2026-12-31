use voxel_schema::{BlockDef, DataComponentValue, ItemDef, ItemStack, ResourceId, ToolKind};

use crate::DimensionId;

pub const DAMAGE_COMPONENT_KEY: &str = "everyones_game:damage";
pub const BREAK_COOLDOWN_TICKS: u8 = 5;

pub fn item_stack_damage(stack: &ItemStack) -> u16 {
    let Ok(key) = ResourceId::parse(DAMAGE_COMPONENT_KEY) else {
        return 0;
    };
    match stack.components.get(&key) {
        Some(DataComponentValue::Int(v)) => (*v).clamp(0, u16::MAX as i64) as u16,
        _ => 0,
    }
}

/// Apply `amount` durability damage to `stack`. Returns `true` if the item broke (`damage >= max_durability`).
pub fn damage_item_stack(stack: &mut ItemStack, max_durability: u16, amount: u16) -> bool {
    if max_durability == 0 || amount == 0 {
        return false;
    }
    let next = item_stack_damage(stack).saturating_add(amount);
    if next >= max_durability {
        return true;
    }
    if let Ok(key) = ResourceId::parse(DAMAGE_COMPONENT_KEY) {
        stack
            .components
            .insert(key, DataComponentValue::Int(next as i64));
    }
    false
}

/// Check whether `held_item` can harvest drops from `block` under Minecraft rules.
pub fn can_harvest_block(block: &BlockDef, held_item: Option<&ItemDef>) -> bool {
    if !block.requires_tool {
        return true;
    }
    let Some(item) = held_item else {
        return false;
    };
    let tool = item.resolved_tool_kind();
    let matches_tool = match block.preferred_tool {
        Some(ToolKind::None) | None => true,
        Some(req) => tool == req,
    };
    matches_tool && item.harvest_tier >= block.min_harvest_tier
}

/// Exact Minecraft Java per-tick (20 TPS) block breaking progress increment.
/// - Harvestable: `speed / (hardness * 30)` -> base time `hardness * 1.5 s`
/// - Unharvestable: `speed / (hardness * 100)` -> base time `hardness * 5.0 s`
/// - Underwater (eyes submerged): `× 0.2`; Airborne (`!on_ground`): `× 0.2`.
pub fn calc_mining_progress_per_tick(
    block: &BlockDef,
    held_item: Option<&ItemDef>,
    on_ground: bool,
    eyes_underwater: bool,
) -> f32 {
    if block.hardness < 0.0 {
        return 0.0;
    }
    if block.hardness == 0.0 {
        return 1.0;
    }

    let can_harvest = can_harvest_block(block, held_item);
    let mut speed = 1.0f32;
    if let Some(item) = held_item {
        let tool = item.resolved_tool_kind();
        let effective = match block.preferred_tool {
            Some(req) if req != ToolKind::None => tool == req,
            _ => false,
        };
        if effective {
            speed = item.mining_speed.max(1.0);
        }
    }

    if eyes_underwater {
        speed *= 0.2;
    }
    if !on_ground {
        speed *= 0.2;
    }

    let divisor = if can_harvest { 30.0 } else { 100.0 };
    (speed / (block.hardness * divisor)).clamp(0.0, 1.0)
}

#[derive(Debug, Clone)]
pub struct MiningState {
    pub active: bool,
    pub dimension: DimensionId,
    pub target: [i32; 3],
    pub progress: f32,
    pub stage: u8,
    pub cooldown_ticks: u8,
    pub on_ground: bool,
    pub eyes_underwater: bool,
    pub slot: usize,
}

impl Default for MiningState {
    fn default() -> Self {
        Self {
            active: false,
            dimension: DimensionId::overworld(),
            target: [0, 0, 0],
            progress: 0.0,
            stage: 0,
            cooldown_ticks: 0,
            on_ground: true,
            eyes_underwater: false,
            slot: 0,
        }
    }
}

pub enum MiningTickOutcome {
    Idle,
    Changed,
    Completed {
        dimension: DimensionId,
        target: [i32; 3],
        can_harvest: bool,
        durability_cost: u16,
    },
}

impl MiningState {
    pub fn start(
        &mut self,
        dimension: DimensionId,
        target: [i32; 3],
        slot: usize,
        on_ground: bool,
        eyes_underwater: bool,
    ) -> bool {
        let target_changed = !self.active
            || self.target != target
            || self.dimension != dimension
            || self.slot != slot;
        self.active = true;
        self.dimension = dimension;
        self.target = target;
        self.slot = slot;
        self.on_ground = on_ground;
        self.eyes_underwater = eyes_underwater;
        if target_changed {
            self.progress = 0.0;
            self.stage = 0;
        }
        target_changed
    }

    pub fn update(
        &mut self,
        dimension: DimensionId,
        target: [i32; 3],
        slot: usize,
        on_ground: bool,
        eyes_underwater: bool,
    ) -> bool {
        if !self.active {
            return self.start(dimension, target, slot, on_ground, eyes_underwater);
        }
        self.on_ground = on_ground;
        self.eyes_underwater = eyes_underwater;
        if self.target != target || self.dimension != dimension || self.slot != slot {
            self.dimension = dimension;
            self.target = target;
            self.slot = slot;
            self.progress = 0.0;
            self.stage = 0;
            return true;
        }
        false
    }

    pub fn stop(&mut self) -> bool {
        let was_active = self.active || self.progress > 0.0;
        self.active = false;
        self.progress = 0.0;
        self.stage = 0;
        was_active
    }

    pub fn on_slot_changed(&mut self, slot: usize) -> bool {
        if self.active && self.slot != slot {
            self.slot = slot;
            self.progress = 0.0;
            self.stage = 0;
            return true;
        }
        false
    }

    pub fn tick(
        &mut self,
        block: Option<&BlockDef>,
        held_item: Option<&ItemDef>,
    ) -> MiningTickOutcome {
        if self.cooldown_ticks > 0 {
            self.cooldown_ticks -= 1;
            return MiningTickOutcome::Idle;
        }
        if !self.active {
            return MiningTickOutcome::Idle;
        }
        let Some(bdef) = block else {
            self.stop();
            return MiningTickOutcome::Changed;
        };
        if !bdef.solid || bdef.id == 0 {
            self.stop();
            return MiningTickOutcome::Changed;
        }

        let inc =
            calc_mining_progress_per_tick(bdef, held_item, self.on_ground, self.eyes_underwater);
        if inc <= 0.0 {
            return MiningTickOutcome::Idle;
        }

        let prev_stage = self.stage;
        let prev_prog = self.progress;
        self.progress = (self.progress + inc).min(1.0);
        self.stage = ((self.progress * 10.0).floor() as u8).min(9);

        if self.progress >= 1.0 {
            let can_harvest = can_harvest_block(bdef, held_item);
            let durability_cost = match held_item.map(|i| i.resolved_tool_kind()) {
                Some(ToolKind::Sword) => 2,
                Some(ToolKind::None) | None => 0,
                _ => 1,
            };
            let target = self.target;
            let dimension = self.dimension.clone();
            self.progress = 0.0;
            self.stage = 0;
            self.cooldown_ticks = BREAK_COOLDOWN_TICKS;
            return MiningTickOutcome::Completed {
                dimension,
                target,
                can_harvest,
                durability_cost,
            };
        }

        if self.stage != prev_stage || (self.progress - prev_prog).abs() > 0.02 {
            MiningTickOutcome::Changed
        } else {
            MiningTickOutcome::Idle
        }
    }
}
