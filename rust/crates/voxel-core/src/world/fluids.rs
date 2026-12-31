use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::Arc;

use voxel_schema::GameDataRegistry;

use crate::entities::SplitMix64;
use crate::{
    effective_light_at, light_opacity, world_to_chunk_and_local, BlockId, ChunkData, ChunkPos,
    DimensionId, WorldVoxelPos, CHUNK_SIZE_I32, MAX_LIGHT,
};

pub const WATER_SOURCE_LEVEL: u16 = 0;
pub const WATER_MAX_FLOW_LEVEL: u16 = 7;
pub const WATER_FALLING_LEVEL: u16 = 8;
pub const FLUID_TICK_INTERVAL: u64 = 5;
pub const MAX_FLUID_UPDATES_PER_TICK: usize = 64;
pub const RANDOM_TICK_SPEED: usize = 3;
/// Minecraft leaf support limit: leaves decay when no connected leaf path <= 6 reaches a log.
pub const LEAF_MAX_LOG_DISTANCE: u8 = 6;
/// Bit flag stored in `ChunkData::state_meta` for player-placed leaves (`persistent = true`).
pub const LEAF_PERSISTENT_BIT: u16 = 0x80;
const LEAF_DECAY_MIN_TICKS: u32 = 10; // 0.5s at 20 TPS
const LEAF_DECAY_SPREAD_TICKS: u32 = 70; // 0.5s .. 4.0s organic staggered decay
const MAX_LEAF_DECAYS_PER_TICK: usize = 8;
const MAX_CANOPY_ENQUEUE_NODES: usize = 256;

const HORIZ_4: [[i32; 2]; 4] = [[1, 0], [-1, 0], [0, 1], [0, -1]];
const NEIGHBORS_6: [[i32; 3]; 6] = [
    [1, 0, 0],
    [-1, 0, 0],
    [0, 1, 0],
    [0, -1, 0],
    [0, 0, 1],
    [0, 0, -1],
];

/// Encode a placement face normal into compact directional metadata (`0..=5`).
pub fn encode_face_normal_meta(normal: [i32; 3]) -> u16 {
    match normal {
        [0, 1, 0] => 0,
        [0, -1, 0] => 1,
        [1, 0, 0] => 2,
        [-1, 0, 0] => 3,
        [0, 0, 1] => 4,
        [0, 0, -1] => 5,
        _ => 0,
    }
}

#[inline]
pub fn read_voxel(
    chunks: &HashMap<ChunkPos, Arc<ChunkData>>,
    pos: WorldVoxelPos,
) -> Option<BlockId> {
    let (cp, lp) = world_to_chunk_and_local(pos);
    chunks
        .get(&cp)
        .map(|c| c.get(lp.x as usize, lp.y as usize, lp.z as usize))
}

#[inline]
pub fn read_water_level(
    chunks: &HashMap<ChunkPos, Arc<ChunkData>>,
    pos: WorldVoxelPos,
    water_id: BlockId,
) -> Option<u16> {
    let (cp, lp) = world_to_chunk_and_local(pos);
    let chunk = chunks.get(&cp)?;
    if chunk.get(lp.x as usize, lp.y as usize, lp.z as usize) != water_id {
        return None;
    }
    let idx = ChunkData::voxel_index(lp.x as usize, lp.y as usize, lp.z as usize) as u16;
    Some(chunk.state_meta(idx).unwrap_or(WATER_SOURCE_LEVEL) & 0x0F)
}

