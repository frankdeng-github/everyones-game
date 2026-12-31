use voxel_schema::{DroppedItemSaveState, GameDataRegistry, ItemStack};

use crate::physics::phys::{depenetrate_aabb, sweep_aabb, Aabb};
use crate::protocol::packets::DroppedItemSnapshot;
use crate::sim::entities::SplitMix64;
use crate::DimensionId;

pub const ITEM_ENTITY_SIZE: f32 = 0.25;
pub const ITEM_GRAVITY: f32 = 16.0; // 0.04 b/t^2 * 400
pub const ITEM_VERTICAL_DRAG: f32 = 0.98;
pub const ITEM_GROUND_FRICTION: f32 = 0.588; // 0.6 * 0.98
pub const ITEM_AIR_DRAG: f32 = 0.98;
pub const ITEM_DESPAWN_TICKS: u32 = 6000; // 5 minutes at 20 TPS
pub const ITEM_PICKUP_DELAY_BREAK: u16 = 10; // 0.5 s
pub const ITEM_PICKUP_DELAY_TOSS: u16 = 40; // 2.0 s
pub const ITEM_MAGNET_RADIUS: f32 = 1.65;
pub const ITEM_PICKUP_RADIUS: f32 = 0.78;
pub const ITEM_MERGE_RADIUS: f32 = 1.25;
pub const MAX_DROPPED_ITEMS: usize = 256;

#[derive(Debug, Clone)]
pub struct DroppedItemEntity {
    pub id: u32,
    pub dimension: DimensionId,
    pub pos: [f32; 3],
    pub vel: [f32; 3],
    pub stack: ItemStack,
    pub age_ticks: u32,
    pub pickup_delay_ticks: u16,
    pub on_ground: bool,
}

pub struct DroppedItemTickResult {
    pub picked_up: Vec<ItemStack>,
    pub changed: bool,
}

pub struct DroppedItemManager {
    pub items: Vec<DroppedItemEntity>,
    next_id: u32,
    rng: SplitMix64,
}

impl DroppedItemManager {
    pub fn new(seed: u64) -> Self {
        Self {
            items: Vec::new(),
            next_id: 1,
            rng: SplitMix64::new(seed ^ 0x6a09_e667_f3bc_c908),
        }
    }

    pub fn spawn_drop(
        &mut self,
        dimension: DimensionId,
        pos: [f32; 3],
        stack: ItemStack,
        pickup_delay_ticks: u16,
    ) -> Option<u32> {
        if stack.count == 0 {
            return None;
        }
        let vx = self.rng.range_f32(-1.4, 1.4);
        let vy = self.rng.range_f32(2.6, 3.8);
        let vz = self.rng.range_f32(-1.4, 1.4);
        self.spawn_with_velocity(dimension, pos, [vx, vy, vz], stack, pickup_delay_ticks)
    }

    pub fn spawn_player_toss(
        &mut self,
        dimension: DimensionId,
        pos: [f32; 3],
        dir: [f32; 3],
        stack: ItemStack,
    ) -> Option<u32> {
        if stack.count == 0 {
            return None;
        }
        let len = (dir[0] * dir[0] + dir[1] * dir[1] + dir[2] * dir[2]).sqrt();
        let ndir = if len > 1e-4 {
            [dir[0] / len, dir[1] / len, dir[2] / len]
        } else {
            [0.0, 0.2, -1.0]
        };
        let vel = [
            ndir[0] * 5.2 + self.rng.range_f32(-0.3, 0.3),
            (ndir[1] * 4.0 + 2.2).clamp(1.2, 5.5),
            ndir[2] * 5.2 + self.rng.range_f32(-0.3, 0.3),
        ];
        self.spawn_with_velocity(dimension, pos, vel, stack, ITEM_PICKUP_DELAY_TOSS)
    }

    pub fn spawn_with_velocity(
        &mut self,
        dimension: DimensionId,
        pos: [f32; 3],
        vel: [f32; 3],
        stack: ItemStack,
        pickup_delay_ticks: u16,
    ) -> Option<u32> {
        if stack.count == 0 {
            return None;
        }
        if self.items.len() >= MAX_DROPPED_ITEMS {
            self.items.remove(0);
        }
        let id = self.next_id;
        self.next_id = self.next_id.saturating_add(1).max(1);
        self.items.push(DroppedItemEntity {
            id,
            dimension,
            pos,
            vel,
            stack,
            age_ticks: 0,
            pickup_delay_ticks,
            on_ground: false,
        });
        Some(id)
    }

