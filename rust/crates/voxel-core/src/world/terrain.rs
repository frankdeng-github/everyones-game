use std::collections::HashMap;

use voxel_schema::{GameDataRegistry, MapMarkerKind, StructureDef, WorldPresetDef};

use crate::chunk::{BlockId, ChunkData};
use crate::coords::{ChunkPos, CHUNK_SIZE, CHUNK_SIZE_I32};
use crate::noise::GradientNoise;
use crate::preview::sample_column;
use crate::structure::plan_structure_blocks;

const SEA_LEVEL: i32 = 0;

pub const BIOME_NOISE_SEED_OFFSET: u64 = 0x1234_5678_9ABC_DEF0;

#[derive(Clone, Copy)]
struct TerrainPalette {
    air: BlockId,
    grass: BlockId,
    dirt: BlockId,
    stone: BlockId,
    oak_log: BlockId,
    oak_leaves: BlockId,
    sand: BlockId,
    water: BlockId,
    coal_ore: BlockId,
}

impl TerrainPalette {
    fn from_registry(registry: &GameDataRegistry) -> Self {
        Self {
            air: registry.block_id("air").unwrap_or(0),
            grass: registry.block_id("grass").unwrap_or(1),
            dirt: registry.block_id("dirt").unwrap_or(2),
            stone: registry.block_id("stone").unwrap_or(3),
            oak_log: registry.block_id("oak_log").unwrap_or(4),
            oak_leaves: registry.block_id("oak_leaves").unwrap_or(5),
            sand: registry.block_id("sand").unwrap_or(6),
            water: registry.block_id("water").unwrap_or(7),
            coal_ore: registry.block_id("coal_ore").unwrap_or(10),
        }
    }
}

struct TerrainNoises {
    height: GradientNoise,
    biome: GradientNoise,
    cave: GradientNoise,
    ore: GradientNoise,
}

impl TerrainNoises {
    fn new(seed: u64) -> Self {
        Self {
            height: GradientNoise::new(seed),
            biome: GradientNoise::new(seed.wrapping_add(BIOME_NOISE_SEED_OFFSET)),
            cave: GradientNoise::new(seed.wrapping_add(0xDEAD_BEEF_CAFE_BABE)),
            ore: GradientNoise::new(seed.wrapping_add(0x0F0F_0F0F_F0F0_F0F0)),
        }
    }
}

struct TerrainParams {
    sea_level: i32,
    enable_caves: bool,
    cave_threshold: f64,
    ore_threshold: f64,
}

impl TerrainParams {
    fn default_params() -> Self {
        Self {
            sea_level: SEA_LEVEL,
            enable_caves: true,
            cave_threshold: 0.42,
            ore_threshold: 0.48,
        }
    }

    fn from_preset(preset: &WorldPresetDef) -> Self {
        Self {
            sea_level: preset.gen.sea_level,
            enable_caves: preset.gen.enable_caves,
            cave_threshold: preset.gen.cave_threshold as f64,
            ore_threshold: preset.gen.ore_threshold as f64,
        }
    }
}

struct ChunkColumns {
    heights: [[i32; CHUNK_SIZE]; CHUNK_SIZE],
    min_neighbor_h: [[i32; CHUNK_SIZE]; CHUNK_SIZE],
    max_slope: [[i32; CHUNK_SIZE]; CHUNK_SIZE],
    surfaces: [[BlockId; CHUNK_SIZE]; CHUNK_SIZE],
    subsurfaces: [[BlockId; CHUNK_SIZE]; CHUNK_SIZE],
    deeps: [[BlockId; CHUNK_SIZE]; CHUNK_SIZE],
    max_h: i32,
}

pub struct TerrainGenerator;

impl TerrainGenerator {
    pub fn generate_chunk(seed: u64, pos: ChunkPos, registry: &GameDataRegistry) -> ChunkData {
        generate_chunk(pos, seed, registry)
    }

    pub fn generate_chunk_with_preset(
        seed: u64,
        pos: ChunkPos,
        registry: &GameDataRegistry,
        preset: Option<&WorldPresetDef>,
    ) -> ChunkData {
        let Some(preset) = preset else {
            return generate_chunk(pos, seed, registry);
        };
        generate_chunk_preset_impl(pos, seed, registry, preset)
    }
}