fn write_voxel_with_meta(
    chunks: &mut HashMap<ChunkPos, Arc<ChunkData>>,
    dirty_storage: &mut HashSet<ChunkPos>,
    pos: WorldVoxelPos,
    block_id: BlockId,
    meta: Option<u16>,
) -> bool {
    let (cp, lp) = world_to_chunk_and_local(pos);
    let Some(arc_chunk) = chunks.get_mut(&cp) else {
        return false;
    };
    let chunk = Arc::make_mut(arc_chunk);
    let old = chunk.get(lp.x as usize, lp.y as usize, lp.z as usize);
    let idx = ChunkData::voxel_index(lp.x as usize, lp.y as usize, lp.z as usize) as u16;
    let old_meta = chunk.state_meta(idx);
    if old == block_id && old_meta == meta {
        return false;
    }
    chunk.set(lp.x as usize, lp.y as usize, lp.z as usize, block_id);
    match meta {
        Some(v) => chunk.set_state_meta(idx, v),
        None => chunk.clear_state_meta(idx),
    }
    dirty_storage.insert(cp);
    true
}

/// Sample horizontal current force vector (`m/s`) using an arbitrary water-level lookup closure.
pub fn sample_water_flow_dir_with(
    pos: [f32; 3],
    read_level: impl Fn(WorldVoxelPos) -> Option<u16>,
) -> [f32; 3] {
    let wpos = WorldVoxelPos::new(
        pos[0].floor() as i32,
        pos[1].floor() as i32,
        pos[2].floor() as i32,
    );
    let Some(my_lvl) = read_level(wpos) else {
        return [0.0, 0.0, 0.0];
    };
    let my_eff = if my_lvl == WATER_FALLING_LEVEL {
        0i32
    } else {
        my_lvl as i32
    };
    let mut fx = 0.0f32;
    let mut fz = 0.0f32;
    for [dx, dz] in HORIZ_4 {
        let np = WorldVoxelPos::new(wpos.x + dx, wpos.y, wpos.z + dz);
        if let Some(nlvl) = read_level(np) {
            let n_eff = if nlvl == WATER_FALLING_LEVEL {
                0i32
            } else {
                nlvl as i32
            };
            let diff = n_eff - my_eff;
            if diff != 0 {
                fx += (dx * diff) as f32;
                fz += (dz * diff) as f32;
            }
        }
    }
    let len = (fx * fx + fz * fz).sqrt();
    if len > 1e-4 {
        let scale = 2.2 / len;
        [fx * scale, 0.0, fz * scale]
    } else {
        [0.0, 0.0, 0.0]
    }
}

