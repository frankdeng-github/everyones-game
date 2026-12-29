use std::collections::HashMap;

use voxel_data::{GameDataRegistry, MapMarkerKind, StructureDef, WorldPresetDef};

use crate::chunk::{BlockId, ChunkData};
use crate::coords::{ChunkPos, CHUNK_SIZE, CHUNK_SIZE_I32};
use crate::noise::GradientNoise;
use crate::preview::sample_column;
use crate::structure::plan_structure_blocks;

const SEA_LEVEL: i32 = 0;

pub const BIOME_NOISE_SEED_OFFSET: u64 = 0x1234_5678_9ABC_DEF0;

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

pub fn generate_chunk(pos: ChunkPos, seed: u64, registry: &GameDataRegistry) -> ChunkData {
    let air = registry.block_id("air").unwrap_or(0);
    let grass = registry.block_id("grass").unwrap_or(1);
    let dirt = registry.block_id("dirt").unwrap_or(2);
    let stone = registry.block_id("stone").unwrap_or(3);
    let oak_log = registry.block_id("oak_log").unwrap_or(4);
    let oak_leaves = registry.block_id("oak_leaves").unwrap_or(5);
    let sand = registry.block_id("sand").unwrap_or(6);
    let water = registry.block_id("water").unwrap_or(7);
    let coal_ore = registry.block_id("coal_ore").unwrap_or(10);

    let height_noise = GradientNoise::new(seed);
    let biome_noise = GradientNoise::new(seed.wrapping_add(BIOME_NOISE_SEED_OFFSET));
    let cave_noise = GradientNoise::new(seed.wrapping_add(0xDEAD_BEEF_CAFE_BABE));
    let ore_noise = GradientNoise::new(seed.wrapping_add(0x0F0F_0F0F_F0F0_F0F0));

    let chunk_min_y = pos.y * CHUNK_SIZE_I32;
    let chunk_max_y = chunk_min_y + CHUNK_SIZE_I32 - 1;

    let mut heights = [[0i32; CHUNK_SIZE]; CHUNK_SIZE];
    let mut surfaces = [[grass; CHUNK_SIZE]; CHUNK_SIZE];
    let mut subsurfaces = [[dirt; CHUNK_SIZE]; CHUNK_SIZE];
    let mut deeps = [[stone; CHUNK_SIZE]; CHUNK_SIZE];
    let mut max_h = i32::MIN;

    let biome_count = registry.biomes.len();

    for lx in 0..CHUNK_SIZE {
        let wx = pos.x * CHUNK_SIZE_I32 + lx as i32;
        for lz in 0..CHUNK_SIZE {
            let wz = pos.z * CHUNK_SIZE_I32 + lz as i32;

            let col = sample_column(wx, wz, registry, None, &height_noise, &biome_noise);
            let (surf, sub, deep) = if biome_count > 0 {
                let biome = &registry.biomes[col.biome_index];
                (
                    registry.block_id(&biome.surface_block).unwrap_or(grass),
                    registry.block_id(&biome.subsurface_block).unwrap_or(dirt),
                    registry.block_id(&biome.deep_block).unwrap_or(stone),
                )
            } else {
                (grass, dirt, stone)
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

    // Fast-path: entirely above any possible terrain, water, or tree canopy
    if chunk_min_y > max_h.max(SEA_LEVEL) + 8 {
        return ChunkData::new(pos);
    }

    let mut chunk = ChunkData::new(pos);

    for lx in 0..CHUNK_SIZE {
        let wx = pos.x * CHUNK_SIZE_I32 + lx as i32;
        for lz in 0..CHUNK_SIZE {
            let wz = pos.z * CHUNK_SIZE_I32 + lz as i32;
            let h = heights[lx][lz];
            let surf = surfaces[lx][lz];
            let sub = subsurfaces[lx][lz];
            let deep = deeps[lx][lz];

            for ly in 0..CHUNK_SIZE {
                let wy = chunk_min_y + ly as i32;
                let block: BlockId = if wy <= h {
                    if wy < h - 2 && wy > -28 {
                        let cave = cave_noise.noise3d(
                            wx as f64 * 0.07,
                            wy as f64 * 0.07,
                            wz as f64 * 0.07,
                        );
                        if cave > 0.42 {
                            air
                        } else if wy == h {
                            if h <= SEA_LEVEL + 2 {
                                sand
                            } else {
                                surf
                            }
                        } else if wy >= h - 3 {
                            if h <= SEA_LEVEL + 2 {
                                sand
                            } else {
                                sub
                            }
                        } else {
                            let ore = ore_noise.noise3d(
                                wx as f64 * 0.14,
                                wy as f64 * 0.14,
                                wz as f64 * 0.14,
                            );
                            if ore > 0.48 {
                                coal_ore
                            } else {
                                deep
                            }
                        }
                    } else if wy == h {
                        if h <= SEA_LEVEL + 2 {
                            sand
                        } else {
                            surf
                        }
                    } else if wy >= h - 3 {
                        if h <= SEA_LEVEL + 2 {
                            sand
                        } else {
                            sub
                        }
                    } else {
                        deep
                    }
                } else if wy <= SEA_LEVEL {
                    water
                } else {
                    air
                };

                if block != air {
                    chunk.set(lx, ly, lz, block);
                }
            }
        }
    }

    // Deterministic oak trees (check -2..18 so border canopies overlap cleanly)
    for tx in -2i32..18 {
        let wx = pos.x * CHUNK_SIZE_I32 + tx;
        for tz in -2i32..18 {
            let wz = pos.z * CHUNK_SIZE_I32 + tz;
            let col_hash = hash_col(wx, wz, seed);
            if !col_hash.is_multiple_of(97) {
                continue;
            }
            let n = height_noise.fbm2d(wx as f64 * 0.02, wz as f64 * 0.02, 3, 2.0, 0.5);
            let h = if biome_count > 0 {
                let b_val = biome_noise.noise2d(wx as f64 * 0.008, wz as f64 * 0.008);
                let b_norm = ((b_val + 1.0) * 0.5).clamp(0.0, 0.9999);
                let b_idx = (b_norm * biome_count as f64) as usize;
                let biome = &registry.biomes[b_idx];
                biome.base_height + (n * biome.height_amplitude as f64).round() as i32
            } else {
                6 + (n * 8.0).round() as i32
            };

            if h <= SEA_LEVEL + 2 {
                continue;
            }

            let trunk_h = 4 + ((col_hash >> 8) % 2) as i32;
            let tree_top = h + trunk_h + 2;
            if tree_top < chunk_min_y || h + 1 > chunk_max_y {
                continue;
            }

            // Leaves canopy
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
                        if !(0..CHUNK_SIZE_I32).contains(&lz) {
                            continue;
                        }
                        if dx.abs() == 2 && dz.abs() == 2 {
                            continue;
                        }
                        if chunk.get(lx as usize, ly, lz as usize) == air {
                            chunk.set(lx as usize, ly, lz as usize, oak_leaves);
                        }
                    }
                }
            }

            // Trunk
            if (0..CHUNK_SIZE_I32).contains(&tx) && (0..CHUNK_SIZE_I32).contains(&tz) {
                for dy in 1..=trunk_h {
                    let wy = h + dy;
                    if wy >= chunk_min_y && wy <= chunk_max_y {
                        let ly = (wy - chunk_min_y) as usize;
                        chunk.set(tx as usize, ly, tz as usize, oak_log);
                    }
                }
            }
        }
    }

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

fn generate_chunk_preset_impl(
    pos: ChunkPos,
    seed: u64,
    registry: &GameDataRegistry,
    preset: &WorldPresetDef,
) -> ChunkData {
    let air = registry.block_id("air").unwrap_or(0);
    let grass = registry.block_id("grass").unwrap_or(1);
    let dirt = registry.block_id("dirt").unwrap_or(2);
    let stone = registry.block_id("stone").unwrap_or(3);
    let oak_log = registry.block_id("oak_log").unwrap_or(4);
    let oak_leaves = registry.block_id("oak_leaves").unwrap_or(5);
    let sand = registry.block_id("sand").unwrap_or(6);
    let water = registry.block_id("water").unwrap_or(7);
    let coal_ore = registry.block_id("coal_ore").unwrap_or(10);

    let height_noise = GradientNoise::new(seed);
    let biome_noise = GradientNoise::new(seed.wrapping_add(BIOME_NOISE_SEED_OFFSET));
    let cave_noise = GradientNoise::new(seed.wrapping_add(0xDEAD_BEEF_CAFE_BABE));
    let ore_noise = GradientNoise::new(seed.wrapping_add(0x0F0F_0F0F_F0F0_F0F0));

    let sea_level = preset.gen.sea_level;
    let enable_caves = preset.gen.enable_caves;
    let cave_threshold = preset.gen.cave_threshold as f64;
    let ore_threshold = preset.gen.ore_threshold as f64;

    let chunk_min_x = pos.x * CHUNK_SIZE_I32;
    let chunk_max_x = chunk_min_x + CHUNK_SIZE_I32 - 1;
    let chunk_min_y = pos.y * CHUNK_SIZE_I32;
    let chunk_max_y = chunk_min_y + CHUNK_SIZE_I32 - 1;
    let chunk_min_z = pos.z * CHUNK_SIZE_I32;
    let chunk_max_z = chunk_min_z + CHUNK_SIZE_I32 - 1;

    let mut heights = [[0i32; CHUNK_SIZE]; CHUNK_SIZE];
    let mut surfaces = [[grass; CHUNK_SIZE]; CHUNK_SIZE];
    let mut subsurfaces = [[dirt; CHUNK_SIZE]; CHUNK_SIZE];
    let mut deeps = [[stone; CHUNK_SIZE]; CHUNK_SIZE];
    let mut max_h = i32::MIN;

    let biome_count = registry.biomes.len();

    for lx in 0..CHUNK_SIZE {
        let wx = chunk_min_x + lx as i32;
        for lz in 0..CHUNK_SIZE {
            let wz = chunk_min_z + lz as i32;

            let col = sample_column(wx, wz, registry, Some(preset), &height_noise, &biome_noise);
            let (surf, sub, deep) = if biome_count > 0 {
                let biome = &registry.biomes[col.biome_index];
                (
                    registry.block_id(&biome.surface_block).unwrap_or(grass),
                    registry.block_id(&biome.subsurface_block).unwrap_or(dirt),
                    registry.block_id(&biome.deep_block).unwrap_or(stone),
                )
            } else {
                (grass, dirt, stone)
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

    if chunk_min_y > max_h.max(sea_level) + 32 {
        return ChunkData::new(pos);
    }

    let mut chunk = ChunkData::new(pos);

    for lx in 0..CHUNK_SIZE {
        let wx = chunk_min_x + lx as i32;
        for lz in 0..CHUNK_SIZE {
            let wz = chunk_min_z + lz as i32;
            let h = heights[lx][lz];
            let surf = surfaces[lx][lz];
            let sub = subsurfaces[lx][lz];
            let deep = deeps[lx][lz];

            for ly in 0..CHUNK_SIZE {
                let wy = chunk_min_y + ly as i32;
                let block: BlockId = if wy <= h {
                    if enable_caves && wy < h - 2 && wy > -28 {
                        let cave = cave_noise.noise3d(
                            wx as f64 * 0.07,
                            wy as f64 * 0.07,
                            wz as f64 * 0.07,
                        );
                        if cave > cave_threshold {
                            air
                        } else if wy == h {
                            if h <= sea_level + 2 {
                                sand
                            } else {
                                surf
                            }
                        } else if wy >= h - 3 {
                            if h <= sea_level + 2 {
                                sand
                            } else {
                                sub
                            }
                        } else {
                            let ore = ore_noise.noise3d(
                                wx as f64 * 0.14,
                                wy as f64 * 0.14,
                                wz as f64 * 0.14,
                            );
                            if ore > ore_threshold {
                                coal_ore
                            } else {
                                deep
                            }
                        }
                    } else if wy == h {
                        if h <= sea_level + 2 {
                            sand
                        } else {
                            surf
                        }
                    } else if wy >= h - 3 {
                        if h <= sea_level + 2 {
                            sand
                        } else {
                            sub
                        }
                    } else {
                        deep
                    }
                } else if wy <= sea_level {
                    water
                } else {
                    air
                };

                if block != air {
                    chunk.set(lx, ly, lz, block);
                }
            }
        }
    }

    // Trees
    if preset.gen.enable_trees && preset.gen.tree_multiplier > 0.0 {
        for tx in -2i32..18 {
            let wx = chunk_min_x + tx;
            for tz in -2i32..18 {
                let wz = chunk_min_z + tz;
                let col_hash = hash_col(wx, wz, seed);
                let col =
                    sample_column(wx, wz, registry, Some(preset), &height_noise, &biome_noise);
                let h = col.height;
                if h <= sea_level + 2 {
                    continue;
                }

                let (surf, tree_density) = if biome_count > 0 {
                    let biome = &registry.biomes[col.biome_index];
                    (
                        registry.block_id(&biome.surface_block).unwrap_or(grass),
                        biome.tree_density,
                    )
                } else {
                    (grass, 1.0)
                };

                if surf == sand || surf == stone {
                    continue;
                }

                let prob = ((tree_density * preset.gen.tree_multiplier).max(0.0) as f64 / 97.0)
                    .clamp(0.0, 1.0);
                let roll = ((col_hash >> 16) % 10_000) as f64 / 10_000.0;
                if roll >= prob {
                    continue;
                }

                if is_in_structure_marker_footprint(wx, wz, preset, registry) {
                    continue;
                }

                let trunk_h = 4 + ((col_hash >> 8) % 2) as i32;
                let tree_top = h + trunk_h + 2;
                if tree_top < chunk_min_y || h + 1 > chunk_max_y {
                    continue;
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
                            if !(0..CHUNK_SIZE_I32).contains(&lz) {
                                continue;
                            }
                            if dx.abs() == 2 && dz.abs() == 2 {
                                continue;
                            }
                            if chunk.get(lx as usize, ly, lz as usize) == air {
                                chunk.set(lx as usize, ly, lz as usize, oak_leaves);
                            }
                        }
                    }
                }

                if (0..CHUNK_SIZE_I32).contains(&tx) && (0..CHUNK_SIZE_I32).contains(&tz) {
                    for dy in 1..=trunk_h {
                        let wy = h + dy;
                        if wy >= chunk_min_y && wy <= chunk_max_y {
                            let ly = (wy - chunk_min_y) as usize;
                            chunk.set(tx as usize, ly, tz as usize, oak_log);
                        }
                    }
                }
            }
        }
    }

    // Fixed MapMarkerKind::Structure markers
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
                &height_noise,
                &biome_noise,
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
            &mut chunk,
            structure,
            [marker.x, origin_y, marker.z],
            registry,
            chunk_min_x,
            chunk_min_y,
            chunk_min_z,
            air,
            water,
            dirt,
            stone,
        );
    }

    // Natural biome structures on deterministic 32x32 macro-cells
    if preset.gen.enable_structures && !registry.structures.is_empty() && biome_count > 0 {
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

                let col =
                    sample_column(wx, wz, registry, Some(preset), &height_noise, &biome_noise);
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
                    &mut chunk,
                    chosen,
                    [wx, col.height + 1, wz],
                    registry,
                    chunk_min_x,
                    chunk_min_y,
                    chunk_min_z,
                    air,
                    water,
                    dirt,
                    stone,
                );
            }
        }
    }

    chunk
}
