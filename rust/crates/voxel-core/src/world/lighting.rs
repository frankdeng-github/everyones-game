use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::Arc;

use voxel_schema::GameDataRegistry;

use crate::{
    world_to_chunk_and_local, BlockId, ChunkData, ChunkLight, ChunkPos, WorldVoxelPos, CHUNK_SIZE,
    CHUNK_SIZE_I32, CHUNK_VOLUME,
};

pub const MAX_LIGHT: u8 = 15;
pub const DAY_LENGTH_TICKS: u64 = 24_000;
pub const DEFAULT_DAY_TIME_TICKS: u64 = 1_000;

const NEIGHBORS_6: [[i32; 3]; 6] = [
    [1, 0, 0],
    [-1, 0, 0],
    [0, 1, 0],
    [0, -1, 0],
    [0, 0, 1],
    [0, 0, -1],
];

/// Compute continuous `[0.16, 1.0]` skylight multiplier across Minecraft's 24,000-tick day cycle.
/// - `0..1000`: dawn (`0.28 -> 1.0`)
/// - `1000..11500`: full day (`1.0`)
/// - `11500..13000`: dusk (`1.0 -> 0.16`, hitting full night right at `/time set night` = 13000)
/// - `13000..22500`: night (`0.16`)
/// - `22500..24000`: pre-dawn (`0.16 -> 0.28`)
pub fn daylight_factor_for_time(day_time_ticks: u64) -> f32 {
    let t = (day_time_ticks % DAY_LENGTH_TICKS) as f32;
    if t < 1_000.0 {
        0.28 + 0.72 * (t / 1_000.0)
    } else if t < 11_500.0 {
        1.0
    } else if t < 13_000.0 {
        1.0 - 0.84 * ((t - 11_500.0) / 1_500.0)
    } else if t < 22_500.0 {
        0.16
    } else {
        0.16 + 0.12 * ((t - 22_500.0) / 1_500.0)
    }
}

/// How much light is attenuated when entering `block_id` (`0` = air/torch, `1..2` = leaves/water, `15` = opaque).
#[inline]
pub fn light_opacity(block_id: BlockId, registry: &GameDataRegistry) -> u8 {
    if block_id == 0 {
        return 0;
    }
    let Some(b) = registry.block(block_id) else {
        return MAX_LIGHT;
    };
    if !b.transparent && b.solid {
        MAX_LIGHT
    } else if b.replaceable && !b.solid {
        // Water attenuates 2 levels per voxel so deep pools darken naturally.
        2
    } else if b.solid && b.transparent {
        // Leaves attenuate 1 level per voxel.
        1
    } else {
        0
    }
}

#[inline]
pub fn light_emission(block_id: BlockId, registry: &GameDataRegistry) -> u8 {
    if block_id == 0 {
        return 0;
    }
    registry
        .block(block_id)
        .map(|b| b.light_emission.min(MAX_LIGHT))
        .unwrap_or(0)
}

#[inline]
fn chunk_has_emitter(chunk: &ChunkData, registry: &GameDataRegistry) -> bool {
    if let Some(ids) = chunk.palette_ids() {
        ids.iter().any(|&bid| light_emission(bid, registry) > 0)
    } else {
        true
    }
}

#[inline]
fn chunk_has_block_light(chunk: &ChunkData) -> bool {
    chunk
        .light()
        .is_some_and(|l| l.data.iter().any(|&v| (v & 0x0F) != 0))
}

/// Effective combined light level (`0..=15`) at `pos` factoring in `daylight_factor`.
pub fn effective_light_at(
    chunks: &HashMap<ChunkPos, Arc<ChunkData>>,
    pos: WorldVoxelPos,
    daylight_factor: f32,
) -> u8 {
    let (cpos, lpos) = world_to_chunk_and_local(pos);
    let Some(chunk) = chunks.get(&cpos) else {
        return ((MAX_LIGHT as f32) * daylight_factor).round() as u8;
    };
    let idx = ChunkData::voxel_index(lpos.x as usize, lpos.y as usize, lpos.z as usize);
    let (sky, blk) = match chunk.light() {
        Some(l) => (l.get_sky(idx), l.get_block(idx)),
        None => (MAX_LIGHT, 0),
    };
    let scaled_sky = ((sky as f32) * daylight_factor).round().clamp(0.0, 15.0) as u8;
    scaled_sky.max(blk)
}