/// Sample horizontal current force vector (`m/s`) at `pos` inside flowing water.
pub fn sample_water_flow_dir(
    chunks: &HashMap<ChunkPos, Arc<ChunkData>>,
    pos: [f32; 3],
    registry: &GameDataRegistry,
) -> [f32; 3] {
    let Some(water_id) = registry.block_id("water") else {
        return [0.0, 0.0, 0.0];
    };
    sample_water_flow_dir_with(pos, |wp| read_water_level(chunks, wp, water_id))
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct FluidChange {
    pub pos: WorldVoxelPos,
    pub block_id: BlockId,
    pub meta: Option<u16>,
    pub block_changed: bool,
}

#[derive(Debug, Default)]
pub struct FluidScheduler {
    queue: VecDeque<WorldVoxelPos>,
    queued: HashSet<WorldVoxelPos>,
}

impl FluidScheduler {
    pub fn enqueue(&mut self, pos: WorldVoxelPos) {
        if self.queued.insert(pos) {
            self.queue.push_back(pos);
        }
    }

    pub fn enqueue_around(&mut self, pos: WorldVoxelPos) {
        self.enqueue(pos);
        for [dx, dy, dz] in NEIGHBORS_6 {
            self.enqueue(WorldVoxelPos::new(pos.x + dx, pos.y + dy, pos.z + dz));
        }
    }

    pub fn is_empty(&self) -> bool {
        self.queue.is_empty()
    }

    /// Process one wave (up to `MAX_FLUID_UPDATES_PER_TICK`) of queued water cells.
    /// Returns changed fluid cells for network, metadata, and lighting sync.
    pub fn tick(
        &mut self,
        chunks: &mut HashMap<ChunkPos, Arc<ChunkData>>,
        dirty_storage: &mut HashSet<ChunkPos>,
        registry: &GameDataRegistry,
    ) -> Vec<FluidChange> {
        let Some(water_id) = registry.block_id("water") else {
            self.queue.clear();
            self.queued.clear();
            return Vec::new();
        };
        let mut changes = Vec::new();
        let wave_budget = self.queue.len().min(MAX_FLUID_UPDATES_PER_TICK);
        let mut processed = 0usize;

        while processed < wave_budget {
            let Some(pos) = self.queue.pop_front() else {
                break;
            };
            self.queued.remove(&pos);
            processed += 1;

            let Some(cur_lvl) = read_water_level(chunks, pos, water_id) else {
                continue;
            };
            let mut active_lvl = cur_lvl;

            // 1. Validate non-source flowing water against feeders (or form infinite source).
            if cur_lvl > WATER_SOURCE_LEVEL {
                let above_water = read_water_level(
                    chunks,
                    WorldVoxelPos::new(pos.x, pos.y + 1, pos.z),
                    water_id,
                )
                .is_some();
                let target = if above_water {
                    Some(WATER_FALLING_LEVEL)
                } else {
                    let mut min_h = u16::MAX;
                    let mut horiz_sources = 0u8;
                    for [dx, dz] in HORIZ_4 {
                        if let Some(nlvl) = read_water_level(
                            chunks,
                            WorldVoxelPos::new(pos.x + dx, pos.y, pos.z + dz),
                            water_id,
                        ) {
                            if nlvl == WATER_SOURCE_LEVEL {
                                horiz_sources += 1;
                            }
                            let eff = if nlvl == WATER_FALLING_LEVEL { 0 } else { nlvl };
                            min_h = min_h.min(eff);
                        }
                    }
                    let below_id = read_voxel(chunks, WorldVoxelPos::new(pos.x, pos.y - 1, pos.z))
                        .unwrap_or(0);
                    let below_supports_source =
                        below_id == water_id || registry.block(below_id).is_some_and(|b| b.solid);
                    if horiz_sources >= 2 && below_supports_source {
                        Some(WATER_SOURCE_LEVEL)
                    } else if min_h < WATER_MAX_FLOW_LEVEL {
                        Some(min_h + 1)
                    } else {
                        None
                    }
                };

                match target {
                    None => {
                        if write_voxel_with_meta(chunks, dirty_storage, pos, 0, None) {
                            changes.push(FluidChange {
                                pos,
                                block_id: 0,
                                meta: None,
                                block_changed: true,
                            });
                            self.enqueue_around(pos);
                        }
                        continue;
                    }
                    Some(new_lvl) if new_lvl != cur_lvl => {
                        let meta = if new_lvl == WATER_SOURCE_LEVEL {
                            None
                        } else {
                            Some(new_lvl)
                        };
                        if write_voxel_with_meta(chunks, dirty_storage, pos, water_id, meta) {
                            changes.push(FluidChange {
                                pos,
                                block_id: water_id,
                                meta,
                                block_changed: false,
                            });
                        }
                        self.enqueue_around(pos);
                        active_lvl = new_lvl;
                    }
                    _ => {}
                }
            }

            // 2. Flow straight down into air.
            let below_pos = WorldVoxelPos::new(pos.x, pos.y - 1, pos.z);
            let below_id = read_voxel(chunks, below_pos);
            let below_is_solid = below_id
                .and_then(|id| registry.block(id))
                .is_some_and(|b| b.solid);
            if below_id == Some(0) {
                if write_voxel_with_meta(
                    chunks,
                    dirty_storage,
                    below_pos,
                    water_id,
                    Some(WATER_FALLING_LEVEL),
                ) {
                    changes.push(FluidChange {
                        pos: below_pos,
                        block_id: water_id,
                        meta: Some(WATER_FALLING_LEVEL),
                        block_changed: true,
                    });
                    self.enqueue_around(below_pos);
                }
                if active_lvl != WATER_SOURCE_LEVEL {
                    continue;
                }
            }

            // 3. Flow horizontally (from sources, or any water resting on solid ground).
            if active_lvl == WATER_SOURCE_LEVEL || below_is_solid {
                let next_lvl = if active_lvl == WATER_FALLING_LEVEL {
                    1
                } else {
                    active_lvl + 1
                };
                if next_lvl <= WATER_MAX_FLOW_LEVEL {
                    for [dx, dz] in HORIZ_4 {
                        let np = WorldVoxelPos::new(pos.x + dx, pos.y, pos.z + dz);
                        let nid = read_voxel(chunks, np);
                        if nid == Some(0) {
                            if write_voxel_with_meta(
                                chunks,
                                dirty_storage,
                                np,
                                water_id,
                                Some(next_lvl),
                            ) {
                                changes.push(FluidChange {
                                    pos: np,
                                    block_id: water_id,
                                    meta: Some(next_lvl),
                                    block_changed: true,
                                });
                                self.enqueue_around(np);
                            }
                        } else if let Some(nlvl) = read_water_level(chunks, np, water_id) {
                            if nlvl != WATER_SOURCE_LEVEL && nlvl > next_lvl {
                                if write_voxel_with_meta(
                                    chunks,
                                    dirty_storage,
                                    np,
                                    water_id,
                                    Some(next_lvl),
                                ) {
                                    changes.push(FluidChange {
                                        pos: np,
                                        block_id: water_id,
                                        meta: Some(next_lvl),
                                        block_changed: false,
                                    });
                                }
                                self.enqueue_around(np);
                            }
                        }
                    }
                }
            }
        }

        changes
    }
}

#[derive(Debug, Clone)]
pub struct FallingBlockEntity {
    pub id: u32,
    pub dimension: DimensionId,
    pub block_key: String,
    pub block_id: BlockId,
    pub pos: [f32; 3],
    pub vel_y: f32,
    pub age_ticks: u16,
}

#[derive(Debug, Default)]
pub struct FallingBlockTickResult {
    pub placed: Vec<(WorldVoxelPos, BlockId)>,
    pub dropped: Vec<([f32; 3], String)>,
    pub changed: bool,
}

pub struct FallingBlockManager {
    pub entities: Vec<FallingBlockEntity>,
    next_id: u32,
}

impl Default for FallingBlockManager {
    fn default() -> Self {
        Self {
            entities: Vec::new(),
            next_id: 1,
        }
    }
}

impl FallingBlockManager {
    /// Scan upward from `start_pos` converting unsupported `gravity_fall` blocks (e.g., sand) into falling entities.
    pub fn trigger_column(
        &mut self,
        dim: &DimensionId,
        start_pos: WorldVoxelPos,
        chunks: &mut HashMap<ChunkPos, Arc<ChunkData>>,
        dirty_storage: &mut HashSet<ChunkPos>,
        registry: &GameDataRegistry,
    ) -> Vec<(WorldVoxelPos, BlockId)> {
        let mut removed = Vec::new();
        for dy in 0..32 {
            let pos = WorldVoxelPos::new(start_pos.x, start_pos.y + dy, start_pos.z);
            let Some(bid) = read_voxel(chunks, pos) else {
                break;
            };
            let Some(bdef) = registry.block(bid) else {
                break;
            };
            if !bdef.gravity_fall {
                break;
            }
            let below_pos = WorldVoxelPos::new(pos.x, pos.y - 1, pos.z);
            let below_solid = read_voxel(chunks, below_pos)
                .and_then(|id| registry.block(id))
                .is_some_and(|b| b.solid);
            if below_solid {
                break;
            }
            if write_voxel_with_meta(chunks, dirty_storage, pos, 0, None) {
                removed.push((pos, 0));
                let id = self.next_id;
                self.next_id = self.next_id.wrapping_add(1).max(1);
                self.entities.push(FallingBlockEntity {
                    id,
                    dimension: dim.clone(),
                    block_key: bdef.key.clone(),
                    block_id: bid,
                    pos: [pos.x as f32 + 0.5, pos.y as f32, pos.z as f32 + 0.5],
                    vel_y: 0.0,
                    age_ticks: 0,
                });
            }
        }
        removed
    }

    pub fn tick(
        &mut self,
        dt: f32,
        dim: &DimensionId,
        chunks: &mut HashMap<ChunkPos, Arc<ChunkData>>,
        dirty_storage: &mut HashSet<ChunkPos>,
        registry: &GameDataRegistry,
    ) -> FallingBlockTickResult {
        let mut res = FallingBlockTickResult::default();
        if self.entities.is_empty() {
            return res;
        }
        let mut i = 0;
        while i < self.entities.len() {
            if &self.entities[i].dimension != dim {
                i += 1;
                continue;
            }
            self.entities[i].age_ticks = self.entities[i].age_ticks.saturating_add(1);
            let prev_y = self.entities[i].pos[1];
            self.entities[i].vel_y = ((self.entities[i].vel_y - 16.0 * dt) * 0.98).max(-24.0);
            self.entities[i].pos[1] += self.entities[i].vel_y * dt;
            res.changed = true;

            if self.entities[i].pos[1] < -64.0 || self.entities[i].age_ticks > 600 {
                self.entities.remove(i);
                continue;
            }

            let fx = self.entities[i].pos[0].floor() as i32;
            let fz = self.entities[i].pos[2].floor() as i32;
            let top_check = (prev_y - 0.05).floor() as i32;
            let bot_check = (self.entities[i].pos[1] - 0.05).floor() as i32;
            let mut hit_floor_y: Option<i32> = None;
            for cy in (bot_check..=top_check).rev() {
                if read_voxel(chunks, WorldVoxelPos::new(fx, cy, fz))
                    .and_then(|id| registry.block(id))
                    .is_some_and(|b| b.solid)
                {
                    hit_floor_y = Some(cy);
                    break;
                }
            }
            if let Some(fy) = hit_floor_y {
                let ent = self.entities.remove(i);
                let land_pos = WorldVoxelPos::new(fx, fy + 1, fz);
                let existing = read_voxel(chunks, land_pos).unwrap_or(0);
                let can_replace = existing == 0
                    || registry
                        .block(existing)
                        .is_some_and(|b| b.replaceable && !b.solid);
                if can_replace
                    && write_voxel_with_meta(chunks, dirty_storage, land_pos, ent.block_id, None)
                {
                    res.placed.push((land_pos, ent.block_id));
                } else {
                    let drop_key = registry
                        .block(ent.block_id)
                        .and_then(|b| b.drop_item.clone())
                        .unwrap_or(ent.block_key);
                    res.dropped.push((
                        [fx as f32 + 0.5, (fy + 1) as f32 + 0.35, fz as f32 + 0.5],
                        drop_key,
                    ));
                }
                continue;
            }
            i += 1;
        }
        res
    }
}

#[derive(Debug, Default)]
pub struct RandomTickResult {
    pub changes: Vec<(WorldVoxelPos, BlockId)>,
    pub drops: Vec<([f32; 3], String)>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum LeafSupport {
    Supported,
    Unsupported,
    DeferredUnloaded,
}

#[inline]
pub fn is_leaf_block(id: BlockId, registry: &GameDataRegistry) -> bool {
    id != 0
        && registry.block(id).is_some_and(|b| {
            b.key == "oak_leaves" || b.key.ends_with(":oak_leaves") || b.key.ends_with("_leaves")
        })
}

#[inline]
pub fn is_log_block(id: BlockId, registry: &GameDataRegistry) -> bool {
    id != 0
        && registry.block(id).is_some_and(|b| {
            b.key == "oak_log" || b.key.ends_with(":oak_log") || b.key.ends_with("_log")
        })
}

#[inline]
pub fn is_leaf_persistent(chunks: &HashMap<ChunkPos, Arc<ChunkData>>, pos: WorldVoxelPos) -> bool {
    let (cp, lp) = world_to_chunk_and_local(pos);
    let Some(chunk) = chunks.get(&cp) else {
        return false;
    };
    let idx = ChunkData::voxel_index(lp.x as usize, lp.y as usize, lp.z as usize) as u16;
    (chunk.state_meta(idx).unwrap_or(0) & LEAF_PERSISTENT_BIT) != 0
}

/// Minecraft-faithful 6-connected leaf support check:
/// Traverses ONLY connected leaf blocks up to `LEAF_MAX_LOG_DISTANCE` (6 steps).
/// - Returns `Supported` iff a connected leaf path of length <= 6 reaches any log block
///   (never jumps across air to nearby cabin walls or unrelated trees).
/// - Returns `DeferredUnloaded` iff no log was found and an adjacent step from a reached leaf
///   crossed into an unloaded chunk (protecting cross-chunk canopies without false deferral
///   from empty unloaded sky chunks).
pub fn leaf_support_state(
    chunks: &HashMap<ChunkPos, Arc<ChunkData>>,
    origin: WorldVoxelPos,
    registry: &GameDataRegistry,
) -> LeafSupport {
    let mut visited: HashSet<WorldVoxelPos> = HashSet::with_capacity(64);
    let mut queue: VecDeque<(WorldVoxelPos, u8)> = VecDeque::with_capacity(64);
    visited.insert(origin);
    queue.push_back((origin, 0));
    let mut touched_unloaded = false;

    while let Some((cur, dist)) = queue.pop_front() {
        for [dx, dy, dz] in NEIGHBORS_6 {
            let npos = WorldVoxelPos::new(cur.x + dx, cur.y + dy, cur.z + dz);
            match read_voxel(chunks, npos) {
                None => {
                    touched_unloaded = true;
                }
                Some(nid) if is_log_block(nid, registry) => {
                    return LeafSupport::Supported;
                }
                Some(nid)
                    if is_leaf_block(nid, registry)
                        && dist + 1 < LEAF_MAX_LOG_DISTANCE
                        && visited.insert(npos) =>
                {
                    queue.push_back((npos, dist + 1));
                }
                Some(_) => {}
            }
        }
    }

    if touched_unloaded {
        LeafSupport::DeferredUnloaded
    } else {
        LeafSupport::Unsupported
    }
}

fn roll_leaf_decay_drop(
    pos: WorldVoxelPos,
    rng: &mut SplitMix64,
    drops: &mut Vec<([f32; 3], String)>,
) {
    let roll = rng.next_u64() % 100;
    if roll < 5 {
        drops.push((
            [pos.x as f32 + 0.5, pos.y as f32 + 0.35, pos.z as f32 + 0.5],
            "apple".to_string(),
        ));
    } else if roll < 8 {
        drops.push((
            [pos.x as f32 + 0.5, pos.y as f32 + 0.35, pos.z as f32 + 0.5],
            "stick".to_string(),
        ));
    }
}

/// Schedules responsive, organically staggered decay for connected tree leaves
/// immediately when a supporting log (or bridging leaf) is broken.
#[derive(Debug, Default)]
pub struct LeafDecayScheduler {
    pending: HashMap<WorldVoxelPos, u32>,
}

impl LeafDecayScheduler {
    pub fn pending_count(&self) -> usize {
        self.pending.len()
    }

    pub fn enqueue_around_broken_block(
        &mut self,
        broken_pos: WorldVoxelPos,
        chunks: &HashMap<ChunkPos, Arc<ChunkData>>,
        registry: &GameDataRegistry,
        rng: &mut SplitMix64,
    ) {
        let mut visited: HashSet<WorldVoxelPos> = HashSet::new();
        let mut queue: VecDeque<WorldVoxelPos> = VecDeque::new();
        let mut candidates: Vec<WorldVoxelPos> = Vec::new();

        for [dx, dy, dz] in NEIGHBORS_6 {
            let npos = WorldVoxelPos::new(broken_pos.x + dx, broken_pos.y + dy, broken_pos.z + dz);
            if read_voxel(chunks, npos).is_some_and(|id| is_leaf_block(id, registry))
                && visited.insert(npos)
            {
                queue.push_back(npos);
            }
        }
        if queue.is_empty() {
            return;
        }

        while let Some(cur) = queue.pop_front() {
            candidates.push(cur);
            if candidates.len() >= MAX_CANOPY_ENQUEUE_NODES {
                break;
            }
            for [dx, dy, dz] in NEIGHBORS_6 {
                let npos = WorldVoxelPos::new(cur.x + dx, cur.y + dy, cur.z + dz);
                let dist = (npos.x - broken_pos.x).abs()
                    + (npos.y - broken_pos.y).abs()
                    + (npos.z - broken_pos.z).abs();
                if dist <= 8
                    && read_voxel(chunks, npos).is_some_and(|id| is_leaf_block(id, registry))
                    && visited.insert(npos)
                {
                    queue.push_back(npos);
                }
            }
        }

        for leaf_pos in candidates {
            if self.pending.contains_key(&leaf_pos) || is_leaf_persistent(chunks, leaf_pos) {
                continue;
            }
            if leaf_support_state(chunks, leaf_pos, registry) == LeafSupport::Unsupported {
                let delay = LEAF_DECAY_MIN_TICKS
                    + (rng.next_u64() % u64::from(LEAF_DECAY_SPREAD_TICKS)) as u32;
                self.pending.insert(leaf_pos, delay);
            }
        }
    }

    pub fn tick(
        &mut self,
        chunks: &mut HashMap<ChunkPos, Arc<ChunkData>>,
        dirty_storage: &mut HashSet<ChunkPos>,
        rng: &mut SplitMix64,
        registry: &GameDataRegistry,
    ) -> RandomTickResult {
        let mut res = RandomTickResult::default();
        if self.pending.is_empty() {
            return res;
        }

        let mut due: Vec<WorldVoxelPos> = Vec::new();
        for (&pos, rem) in self.pending.iter_mut() {
            if *rem <= 1 {
                *rem = 0;
                due.push(pos);
            } else {
                *rem -= 1;
            }
        }
        due.sort_unstable_by_key(|p| (p.x, p.y, p.z));

        let mut decayed = 0usize;
        for pos in due {
            if decayed >= MAX_LEAF_DECAYS_PER_TICK {
                break;
            }
            self.pending.remove(&pos);
            let still_leaf = read_voxel(chunks, pos).is_some_and(|id| is_leaf_block(id, registry));
            if !still_leaf || is_leaf_persistent(chunks, pos) {
                continue;
            }
            if leaf_support_state(chunks, pos, registry) == LeafSupport::Unsupported
                && write_voxel_with_meta(chunks, dirty_storage, pos, 0, None)
            {
                res.changes.push((pos, 0));
                roll_leaf_decay_drop(pos, rng, &mut res.drops);
                decayed += 1;
            }
        }
        res
    }
}

/// Run Minecraft-style random ticks (`RANDOM_TICK_SPEED = 3` per nearby chunk):
/// - Grass spreads to exposed dirt at light >= 9, decays to dirt under opaque cover.
/// - Unsupported non-persistent oak_leaves (> 6 connected leaf steps from any log) decay with rare apple/stick drops.
#[allow(clippy::too_many_arguments)]
pub fn run_random_ticks(
    chunks: &mut HashMap<ChunkPos, Arc<ChunkData>>,
    dirty_storage: &mut HashSet<ChunkPos>,
    player_chunk: ChunkPos,
    daylight_factor: f32,
    rng: &mut SplitMix64,
    registry: &GameDataRegistry,
    ticks_per_chunk: usize,
) -> RandomTickResult {
    let mut res = RandomTickResult::default();
    let grass_id = registry.block_id("grass");
    let dirt_id = registry.block_id("dirt");
    let leaves_id = registry.block_id("oak_leaves");

    let mut nearby: Vec<ChunkPos> = chunks
        .keys()
        .copied()
        .filter(|cp| {
            (cp.x - player_chunk.x).abs() <= 2
                && (cp.y - player_chunk.y).abs() <= 2
                && (cp.z - player_chunk.z).abs() <= 2
        })
        .collect();
    nearby.sort_unstable_by_key(|cp| (cp.x, cp.y, cp.z));

    let mut pending_writes: Vec<(WorldVoxelPos, BlockId)> = Vec::new();
    for cp in nearby {
        let Some(chunk) = chunks.get(&cp) else {
            continue;
        };
        if let Some(ids) = chunk.palette_ids() {
            let relevant = ids.iter().any(|&id| {
                Some(id) == grass_id || Some(id) == leaves_id || is_leaf_block(id, registry)
            });
            if !relevant {
                continue;
            }
        }
        let base_x = cp.x * CHUNK_SIZE_I32;
        let base_y = cp.y * CHUNK_SIZE_I32;
        let base_z = cp.z * CHUNK_SIZE_I32;
        for _ in 0..ticks_per_chunk {
            let r = rng.next_u64();
            let lx = (r & 0xF) as usize;
            let ly = ((r >> 4) & 0xF) as usize;
            let lz = ((r >> 8) & 0xF) as usize;
            let bid = chunk.get(lx, ly, lz);
            if bid == 0 {
                continue;
            }
            let wpos =
                WorldVoxelPos::new(base_x + lx as i32, base_y + ly as i32, base_z + lz as i32);

            if Some(bid) == grass_id {
                let Some(d_id) = dirt_id else {
                    continue;
                };
                let above = WorldVoxelPos::new(wpos.x, wpos.y + 1, wpos.z);
                let Some(above_id) = read_voxel(chunks, above) else {
                    continue;
                };
                let above_op = light_opacity(above_id, registry);
                if above_op >= MAX_LIGHT {
                    pending_writes.push((wpos, d_id));
                } else if effective_light_at(chunks, above, daylight_factor) >= 9 {
                    // Match MC Java: 4 spread attempts per grass random tick.
                    for _ in 0..4 {
                        let dx = rng.range_i32(-1, 1);
                        let dy = rng.range_i32(-1, 1);
                        let dz = rng.range_i32(-1, 1);
                        let target = WorldVoxelPos::new(wpos.x + dx, wpos.y + dy, wpos.z + dz);
                        if read_voxel(chunks, target) == Some(d_id) {
                            let t_above = WorldVoxelPos::new(target.x, target.y + 1, target.z);
                            let Some(ta_id) = read_voxel(chunks, t_above) else {
                                continue;
                            };
                            if light_opacity(ta_id, registry) < MAX_LIGHT
                                && effective_light_at(chunks, t_above, daylight_factor) >= 4
                            {
                                pending_writes.push((target, bid));
                                break;
                            }
                        }
                    }
                }
            } else if is_leaf_block(bid, registry)
                && !is_leaf_persistent(chunks, wpos)
                && leaf_support_state(chunks, wpos, registry) == LeafSupport::Unsupported
            {
                pending_writes.push((wpos, 0));
                roll_leaf_decay_drop(wpos, rng, &mut res.drops);
            }
        }
    }

    for (pos, new_id) in pending_writes {
        if write_voxel_with_meta(chunks, dirty_storage, pos, new_id, None) {
            res.changes.push((pos, new_id));
        }
    }
    res
}