    pub fn load_from_save(&mut self, saved: &[DroppedItemSaveState]) {
        self.items.clear();
        let mut max_id = 0u32;
        for s in saved {
            if s.stack.count == 0 {
                continue;
            }
            max_id = max_id.max(s.id);
            self.items.push(DroppedItemEntity {
                id: s.id,
                dimension: DimensionId(s.dimension.clone()),
                pos: s.position,
                vel: s.velocity,
                stack: s.stack.clone(),
                age_ticks: s.age_ticks,
                pickup_delay_ticks: s.pickup_delay_ticks,
                on_ground: false,
            });
        }
        self.next_id = max_id.saturating_add(1).max(1);
    }

    pub fn to_save_states(&self) -> Vec<DroppedItemSaveState> {
        self.items
            .iter()
            .filter(|i| i.stack.count > 0)
            .map(|i| DroppedItemSaveState {
                id: i.id,
                dimension: i.dimension.resource_id().clone(),
                position: i.pos,
                velocity: i.vel,
                stack: i.stack.clone(),
                age_ticks: i.age_ticks,
                pickup_delay_ticks: i.pickup_delay_ticks,
            })
            .collect()
    }

    pub fn snapshots(
        &self,
        registry: &GameDataRegistry,
        active_dim: &DimensionId,
    ) -> Vec<DroppedItemSnapshot> {
        self.items
            .iter()
            .filter(|i| &i.dimension == active_dim && i.stack.count > 0)
            .map(|i| {
                let short_key = i.stack.item.short_key().to_string();
                let place_block = registry
                    .item_by_id(i.stack.item.as_str())
                    .and_then(|d| d.place_block.clone());
                DroppedItemSnapshot {
                    id: i.id,
                    item_key: short_key,
                    place_block,
                    count: i.stack.count,
                    x: i.pos[0],
                    y: i.pos[1],
                    z: i.pos[2],
                    age_ticks: i.age_ticks,
                }
            })
            .collect()
    }

