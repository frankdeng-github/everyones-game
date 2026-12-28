use voxel_data::GameDataRegistry;

use crate::chunk::{BlockId, ChunkData};
use crate::coords::{ChunkPos, CHUNK_SIZE, CHUNK_SIZE_I32};
use crate::noise::GradientNoise;

const SEA_LEVEL: i32 = 0;

pub struct TerrainGenerator;

impl TerrainGenerator {
    pub fn generate_chunk(seed: u64, pos: ChunkPos, registry: &GameDataRegistry) -> ChunkData {
        generate_chunk(pos, seed, registry)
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
    let biome_noise = GradientNoise::new(seed.wrapping_add(0x1234_5678_9ABC_DEF0));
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

            let (base_h, amp, surf, sub, deep) = if biome_count > 0 {
                let b_val = biome_noise.noise2d(wx as f64 * 0.008, wz as f64 * 0.008);
                let b_norm = ((b_val + 1.0) * 0.5).clamp(0.0, 0.9999);
                let b_idx = (b_norm * biome_count as f64) as usize;
                let biome = &registry.biomes[b_idx];
                (
                    biome.base_height,
                    biome.height_amplitude,
                    registry.block_id(&biome.surface_block).unwrap_or(grass),
                    registry.block_id(&biome.subsurface_block).unwrap_or(dirt),
                    registry.block_id(&biome.deep_block).unwrap_or(stone),
                )
            } else {
                (6, 8, grass, dirt, stone)
            };

            let n = height_noise.fbm2d(wx as f64 * 0.02, wz as f64 * 0.02, 3, 2.0, 0.5);
            let h = base_h + (n * amp as f64).round() as i32;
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