/// Fast single-chunk sky + block light computation (ideal for standalone tests or initial chunk fill).
pub fn compute_chunk_light_local(chunk: &mut ChunkData, registry: &GameDataRegistry) {
    if chunk.is_uniform() {
        let bid = chunk.get(0, 0, 0);
        if bid == 0 {
            let mut light = ChunkLight::new_dark();
            light.data.fill(MAX_LIGHT << 4);
            chunk.set_light(light);
            return;
        }
        if light_opacity(bid, registry) >= MAX_LIGHT && light_emission(bid, registry) == 0 {
            chunk.set_light(ChunkLight::new_dark());
            return;
        }
    }
    let has_em = chunk_has_emitter(chunk, registry);
    let mut light = ChunkLight::new_dark();
    let mut sky_q: VecDeque<(usize, usize, usize, u8)> = VecDeque::new();
    let mut blk_q: VecDeque<(usize, usize, usize, u8)> = VecDeque::new();
    let mut any_shadow = false;

    for z in 0..CHUNK_SIZE {
        for x in 0..CHUNK_SIZE {
            let mut sun = MAX_LIGHT;
            for y in (0..CHUNK_SIZE).rev() {
                let bid = chunk.get(x, y, z);
                let idx = ChunkData::voxel_index(x, y, z);
                let op = light_opacity(bid, registry);
                if op >= MAX_LIGHT {
                    sun = 0;
                    any_shadow = true;
                } else {
                    if op > 0 {
                        sun = sun.saturating_sub(op);
                        any_shadow = true;
                    }
                    if sun > 0 {
                        light.set_sky(idx, sun);
                    }
                }
                if has_em && bid != 0 {
                    let em = light_emission(bid, registry);
                    if em > 0 {
                        light.set_block(idx, em);
                        if em > 1 {
                            blk_q.push_back((x, y, z, em));
                        }
                    }
                }
            }
        }
    }

    if any_shadow {
        let mut transparent = [false; CHUNK_VOLUME];
        for y in 0..CHUNK_SIZE {
            for z in 0..CHUNK_SIZE {
                for x in 0..CHUNK_SIZE {
                    let bid = chunk.get(x, y, z);
                    if bid == 0 || light_opacity(bid, registry) < MAX_LIGHT {
                        transparent[ChunkData::voxel_index(x, y, z)] = true;
                    }
                }
            }
        }
        for y in 0..CHUNK_SIZE {
            for z in 0..CHUNK_SIZE {
                for x in 0..CHUNK_SIZE {
                    let idx = ChunkData::voxel_index(x, y, z);
                    let cur = light.get_sky(idx);
                    if cur <= 1 {
                        continue;
                    }
                    let spread = (x + 1 < CHUNK_SIZE
                        && transparent[idx + 1]
                        && light.get_sky(idx + 1) + 1 < cur)
                        || (x > 0 && transparent[idx - 1] && light.get_sky(idx - 1) + 1 < cur)
                        || (z + 1 < CHUNK_SIZE
                            && transparent[idx + CHUNK_SIZE]
                            && light.get_sky(idx + CHUNK_SIZE) + 1 < cur)
                        || (z > 0
                            && transparent[idx - CHUNK_SIZE]
                            && light.get_sky(idx - CHUNK_SIZE) + 1 < cur)
                        || (y + 1 < CHUNK_SIZE
                            && transparent[idx + CHUNK_SIZE * CHUNK_SIZE]
                            && light.get_sky(idx + CHUNK_SIZE * CHUNK_SIZE) + 1 < cur)
                        || (y > 0
                            && transparent[idx - CHUNK_SIZE * CHUNK_SIZE]
                            && light.get_sky(idx - CHUNK_SIZE * CHUNK_SIZE) + 1 < cur);
                    if spread {
                        sky_q.push_back((x, y, z, cur));
                    }
                }
            }
        }
    }

    while let Some((x, y, z, lvl)) = sky_q.pop_front() {
        if lvl <= 1 {
            continue;
        }
        for [dx, dy, dz] in NEIGHBORS_6 {
            let nx = x as i32 + dx;
            let ny = y as i32 + dy;
            let nz = z as i32 + dz;
            if !(0..CHUNK_SIZE_I32).contains(&nx)
                || !(0..CHUNK_SIZE_I32).contains(&ny)
                || !(0..CHUNK_SIZE_I32).contains(&nz)
            {
                continue;
            }
            let (ux, uy, uz) = (nx as usize, ny as usize, nz as usize);
            let op = light_opacity(chunk.get(ux, uy, uz), registry);
            if op >= MAX_LIGHT {
                continue;
            }
            let step = op.max(1);
            let next = lvl.saturating_sub(step);
            let nidx = ChunkData::voxel_index(ux, uy, uz);
            if next > light.get_sky(nidx) {
                light.set_sky(nidx, next);
                if next > 1 {
                    sky_q.push_back((ux, uy, uz, next));
                }
            }
        }
    }

    while let Some((x, y, z, lvl)) = blk_q.pop_front() {
        if lvl <= 1 {
            continue;
        }
        for [dx, dy, dz] in NEIGHBORS_6 {
            let nx = x as i32 + dx;
            let ny = y as i32 + dy;
            let nz = z as i32 + dz;
            if !(0..CHUNK_SIZE_I32).contains(&nx)
                || !(0..CHUNK_SIZE_I32).contains(&ny)
                || !(0..CHUNK_SIZE_I32).contains(&nz)
            {
                continue;
            }
            let (ux, uy, uz) = (nx as usize, ny as usize, nz as usize);
            let op = light_opacity(chunk.get(ux, uy, uz), registry);
            if op >= MAX_LIGHT {
                continue;
            }
            let step = op.max(1);
            let next = lvl.saturating_sub(step);
            let nidx = ChunkData::voxel_index(ux, uy, uz);
            if next > light.get_block(nidx) {
                light.set_block(nidx, next);
                if next > 1 {
                    blk_q.push_back((ux, uy, uz, next));
                }
            }
        }
    }

    chunk.set_light(light);
}