    #[allow(clippy::too_many_arguments)]
    pub fn tick<FSolid, FWater, FFlow>(
        &mut self,
        dt: f32,
        tick_count: u64,
        active_dim: &DimensionId,
        player_pos: [f32; 3],
        registry: &GameDataRegistry,
        mut is_solid: FSolid,
        mut is_water: FWater,
        mut water_flow: FFlow,
    ) -> DroppedItemTickResult
    where
        FSolid: FnMut(i32, i32, i32) -> bool,
        FWater: FnMut(i32, i32, i32) -> bool,
        FFlow: FnMut(f32, f32, f32) -> [f32; 3],
    {
        let mut result = DroppedItemTickResult {
            picked_up: Vec::new(),
            changed: false,
        };
        if self.items.is_empty() {
            return result;
        }

        let dt_c = dt.clamp(0.01, 0.1);
        let ticks = 20.0 * dt_c;
        let v_drag = ITEM_VERTICAL_DRAG.powf(ticks);
        let g_fric = ITEM_GROUND_FRICTION.powf(ticks);
        let a_drag = ITEM_AIR_DRAG.powf(ticks);
        let player_center = [player_pos[0], player_pos[1] + 0.85, player_pos[2]];

        let mut i = 0;
        while i < self.items.len() {
            let item = &mut self.items[i];
            item.age_ticks = item.age_ticks.saturating_add(1);
            if item.pickup_delay_ticks > 0 {
                item.pickup_delay_ticks -= 1;
            }
            if item.age_ticks >= ITEM_DESPAWN_TICKS || item.pos[1] < -64.0 {
                self.items.swap_remove(i);
                result.changed = true;
                continue;
            }

            if &item.dimension != active_dim {
                i += 1;
                continue;
            }

            let in_water = is_water(
                item.pos[0].floor() as i32,
                (item.pos[1] + 0.12).floor() as i32,
                item.pos[2].floor() as i32,
            );
            if in_water {
                item.vel[1] = (item.vel[1] + 4.5 * dt_c).min(1.6);
                let flow = water_flow(item.pos[0], item.pos[1] + 0.12, item.pos[2]);
                item.vel[0] = item.vel[0] * 0.88 + flow[0] * dt_c * 4.0;
                item.vel[2] = item.vel[2] * 0.88 + flow[2] * dt_c * 4.0;
            } else {
                item.vel[1] = (item.vel[1] - ITEM_GRAVITY * dt_c) * v_drag;
                let h_drag = if item.on_ground { g_fric } else { a_drag };
                item.vel[0] *= h_drag;
                item.vel[2] *= h_drag;
            }

            // Magnetic attraction toward player once pickup delay expires.
            let mut picked = false;
            if item.pickup_delay_ticks == 0 {
                let dx = player_center[0] - item.pos[0];
                let dy = player_center[1] - (item.pos[1] + 0.12);
                let dz = player_center[2] - item.pos[2];
                let dist_sq = dx * dx + dy * dy + dz * dz;
                if dist_sq <= ITEM_PICKUP_RADIUS * ITEM_PICKUP_RADIUS {
                    picked = true;
                } else if dist_sq <= ITEM_MAGNET_RADIUS * ITEM_MAGNET_RADIUS && dist_sq > 1e-6 {
                    let dist = dist_sq.sqrt();
                    let pull = 8.5;
                    item.vel[0] = (dx / dist) * pull;
                    item.vel[1] = (dy / dist) * pull;
                    item.vel[2] = (dz / dist) * pull;
                }
            }

            if picked {
                let removed = self.items.swap_remove(i);
                result.picked_up.push(removed.stack);
                result.changed = true;
                continue;
            }

            let prev_pos = item.pos;
            let aabb = Aabb::from_foot_center(
                item.pos[0],
                item.pos[1],
                item.pos[2],
                ITEM_ENTITY_SIZE,
                ITEM_ENTITY_SIZE,
            );
            let start = depenetrate_aabb(aabb, &mut is_solid);
            let sweep = sweep_aabb(
                start,
                [item.vel[0] * dt_c, item.vel[1] * dt_c, item.vel[2] * dt_c],
                &mut is_solid,
            );
            let half = ITEM_ENTITY_SIZE * 0.5;
            item.pos = [sweep.min[0] + half, sweep.min[1], sweep.min[2] + half];
            item.on_ground = sweep.on_ground;
            if sweep.collided_x {
                item.vel[0] = 0.0;
            }
            if sweep.collided_y {
                item.vel[1] = 0.0;
            }
            if sweep.collided_z {
                item.vel[2] = 0.0;
            }

            let moved_sq = (item.pos[0] - prev_pos[0]).powi(2)
                + (item.pos[1] - prev_pos[1]).powi(2)
                + (item.pos[2] - prev_pos[2]).powi(2);
            if moved_sq > 1e-6 {
                result.changed = true;
            }

            i += 1;
        }

        // Stack merging every 5 ticks for nearby compatible stacks.
        if tick_count.is_multiple_of(5) && self.items.len() >= 2 {
            let merge_sq = ITEM_MERGE_RADIUS * ITEM_MERGE_RADIUS;
            let mut idx_a = 0;
            while idx_a < self.items.len() {
                let max_stack = registry
                    .item_by_id(self.items[idx_a].stack.item.as_str())
                    .map(|d| d.max_stack)
                    .unwrap_or(64);
                if self.items[idx_a].stack.count >= max_stack {
                    idx_a += 1;
                    continue;
                }
                let mut idx_b = idx_a + 1;
                while idx_b < self.items.len() {
                    let same_dim = self.items[idx_a].dimension == self.items[idx_b].dimension;
                    let can_stack = self.items[idx_a]
                        .stack
                        .can_stack_with(&self.items[idx_b].stack);
                    if same_dim && can_stack {
                        let dx = self.items[idx_a].pos[0] - self.items[idx_b].pos[0];
                        let dy = self.items[idx_a].pos[1] - self.items[idx_b].pos[1];
                        let dz = self.items[idx_a].pos[2] - self.items[idx_b].pos[2];
                        if dx * dx + dy * dy + dz * dz <= merge_sq {
                            let room = max_stack.saturating_sub(self.items[idx_a].stack.count);
                            let transfer = room.min(self.items[idx_b].stack.count);
                            if transfer > 0 {
                                self.items[idx_a].stack.count += transfer;
                                self.items[idx_b].stack.count -= transfer;
                                self.items[idx_a].age_ticks =
                                    self.items[idx_a].age_ticks.min(self.items[idx_b].age_ticks);
                                self.items[idx_a].pickup_delay_ticks = self.items[idx_a]
                                    .pickup_delay_ticks
                                    .max(self.items[idx_b].pickup_delay_ticks);
                                result.changed = true;
                                if self.items[idx_b].stack.count == 0 {
                                    self.items.swap_remove(idx_b);
                                    continue;
                                }
                            }
                        }
                    }
                    idx_b += 1;
                }
                idx_a += 1;
            }
        }

        result
    }
}