#[inline]
fn hash_col(wx: i32, wz: i32, seed: u64) -> u64 {
    let mut h = seed ^ ((wx as i64 as u64).wrapping_mul(0x9E37_79B9_7F4A_7C15));
    h ^= (wz as i64 as u64).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    h = (h ^ (h >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    h = (h ^ (h >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    h ^ (h >> 31)
}

fn sample_chunk_columns(
    pos: ChunkPos,
    registry: &GameDataRegistry,
    preset: Option<&WorldPresetDef>,
    palette: &TerrainPalette,
    noises: &TerrainNoises,
) -> ChunkColumns {
    let chunk_min_x = pos.x * CHUNK_SIZE_I32;
    let chunk_min_z = pos.z * CHUNK_SIZE_I32;
    let biome_count = registry.biomes.len();

    let mut padded_h = [[0i32; CHUNK_SIZE + 2]; CHUNK_SIZE + 2];
    let mut heights = [[0i32; CHUNK_SIZE]; CHUNK_SIZE];
    let mut min_neighbor_h = [[0i32; CHUNK_SIZE]; CHUNK_SIZE];
    let mut max_slope = [[0i32; CHUNK_SIZE]; CHUNK_SIZE];
    let mut surfaces = [[palette.grass; CHUNK_SIZE]; CHUNK_SIZE];
    let mut subsurfaces = [[palette.dirt; CHUNK_SIZE]; CHUNK_SIZE];
    let mut deeps = [[palette.stone; CHUNK_SIZE]; CHUNK_SIZE];
    let mut max_h = i32::MIN;

    for (gx, row) in padded_h.iter_mut().enumerate() {
        let wx = chunk_min_x + gx as i32 - 1;
        for (gz, cell) in row.iter_mut().enumerate() {
            let wz = chunk_min_z + gz as i32 - 1;
            let col = sample_column(wx, wz, registry, preset, &noises.height, &noises.biome);
            *cell = col.height;

            if (1..=CHUNK_SIZE).contains(&gx) && (1..=CHUNK_SIZE).contains(&gz) {
                let lx = gx - 1;
                let lz = gz - 1;
                let (surf, sub, deep) = if biome_count > 0 {
                    let biome = &registry.biomes[col.biome_index];
                    (
                        registry
                            .block_id(&biome.surface_block)
                            .unwrap_or(palette.grass),
                        registry
                            .block_id(&biome.subsurface_block)
                            .unwrap_or(palette.dirt),
                        registry
                            .block_id(&biome.deep_block)
                            .unwrap_or(palette.stone),
                    )
                } else {
                    (palette.grass, palette.dirt, palette.stone)
                };

                let h = col.height;
                heights[lx][lz] = h;
                surfaces[lx][lz] = surf;
                subsurfaces[lx][lz] = sub;
                deeps[lx][lz] = deep;
                if h > max_h {
                    max_h = h;
                }
            }
        }
    }

    for lx in 0..CHUNK_SIZE {
        for lz in 0..CHUNK_SIZE {
            let h = heights[lx][lz];
            let n0 = padded_h[lx][lz + 1];
            let n1 = padded_h[lx + 2][lz + 1];
            let n2 = padded_h[lx + 1][lz];
            let n3 = padded_h[lx + 1][lz + 2];
            let min_nb = n0.min(n1).min(n2).min(n3);
            let max_nb = n0.max(n1).max(n2).max(n3);
            min_neighbor_h[lx][lz] = min_nb;
            max_slope[lx][lz] = (h - min_nb).max(max_nb - h);
        }
    }

    ChunkColumns {
        heights,
        min_neighbor_h,
        max_slope,
        surfaces,
        subsurfaces,
        deeps,
        max_h,
    }
}

#[allow(clippy::too_many_arguments)]
fn pick_terrain_block(
    wx: i32,
    wy: i32,
    wz: i32,
    h: i32,
    min_nb_h: i32,
    slope: i32,
    surf: BlockId,
    sub: BlockId,
    deep: BlockId,
    palette: &TerrainPalette,
    noises: &TerrainNoises,
    params: &TerrainParams,
) -> BlockId {
    if wy > h {
        return if wy <= params.sea_level {
            palette.water
        } else {
            palette.air
        };
    }

    // Keep caves safely underground relative to both this column and downhill neighbors so
    // hillsides and lakebeds do not get swiss-cheesed into thin floating crusts.
    let roof_guard = if h <= params.sea_level + 1 { 5 } else { 4 };
    let safe_roof = h.min(min_nb_h) - roof_guard;
    let in_cave_zone = params.enable_caves && wy < safe_roof && wy > -28;
    if in_cave_zone {
        let cave = noises
            .cave
            .noise3d(wx as f64 * 0.07, wy as f64 * 0.07, wz as f64 * 0.07);
        if cave > params.cave_threshold {
            return palette.air;
        }
    }

    let drop_slope = h - min_nb_h;
    // Gentle lower foothill terraces in rocky biomes grow grass meadows; steep cliffs expose stone.
    let (eff_surf, eff_sub) = if h <= params.sea_level + 1 {
        (palette.sand, palette.sand)
    } else if drop_slope >= 4 {
        (deep, deep)
    } else if drop_slope == 3 {
        (surf, deep)
    } else if surf == palette.stone && slope <= 1 && h < params.sea_level + 13 {
        (palette.grass, palette.dirt)
    } else {
        (surf, sub)
    };

    if wy == h {
        return eff_surf;
    }

    if wy >= h - 3 {
        return eff_sub;
    }

    if in_cave_zone {
        let ore = noises
            .ore
            .noise3d(wx as f64 * 0.14, wy as f64 * 0.14, wz as f64 * 0.14);
        if ore > params.ore_threshold {
            return palette.coal_ore;
        }
    }

    deep
}

fn fill_terrain_voxels(
    chunk: &mut ChunkData,
    pos: ChunkPos,
    cols: &ChunkColumns,
    palette: &TerrainPalette,
    noises: &TerrainNoises,
    params: &TerrainParams,
) {
    let chunk_min_x = pos.x * CHUNK_SIZE_I32;
    let chunk_min_y = pos.y * CHUNK_SIZE_I32;
    let chunk_min_z = pos.z * CHUNK_SIZE_I32;

    for lx in 0..CHUNK_SIZE {
        let wx = chunk_min_x + lx as i32;
        for lz in 0..CHUNK_SIZE {
            let wz = chunk_min_z + lz as i32;
            let h = cols.heights[lx][lz];
            let min_nb_h = cols.min_neighbor_h[lx][lz];
            let slope = cols.max_slope[lx][lz];
            let surf = cols.surfaces[lx][lz];
            let sub = cols.subsurfaces[lx][lz];
            let deep = cols.deeps[lx][lz];

            for ly in 0..CHUNK_SIZE {
                let wy = chunk_min_y + ly as i32;
                let block = pick_terrain_block(
                    wx, wy, wz, h, min_nb_h, slope, surf, sub, deep, palette, noises, params,
                );
                if block != palette.air {
                    chunk.set(lx, ly, lz, block);
                }
            }
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn stamp_oak_tree(
    chunk: &mut ChunkData,
    tx: i32,
    tz: i32,
    h: i32,
    col_hash: u64,
    chunk_min_y: i32,
    chunk_max_y: i32,
    palette: &TerrainPalette,
) {
    let trunk_h = 4 + ((col_hash >> 8) % 2) as i32;
    let tree_top = h + trunk_h + 2;
    if tree_top < chunk_min_y || h + 1 > chunk_max_y {
        return;
    }

    for dy in (trunk_h - 1)..=(trunk_h + 1) {
        let wy = h + dy;
        if wy < chunk_min_y || wy > chunk_max_y {
            continue;
        }
        let ly = (wy - chunk_min_y) as usize;
        let radius = if dy == trunk_h + 1 { 1 } else { 2 };
        for dx in -radius..=radius {
            let lx = tx + dx;
            if !(0..CHUNK_SIZE_I32).contains(&lx) {
                continue;
            }
            for dz in -radius..=radius {
                let lz = tz + dz;
                if !(0..CHUNK_SIZE_I32).contains(&lz) || (dx.abs() == 2 && dz.abs() == 2) {
                    continue;
                }
                if chunk.get(lx as usize, ly, lz as usize) == palette.air {
                    chunk.set(lx as usize, ly, lz as usize, palette.oak_leaves);
                }
            }
        }
    }

    if (0..CHUNK_SIZE_I32).contains(&tx) && (0..CHUNK_SIZE_I32).contains(&tz) {
        for dy in 1..=trunk_h {
            let wy = h + dy;
            if wy >= chunk_min_y && wy <= chunk_max_y {
                let ly = (wy - chunk_min_y) as usize;
                chunk.set(tx as usize, ly, tz as usize, palette.oak_log);
            }
        }
    }
}

fn place_default_trees(
    chunk: &mut ChunkData,
    pos: ChunkPos,
    seed: u64,
    registry: &GameDataRegistry,
    palette: &TerrainPalette,
    noises: &TerrainNoises,
) {
    let chunk_min_y = pos.y * CHUNK_SIZE_I32;
    let chunk_max_y = chunk_min_y + CHUNK_SIZE_I32 - 1;
    let biome_count = registry.biomes.len();

    for tx in -2i32..18 {
        let wx = pos.x * CHUNK_SIZE_I32 + tx;
        for tz in -2i32..18 {
            let wz = pos.z * CHUNK_SIZE_I32 + tz;
            let col_hash = hash_col(wx, wz, seed);
            if !col_hash.is_multiple_of(97) {
                continue;
            }
            let col = sample_column(wx, wz, registry, None, &noises.height, &noises.biome);
            let h = col.height;
            if h <= SEA_LEVEL + 2 {
                continue;
            }
            if biome_count > 0 {
                let surf = registry
                    .block_id(&registry.biomes[col.biome_index].surface_block)
                    .unwrap_or(palette.grass);
                if surf == palette.sand || surf == palette.stone {
                    continue;
                }
            }

            stamp_oak_tree(
                chunk,
                tx,
                tz,
                h,
                col_hash,
                chunk_min_y,
                chunk_max_y,
                palette,
            );
        }
    }
}

pub fn generate_chunk(pos: ChunkPos, seed: u64, registry: &GameDataRegistry) -> ChunkData {
    let palette = TerrainPalette::from_registry(registry);
    let noises = TerrainNoises::new(seed);
    let params = TerrainParams::default_params();
    let cols = sample_chunk_columns(pos, registry, None, &palette, &noises);

    let chunk_min_y = pos.y * CHUNK_SIZE_I32;
    // Fast-path: entirely above any possible terrain, water, or tree canopy
    if chunk_min_y > cols.max_h.max(SEA_LEVEL) + 8 {
        return ChunkData::new(pos);
    }

    let mut chunk = ChunkData::new(pos);
    fill_terrain_voxels(&mut chunk, pos, &cols, &palette, &noises, &params);
    place_default_trees(&mut chunk, pos, seed, registry, &palette, &noises);
    chunk
}

#[allow(clippy::too_many_arguments)]
fn stamp_structure_into_chunk(
    chunk: &mut ChunkData,
    structure: &StructureDef,
    origin: [i32; 3],
    registry: &GameDataRegistry,
    chunk_min_x: i32,
    chunk_min_y: i32,
    chunk_min_z: i32,
    air: BlockId,
    water: BlockId,
    dirt: BlockId,
    stone: BlockId,
) {
    let writes = plan_structure_blocks(structure, origin, registry);
    let mut min_y_per_col: HashMap<(usize, usize), i32> = HashMap::new();

    for w in &writes {
        let lx = w.x - chunk_min_x;
        let lz = w.z - chunk_min_z;
        if !(0..CHUNK_SIZE_I32).contains(&lx) || !(0..CHUNK_SIZE_I32).contains(&lz) {
            continue;
        }
        let lx_u = lx as usize;
        let lz_u = lz as usize;
        min_y_per_col
            .entry((lx_u, lz_u))
            .and_modify(|m| {
                if w.y < *m {
                    *m = w.y;
                }
            })
            .or_insert(w.y);

        let ly = w.y - chunk_min_y;
        if (0..CHUNK_SIZE_I32).contains(&ly) {
            chunk.set(lx_u, ly as usize, lz_u, w.block_id);
        }
    }

    // Add 1..=3 block ground foundation under solid base voxels so structures never float on slopes
    for ((lx_u, lz_u), min_y) in min_y_per_col {
        for depth in 1..=3 {
            let wy = min_y - depth;
            let ly = wy - chunk_min_y;
            if !(0..CHUNK_SIZE_I32).contains(&ly) {
                continue;
            }
            let ly_u = ly as usize;
            let existing = chunk.get(lx_u, ly_u, lz_u);
            if existing == air || existing == water {
                let fill = if depth == 1 { dirt } else { stone };
                chunk.set(lx_u, ly_u, lz_u, fill);
            } else {
                break;
            }
        }
    }
}

fn is_in_structure_marker_footprint(
    wx: i32,
    wz: i32,
    preset: &WorldPresetDef,
    registry: &GameDataRegistry,
) -> bool {
    for marker in &preset.markers {
        if marker.kind != MapMarkerKind::Structure {
            continue;
        }
        if let Some(key) = marker.structure_key.as_deref() {
            if let Some(s) = registry.structure_by_id(key) {
                let min_x = marker.x - s.anchor[0];
                let max_x = min_x + s.size[0] as i32 - 1;
                let min_z = marker.z - s.anchor[2];
                let max_z = min_z + s.size[2] as i32 - 1;
                if wx >= min_x && wx <= max_x && wz >= min_z && wz <= max_z {
                    return true;
                }
                continue;
            }
        }
        let r = marker.radius.max(2) as i32;
        if (wx - marker.x).abs() <= r && (wz - marker.z).abs() <= r {
            return true;
        }
    }
    false
}

fn is_clear_of_fixed_markers(wx: i32, wz: i32, preset: &WorldPresetDef, min_dist: i32) -> bool {
    let min_dist_sq = min_dist * min_dist;
    for marker in &preset.markers {
        match marker.kind {
            MapMarkerKind::PlayerSpawn | MapMarkerKind::Structure | MapMarkerKind::Npc => {
                let dx = wx - marker.x;
                let dz = wz - marker.z;
                if dx * dx + dz * dz < min_dist_sq {
                    return false;
                }
            }
            _ => {}
        }
    }
    true
}

fn place_preset_trees(
    chunk: &mut ChunkData,
    pos: ChunkPos,
    seed: u64,
    registry: &GameDataRegistry,
    preset: &WorldPresetDef,
    palette: &TerrainPalette,
    noises: &TerrainNoises,
) {
    if !preset.gen.enable_trees || preset.gen.tree_multiplier <= 0.0 {
        return;
    }

    let chunk_min_x = pos.x * CHUNK_SIZE_I32;
    let chunk_min_y = pos.y * CHUNK_SIZE_I32;
    let chunk_max_y = chunk_min_y + CHUNK_SIZE_I32 - 1;
    let chunk_min_z = pos.z * CHUNK_SIZE_I32;
    let sea_level = preset.gen.sea_level;
    let biome_count = registry.biomes.len();

    for tx in -2i32..18 {
        let wx = chunk_min_x + tx;
        for tz in -2i32..18 {
            let wz = chunk_min_z + tz;
            let col_hash = hash_col(wx, wz, seed);
            let col = sample_column(
                wx,
                wz,
                registry,
                Some(preset),
                &noises.height,
                &noises.biome,
            );
            let h = col.height;
            if h <= sea_level + 2 {
                continue;
            }

            let (surf, tree_density) = if biome_count > 0 {
                let biome = &registry.biomes[col.biome_index];
                (
                    registry
                        .block_id(&biome.surface_block)
                        .unwrap_or(palette.grass),
                    biome.tree_density,
                )
            } else {
                (palette.grass, 1.0)
            };

            if surf == palette.sand || surf == palette.stone {
                continue;
            }

            let prob = ((tree_density * preset.gen.tree_multiplier).max(0.0) as f64 / 97.0)
                .clamp(0.0, 1.0);
            let roll = ((col_hash >> 16) % 10_000) as f64 / 10_000.0;
            if roll >= prob || is_in_structure_marker_footprint(wx, wz, preset, registry) {
                continue;
            }

            stamp_oak_tree(
                chunk,
                tx,
                tz,
                h,
                col_hash,
                chunk_min_y,
                chunk_max_y,
                palette,
            );
        }
    }
}

fn place_fixed_structure_markers(
    chunk: &mut ChunkData,
    pos: ChunkPos,
    registry: &GameDataRegistry,
    preset: &WorldPresetDef,
    palette: &TerrainPalette,
    noises: &TerrainNoises,
) {
    let chunk_min_x = pos.x * CHUNK_SIZE_I32;
    let chunk_max_x = chunk_min_x + CHUNK_SIZE_I32 - 1;
    let chunk_min_y = pos.y * CHUNK_SIZE_I32;
    let chunk_max_y = chunk_min_y + CHUNK_SIZE_I32 - 1;
    let chunk_min_z = pos.z * CHUNK_SIZE_I32;
    let chunk_max_z = chunk_min_z + CHUNK_SIZE_I32 - 1;

    for marker in &preset.markers {
        if marker.kind != MapMarkerKind::Structure {
            continue;
        }
        let Some(key) = marker.structure_key.as_deref() else {
            continue;
        };
        let Some(structure) = registry.structure_by_id(key) else {
            continue;
        };
        let sx0 = marker.x;
        let sz0 = marker.z;
        let sx1 = sx0 + structure.size[0] as i32 - 1;
        let sz1 = sz0 + structure.size[2] as i32 - 1;
        if sx1 < chunk_min_x || sx0 > chunk_max_x || sz1 < chunk_min_z || sz0 > chunk_max_z {
            continue;
        }
        let origin_y = marker.y_override.unwrap_or_else(|| {
            sample_column(
                marker.x,
                marker.z,
                registry,
                Some(preset),
                &noises.height,
                &noises.biome,
            )
            .height
                + 1
        });
        let sy0 = origin_y - 3;
        let sy1 = origin_y + structure.size[1] as i32 - 1;
        if sy1 < chunk_min_y || sy0 > chunk_max_y {
            continue;
        }
        stamp_structure_into_chunk(
            chunk,
            structure,
            [marker.x, origin_y, marker.z],
            registry,
            chunk_min_x,
            chunk_min_y,
            chunk_min_z,
            palette.air,
            palette.water,
            palette.dirt,
            palette.stone,
        );
    }
}

fn place_natural_biome_structures(
    chunk: &mut ChunkData,
    pos: ChunkPos,
    seed: u64,
    registry: &GameDataRegistry,
    preset: &WorldPresetDef,
    palette: &TerrainPalette,
    noises: &TerrainNoises,
) {
    if !preset.gen.enable_structures || registry.structures.is_empty() || registry.biomes.is_empty()
    {
        return;
    }

    let chunk_min_x = pos.x * CHUNK_SIZE_I32;
    let chunk_max_x = chunk_min_x + CHUNK_SIZE_I32 - 1;
    let chunk_min_y = pos.y * CHUNK_SIZE_I32;
    let chunk_min_z = pos.z * CHUNK_SIZE_I32;
    let chunk_max_z = chunk_min_z + CHUNK_SIZE_I32 - 1;
    let sea_level = preset.gen.sea_level;

    let min_cell_x = (chunk_min_x - 16).div_euclid(32);
    let max_cell_x = (chunk_max_x + 16).div_euclid(32);
    let min_cell_z = (chunk_min_z - 16).div_euclid(32);
    let max_cell_z = (chunk_max_z + 16).div_euclid(32);

    for cell_x in min_cell_x..=max_cell_x {
        for cell_z in min_cell_z..=max_cell_z {
            let cell_hash = hash_col(cell_x, cell_z, seed ^ 0x517C_C1B7_2722_0A95);
            let wx = cell_x * 32 + 8 + (cell_hash % 16) as i32;
            let wz = cell_z * 32 + 8 + ((cell_hash >> 8) % 16) as i32;

            if !is_clear_of_fixed_markers(wx, wz, preset, 24) {
                continue;
            }

            let col = sample_column(
                wx,
                wz,
                registry,
                Some(preset),
                &noises.height,
                &noises.biome,
            );
            if col.height <= sea_level + 2 {
                continue;
            }

            let biome = &registry.biomes[col.biome_index];
            let roll = ((cell_hash >> 16) % 10_000) as f32 / 10_000.0;
            if roll >= biome.structure_chance {
                continue;
            }

            let matching: Vec<&StructureDef> = registry
                .structures
                .iter()
                .filter(|s| s.biomes.is_empty() || s.biomes.iter().any(|b| b == &biome.key))
                .collect();
            if matching.is_empty() {
                continue;
            }

            let chosen = matching[((cell_hash >> 32) as usize) % matching.len()];
            stamp_structure_into_chunk(
                chunk,
                chosen,
                [wx, col.height + 1, wz],
                registry,
                chunk_min_x,
                chunk_min_y,
                chunk_min_z,
                palette.air,
                palette.water,
                palette.dirt,
                palette.stone,
            );
        }
    }
}

fn generate_chunk_preset_impl(
    pos: ChunkPos,
    seed: u64,
    registry: &GameDataRegistry,
    preset: &WorldPresetDef,
) -> ChunkData {
    let palette = TerrainPalette::from_registry(registry);
    let noises = TerrainNoises::new(seed);
    let params = TerrainParams::from_preset(preset);
    let cols = sample_chunk_columns(pos, registry, Some(preset), &palette, &noises);

    let chunk_min_y = pos.y * CHUNK_SIZE_I32;
    if chunk_min_y > cols.max_h.max(params.sea_level) + 32 {
        return ChunkData::new(pos);
    }

    let mut chunk = ChunkData::new(pos);
    fill_terrain_voxels(&mut chunk, pos, &cols, &palette, &noises, &params);
    place_preset_trees(&mut chunk, pos, seed, registry, preset, &palette, &noises);
    place_fixed_structure_markers(&mut chunk, pos, registry, preset, &palette, &noises);
    place_natural_biome_structures(&mut chunk, pos, seed, registry, preset, &palette, &noises);
    chunk
}