/// Quick O(256) check for whether a newly loaded chunk (which already has local light)
/// needs cross-chunk light propagation with its vertical neighbors or block emitters.
pub fn chunk_needs_cross_light(chunks: &HashMap<ChunkPos, Arc<ChunkData>>, cp: ChunkPos) -> bool {
    let Some(chunk) = chunks.get(&cp) else {
        return false;
    };
    let Some(cur_l) = chunk.light() else {
        return true;
    };
    if cur_l.data.iter().any(|&v| (v & 0x0F) != 0) {
        return true;
    }
    let above_cp = ChunkPos::new(cp.x, cp.y + 1, cp.z);
    if let Some(above_l) = chunks.get(&above_cp).and_then(|c| c.light()) {
        for z in 0..CHUNK_SIZE {
            for x in 0..CHUNK_SIZE {
                let a_sky = above_l.get_sky(ChunkData::voxel_index(x, 0, z));
                let c_sky = cur_l.get_sky(ChunkData::voxel_index(x, CHUNK_SIZE - 1, z));
                if a_sky < MAX_LIGHT && c_sky > a_sky {
                    return true;
                }
            }
        }
    }
    let below_cp = ChunkPos::new(cp.x, cp.y - 1, cp.z);
    if let Some(below_l) = chunks.get(&below_cp).and_then(|c| c.light()) {
        for z in 0..CHUNK_SIZE {
            for x in 0..CHUNK_SIZE {
                let c_sky = cur_l.get_sky(ChunkData::voxel_index(x, 0, z));
                let b_sky = below_l.get_sky(ChunkData::voxel_index(x, CHUNK_SIZE - 1, z));
                if c_sky < MAX_LIGHT && b_sky > c_sky {
                    return true;
                }
            }
        }
    }
    false
}

/// Cross-chunk 0..15 sky & block light BFS over `dirty_chunks` and their immediate neighborhood.
/// Returns the list of `ChunkPos` whose `ChunkLight` changed and must be synced to clients.
pub fn recompute_world_lighting(
    chunks: &mut HashMap<ChunkPos, Arc<ChunkData>>,
    dirty_chunks: &[ChunkPos],
    registry: &GameDataRegistry,
) -> Vec<ChunkPos> {
    if dirty_chunks.is_empty() {
        return Vec::new();
    }

    // 1. Collect all columns (cx, cz) touched by dirty_chunks.
    // Only expand to 6 face neighbors when block light emitters or existing block light are involved.
    let mut dirty_columns: HashSet<(i32, i32)> = HashSet::new();
    let mut target_set: HashSet<ChunkPos> = HashSet::new();
    let mut block_light_relevant = false;
    for &cp in dirty_chunks {
        dirty_columns.insert((cp.x, cp.z));
        if let Some(c) = chunks.get(&cp) {
            target_set.insert(cp);
            if chunk_has_emitter(c, registry) || chunk_has_block_light(c) {
                block_light_relevant = true;
            }
        }
    }
    // Include entire vertical columns of dirty_columns so top-down sky light is exact.
    for (&cp, c) in chunks.iter() {
        if dirty_columns.contains(&(cp.x, cp.z)) {
            target_set.insert(cp);
            if !block_light_relevant && (chunk_has_emitter(c, registry) || chunk_has_block_light(c))
            {
                block_light_relevant = true;
            }
        }
    }
    if block_light_relevant {
        for &cp in dirty_chunks {
            for [dx, dy, dz] in NEIGHBORS_6 {
                let n = ChunkPos::new(cp.x + dx, cp.y + dy, cp.z + dz);
                if chunks.contains_key(&n) {
                    target_set.insert(n);
                }
            }
        }
    }

    if target_set.is_empty() {
        return Vec::new();
    }

    // Snapshot original light buffers so we only report genuinely modified chunks.
    let mut work: HashMap<ChunkPos, ChunkLight> = HashMap::with_capacity(target_set.len());
    let mut orig: HashMap<ChunkPos, Option<ChunkLight>> = HashMap::with_capacity(target_set.len());
    for &cp in &target_set {
        let existing = chunks.get(&cp).and_then(|c| c.light().cloned());
        orig.insert(cp, existing.clone());
        let mut buf = existing.unwrap_or_else(ChunkLight::new_dark);
        // Clear block light in target_set; clear sky light in dirty_columns.
        if dirty_columns.contains(&(cp.x, cp.z)) {
            if block_light_relevant {
                buf.data.fill(0);
            } else {
                for b in buf.data.iter_mut() {
                    *b &= 0x0F;
                }
            }
        } else if block_light_relevant {
            for b in buf.data.iter_mut() {
                *b &= 0xF0;
            }
        }
        work.insert(cp, buf);
    }

    let mut sky_q: VecDeque<(WorldVoxelPos, u8)> = VecDeque::new();
    let mut blk_q: VecDeque<(WorldVoxelPos, u8)> = VecDeque::new();
    let op_lut: Vec<u8> = (0..registry.blocks.len())
        .map(|id| light_opacity(id as BlockId, registry))
        .collect();
    let fast_opacity = |bid: BlockId| -> u8 {
        if bid == 0 {
            0
        } else {
            op_lut
                .get(bid as usize)
                .copied()
                .unwrap_or_else(|| light_opacity(bid, registry))
        }
    };

    // 2. Top-down sky light column sweep for every dirty column.
    let mut cols_by_xz: HashMap<(i32, i32), Vec<i32>> = HashMap::new();
    for &cp in chunks.keys() {
        if dirty_columns.contains(&(cp.x, cp.z)) {
            cols_by_xz.entry((cp.x, cp.z)).or_default().push(cp.y);
        }
    }
    let mut uniform_full_sky: HashSet<ChunkPos> = HashSet::new();
    let mut uniform_all_dark: HashSet<ChunkPos> = HashSet::new();
    for (&(cx, cz), ys) in &mut cols_by_xz {
        ys.sort_unstable_by(|a, b| b.cmp(a)); // highest cy first
        let mut col_sun = [[MAX_LIGHT; CHUNK_SIZE]; CHUNK_SIZE];
        let mut all_max = true;
        let mut all_zero = false;
        for &cy in ys.iter() {
            let cp = ChunkPos::new(cx, cy, cz);
            let Some(chunk) = chunks.get(&cp) else {
                continue;
            };
            let buf = work.get_mut(&cp).expect("column chunk in work");
            if chunk.is_uniform() {
                let bid = chunk.get(0, 0, 0);
                let op = fast_opacity(bid);
                if op == 0 {
                    if all_max {
                        buf.data.fill(MAX_LIGHT << 4);
                        uniform_full_sky.insert(cp);
                        continue;
                    }
                    if all_zero {
                        uniform_all_dark.insert(cp);
                        continue;
                    }
                } else if op >= MAX_LIGHT {
                    col_sun = [[0; CHUNK_SIZE]; CHUNK_SIZE];
                    all_max = false;
                    all_zero = true;
                    uniform_all_dark.insert(cp);
                    continue;
                }
            }
            all_max = true;
            all_zero = true;
            for (lz, row) in col_sun.iter_mut().enumerate() {
                for (lx, cell) in row.iter_mut().enumerate() {
                    let mut sun = *cell;
                    for ly in (0..CHUNK_SIZE).rev() {
                        let bid = chunk.get(lx, ly, lz);
                        let op = fast_opacity(bid);
                        if op >= MAX_LIGHT {
                            sun = 0;
                        } else {
                            sun = sun.saturating_sub(op);
                            if sun > 0 {
                                let idx = ChunkData::voxel_index(lx, ly, lz);
                                buf.set_sky(idx, sun);
                            }
                        }
                    }
                    *cell = sun;
                    if sun < MAX_LIGHT {
                        all_max = false;
                    }
                    if sun > 0 {
                        all_zero = false;
                    }
                }
            }
            if all_zero {
                uniform_all_dark.insert(cp);
            }
        }
    }

    // Seed sky BFS ONLY from voxels adjacent to a NON-OPAQUE lower sky-light voxel.
    let sample_transparent_sky = |wpos: WorldVoxelPos,
                                  work: &HashMap<ChunkPos, ChunkLight>,
                                  chunks: &HashMap<ChunkPos, Arc<ChunkData>>|
     -> Option<u8> {
        let (cp, lp) = world_to_chunk_and_local(wpos);
        let chunk = chunks.get(&cp)?;
        let bid = chunk.get(lp.x as usize, lp.y as usize, lp.z as usize);
        if bid != 0 && fast_opacity(bid) >= MAX_LIGHT {
            return None;
        }
        let idx = ChunkData::voxel_index(lp.x as usize, lp.y as usize, lp.z as usize);
        if let Some(buf) = work.get(&cp) {
            return Some(buf.get_sky(idx));
        }
        Some(chunk.light().map(|l| l.get_sky(idx)).unwrap_or(MAX_LIGHT))
    };

    for &cp in &target_set {
        let Some(chunk) = chunks.get(&cp) else {
            continue;
        };
        let uniform = chunk.is_uniform();
        let uniform_bid = if uniform { chunk.get(0, 0, 0) } else { 0 };
        if uniform
            && uniform_bid != 0
            && fast_opacity(uniform_bid) >= MAX_LIGHT
            && light_emission(uniform_bid, registry) == 0
        {
            continue;
        }
        let base_x = cp.x * CHUNK_SIZE_I32;
        let base_y = cp.y * CHUNK_SIZE_I32;
        let base_z = cp.z * CHUNK_SIZE_I32;

        // First collect emitters & update block light inside `buf` (O(palette) skip when none).
        if block_light_relevant && chunk_has_emitter(chunk, registry) {
            let buf = work.get_mut(&cp).expect("target chunk in work");
            for ly in 0..CHUNK_SIZE {
                for lz in 0..CHUNK_SIZE {
                    for lx in 0..CHUNK_SIZE {
                        let bid = chunk.get(lx, ly, lz);
                        if bid == 0 {
                            continue;
                        }
                        let em = light_emission(bid, registry);
                        if em > 0 {
                            let idx = ChunkData::voxel_index(lx, ly, lz);
                            if em > buf.get_block(idx) {
                                buf.set_block(idx, em);
                            }
                            if em > 1 {
                                blk_q.push_back((
                                    WorldVoxelPos::new(
                                        base_x + lx as i32,
                                        base_y + ly as i32,
                                        base_z + lz as i32,
                                    ),
                                    em,
                                ));
                            }
                        }
                    }
                }
            }
        }

        // Skip sky edge scan for completely dark chunks, and for uniform full-sky chunks
        // only inspect the specific face touching a non-full-sky neighbor.
        if uniform_all_dark.contains(&cp) {
            continue;
        }
        if uniform_full_sky.contains(&cp) {
            for [dx, dy, dz] in NEIGHBORS_6 {
                let ncp = ChunkPos::new(cp.x + dx, cp.y + dy, cp.z + dz);
                if uniform_full_sky.contains(&ncp) {
                    continue;
                }
                let Some(nchunk) = chunks.get(&ncp) else {
                    continue;
                };
                if nchunk.is_uniform() {
                    let nb = nchunk.get(0, 0, 0);
                    if nb == 0 && nchunk.light().is_some_and(|l| l.get_sky(0) == MAX_LIGHT) {
                        continue;
                    }
                    if fast_opacity(nb) >= MAX_LIGHT {
                        continue;
                    }
                }
                let xr = if dx == 1 {
                    15..16
                } else if dx == -1 {
                    0..1
                } else {
                    0..CHUNK_SIZE
                };
                let yr = if dy == 1 {
                    15..16
                } else if dy == -1 {
                    0..1
                } else {
                    0..CHUNK_SIZE
                };
                let zr = if dz == 1 {
                    15..16
                } else if dz == -1 {
                    0..1
                } else {
                    0..CHUNK_SIZE
                };
                for ly in yr.clone() {
                    for lz in zr.clone() {
                        for lx in xr.clone() {
                            let wpos = WorldVoxelPos::new(
                                base_x + lx as i32,
                                base_y + ly as i32,
                                base_z + lz as i32,
                            );
                            let np = WorldVoxelPos::new(wpos.x + dx, wpos.y + dy, wpos.z + dz);
                            if sample_transparent_sky(np, &work, chunks)
                                .is_some_and(|ns| ns + 1 < MAX_LIGHT)
                            {
                                sky_q.push_back((wpos, MAX_LIGHT));
                            }
                        }
                    }
                }
            }
            continue;
        }

        // Seed sky BFS edges without HashMap lookups for interior voxels, skipping opaque neighbors.
        let buf = work.get(&cp).expect("target chunk in work");
        let mut transparent = [true; CHUNK_VOLUME];
        if !uniform {
            for ly in 0..CHUNK_SIZE {
                for lz in 0..CHUNK_SIZE {
                    for lx in 0..CHUNK_SIZE {
                        let bid = chunk.get(lx, ly, lz);
                        if bid != 0 && fast_opacity(bid) >= MAX_LIGHT {
                            transparent[ChunkData::voxel_index(lx, ly, lz)] = false;
                        }
                    }
                }
            }
        }
        for ly in 0..CHUNK_SIZE {
            let edge_y = ly == 0 || ly == CHUNK_SIZE - 1;
            for lz in 0..CHUNK_SIZE {
                let edge_yz = edge_y || lz == 0 || lz == CHUNK_SIZE - 1;
                for lx in 0..CHUNK_SIZE {
                    let is_edge = edge_yz || lx == 0 || lx == CHUNK_SIZE - 1;
                    let idx = ChunkData::voxel_index(lx, ly, lz);
                    let cur_sky = buf.get_sky(idx);
                    if cur_sky <= 1 {
                        continue;
                    }
                    let needs_spread = if !is_edge {
                        (transparent[idx + 1] && buf.get_sky(idx + 1) + 1 < cur_sky)
                            || (transparent[idx - 1] && buf.get_sky(idx - 1) + 1 < cur_sky)
                            || (transparent[idx + CHUNK_SIZE]
                                && buf.get_sky(idx + CHUNK_SIZE) + 1 < cur_sky)
                            || (transparent[idx - CHUNK_SIZE]
                                && buf.get_sky(idx - CHUNK_SIZE) + 1 < cur_sky)
                            || (transparent[idx + CHUNK_SIZE * CHUNK_SIZE]
                                && buf.get_sky(idx + CHUNK_SIZE * CHUNK_SIZE) + 1 < cur_sky)
                            || (transparent[idx - CHUNK_SIZE * CHUNK_SIZE]
                                && buf.get_sky(idx - CHUNK_SIZE * CHUNK_SIZE) + 1 < cur_sky)
                    } else {
                        let wpos = WorldVoxelPos::new(
                            base_x + lx as i32,
                            base_y + ly as i32,
                            base_z + lz as i32,
                        );
                        NEIGHBORS_6.iter().any(|&[dx, dy, dz]| {
                            let np = WorldVoxelPos::new(wpos.x + dx, wpos.y + dy, wpos.z + dz);
                            sample_transparent_sky(np, &work, chunks)
                                .is_some_and(|ns| ns + 1 < cur_sky)
                        })
                    };
                    if needs_spread {
                        sky_q.push_back((
                            WorldVoxelPos::new(
                                base_x + lx as i32,
                                base_y + ly as i32,
                                base_z + lz as i32,
                            ),
                            cur_sky,
                        ));
                    }
                }
            }
        }
    }

    // Seed border inflow from adjacent loaded chunks outside `target_set`.
    let mut border_outside: HashSet<ChunkPos> = HashSet::new();
    for &cp in &target_set {
        if uniform_full_sky.contains(&cp) && !block_light_relevant {
            continue;
        }
        for [dx, dy, dz] in NEIGHBORS_6 {
            let n = ChunkPos::new(cp.x + dx, cp.y + dy, cp.z + dz);
            if !target_set.contains(&n) && chunks.contains_key(&n) {
                border_outside.insert(n);
            }
        }
    }
    for &ocp in &border_outside {
        let Some(ochunk) = chunks.get(&ocp) else {
            continue;
        };
        let Some(olight) = ochunk.light() else {
            continue;
        };
        let base_x = ocp.x * CHUNK_SIZE_I32;
        let base_y = ocp.y * CHUNK_SIZE_I32;
        let base_z = ocp.z * CHUNK_SIZE_I32;
        for [dx, dy, dz] in NEIGHBORS_6 {
            let tpos = ChunkPos::new(ocp.x + dx, ocp.y + dy, ocp.z + dz);
            if !target_set.contains(&tpos) {
                continue;
            }
            let x_range = if dx == 1 {
                15..16
            } else if dx == -1 {
                0..1
            } else {
                0..CHUNK_SIZE
            };
            let y_range = if dy == 1 {
                15..16
            } else if dy == -1 {
                0..1
            } else {
                0..CHUNK_SIZE
            };
            let z_range = if dz == 1 {
                15..16
            } else if dz == -1 {
                0..1
            } else {
                0..CHUNK_SIZE
            };
            for ly in y_range.clone() {
                for lz in z_range.clone() {
                    for lx in x_range.clone() {
                        let idx = ChunkData::voxel_index(lx, ly, lz);
                        let wpos = WorldVoxelPos::new(
                            base_x + lx as i32,
                            base_y + ly as i32,
                            base_z + lz as i32,
                        );
                        let b = olight.get_block(idx);
                        if block_light_relevant && b > 1 {
                            blk_q.push_back((wpos, b));
                        }
                        let s = olight.get_sky(idx);
                        if s > 1 {
                            let target_wpos =
                                WorldVoxelPos::new(wpos.x + dx, wpos.y + dy, wpos.z + dz);
                            if sample_transparent_sky(target_wpos, &work, chunks)
                                .is_some_and(|ts| ts + 1 < s)
                            {
                                sky_q.push_back((wpos, s));
                            }
                        }
                    }
                }
            }
        }
    }

    // 3. Run cross-chunk Sky Light BFS (can expand into adjacent loaded chunks as needed).
    while let Some((wpos, lvl)) = sky_q.pop_front() {
        if lvl <= 1 {
            continue;
        }
        for [dx, dy, dz] in NEIGHBORS_6 {
            let np = WorldVoxelPos::new(wpos.x + dx, wpos.y + dy, wpos.z + dz);
            let (ncp, nlp) = world_to_chunk_and_local(np);
            let Some(nchunk) = chunks.get(&ncp) else {
                continue;
            };
            let op = light_opacity(
                nchunk.get(nlp.x as usize, nlp.y as usize, nlp.z as usize),
                registry,
            );
            if op >= MAX_LIGHT {
                continue;
            }
            let step = if dy == -1 && lvl == MAX_LIGHT && op == 0 {
                0
            } else {
                op.max(1)
            };
            let next = lvl.saturating_sub(step);
            let nidx = ChunkData::voxel_index(nlp.x as usize, nlp.y as usize, nlp.z as usize);
            let cur = if let Some(buf) = work.get(&ncp) {
                buf.get_sky(nidx)
            } else {
                nchunk.light().map(|l| l.get_sky(nidx)).unwrap_or(0)
            };
            if next > cur {
                let buf = work.entry(ncp).or_insert_with(|| {
                    let ex = nchunk.light().cloned();
                    orig.entry(ncp).or_insert_with(|| ex.clone());
                    ex.unwrap_or_else(ChunkLight::new_dark)
                });
                buf.set_sky(nidx, next);
                if next > 1 {
                    sky_q.push_back((np, next));
                }
            }
        }
    }

    // 4. Run cross-chunk Block Light BFS.
    while let Some((wpos, lvl)) = blk_q.pop_front() {
        if lvl <= 1 {
            continue;
        }
        for [dx, dy, dz] in NEIGHBORS_6 {
            let np = WorldVoxelPos::new(wpos.x + dx, wpos.y + dy, wpos.z + dz);
            let (ncp, nlp) = world_to_chunk_and_local(np);
            let Some(nchunk) = chunks.get(&ncp) else {
                continue;
            };
            let op = light_opacity(
                nchunk.get(nlp.x as usize, nlp.y as usize, nlp.z as usize),
                registry,
            );
            if op >= MAX_LIGHT {
                continue;
            }
            let next = lvl.saturating_sub(op.max(1));
            let nidx = ChunkData::voxel_index(nlp.x as usize, nlp.y as usize, nlp.z as usize);
            let cur = if let Some(buf) = work.get(&ncp) {
                buf.get_block(nidx)
            } else {
                nchunk.light().map(|l| l.get_block(nidx)).unwrap_or(0)
            };
            if next > cur {
                let buf = work.entry(ncp).or_insert_with(|| {
                    let ex = nchunk.light().cloned();
                    orig.entry(ncp).or_insert_with(|| ex.clone());
                    ex.unwrap_or_else(ChunkLight::new_dark)
                });
                buf.set_block(nidx, next);
                if next > 1 {
                    blk_q.push_back((np, next));
                }
            }
        }
    }

    // 5. Commit changed ChunkLight buffers back into `chunks`.
    let mut changed = Vec::new();
    for (cp, new_light) in work {
        let was_same = orig
            .get(&cp)
            .and_then(|o| o.as_ref())
            .is_some_and(|old| old == &new_light);
        if !was_same {
            if let Some(arc_chunk) = chunks.get_mut(&cp) {
                Arc::make_mut(arc_chunk).set_light(new_light);
                changed.push(cp);
            }
        }
    }
    changed
}
