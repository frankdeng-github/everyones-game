use serde::Serialize;
use voxel_schema::{GameDataRegistry, MapRegionShape, WorldPresetDef};

use crate::noise::GradientNoise;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct ColumnSample {
    pub height: i32,
    pub biome_index: usize,
}

#[derive(Debug, Clone, Serialize)]
pub struct PreviewBiomeInfo {
    pub key: String,
    pub name: String,
    pub color: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct MapPreviewOutput {
    pub size: u32,
    pub step: u32,
    pub origin_x: i32,
    pub origin_z: i32,
    pub sea_level: i32,
    pub biomes: Vec<PreviewBiomeInfo>,
    pub cells: Vec<u16>,
    pub heights: Vec<i16>,
    pub water_mask: Vec<u8>,
}

#[inline]
fn smoothstep01(x: f64) -> f64 {
    let t = x.clamp(0.0, 1.0);
    t * t * (3.0 - 2.0 * t)
}

fn select_biome_index(
    b_norm: f64,
    registry: &GameDataRegistry,
    preset: Option<&WorldPresetDef>,
) -> usize {
    let biome_count = registry.biomes.len();
    if biome_count == 0 {
        return 0;
    }

    let Some(preset) = preset else {
        return (b_norm * biome_count as f64) as usize;
    };

    let use_filter = !preset.enabled_biomes.is_empty();
    let mut total_weight = 0.0f64;
    let mut candidate_count = 0usize;
    let mut last_idx = 0usize;

    for (idx, biome) in registry.biomes.iter().enumerate() {
        if use_filter && !preset.enabled_biomes.iter().any(|k| k == &biome.key) {
            continue;
        }
        total_weight += (biome.weight as f64).max(0.0);
        candidate_count += 1;
        last_idx = idx;
    }

    if candidate_count == 0 {
        return (b_norm * biome_count as f64) as usize;
    }

    if total_weight <= 0.0 {
        let pick = ((b_norm * candidate_count as f64) as usize).min(candidate_count - 1);
        let mut seen = 0usize;
        for (idx, biome) in registry.biomes.iter().enumerate() {
            if use_filter && !preset.enabled_biomes.iter().any(|k| k == &biome.key) {
                continue;
            }
            if seen == pick {
                return idx;
            }
            seen += 1;
        }
        return last_idx;
    }

    let mut target = b_norm * total_weight;
    for (idx, biome) in registry.biomes.iter().enumerate() {
        if use_filter && !preset.enabled_biomes.iter().any(|k| k == &biome.key) {
            continue;
        }
        let w = (biome.weight as f64).max(0.0);
        if target < w {
            return idx;
        }
        target -= w;
    }

    last_idx
}

pub fn sample_column(
    wx: i32,
    wz: i32,
    registry: &GameDataRegistry,
    preset: Option<&WorldPresetDef>,
    height_noise: &GradientNoise,
    biome_noise: &GradientNoise,
) -> ColumnSample {
    let biome_scale = preset.map(|p| p.gen.biome_scale).unwrap_or(0.008);
    let terrain_scale = preset.map(|p| p.gen.terrain_scale).unwrap_or(0.02);

    let biome_count = registry.biomes.len();
    let mut biome_index = if biome_count > 0 {
        let b_val = biome_noise.noise2d(wx as f64 * biome_scale, wz as f64 * biome_scale);
        let b_norm = ((b_val + 1.0) * 0.5).clamp(0.0, 0.9999);
        select_biome_index(b_norm, registry, preset)
    } else {
        0
    };

    if let Some(preset) = preset {
        for ov in &preset.region_overrides {
            let rx = ov.radius_x.max(1) as f64;
            let rz = ov.radius_z.max(1) as f64;
            let dx = (wx - ov.center_x) as f64 / rx;
            let dz = (wz - ov.center_z) as f64 / rz;
            let d = match ov.shape {
                MapRegionShape::Circle => (dx * dx + dz * dz).sqrt(),
                MapRegionShape::Rect => dx.abs().max(dz.abs()),
            };
            if d <= 1.0 {
                if let Some(ref b_key) = ov.biome {
                    if let Some(idx) = registry.biomes.iter().position(|b| &b.key == b_key) {
                        biome_index = idx;
                    }
                }
            }
        }
    }

    let (base_h, amp) = if biome_count > 0 {
        let biome = &registry.biomes[biome_index];
        (biome.base_height, biome.height_amplitude)
    } else {
        (6, 8)
    };

    let n = height_noise.fbm2d(
        wx as f64 * terrain_scale,
        wz as f64 * terrain_scale,
        3,
        2.0,
        0.5,
    );
    let mut h_f64 = base_h as f64 + (n * amp as f64).round();

    if let Some(preset) = preset {
        for ov in &preset.region_overrides {
            let rx = ov.radius_x.max(1) as f64;
            let rz = ov.radius_z.max(1) as f64;
            let dx = (wx - ov.center_x) as f64 / rx;
            let dz = (wz - ov.center_z) as f64 / rz;
            let d = match ov.shape {
                MapRegionShape::Circle => (dx * dx + dz * dz).sqrt(),
                MapRegionShape::Rect => dx.abs().max(dz.abs()),
            };
            if d <= 1.0 {
                let t = if d <= 0.75 {
                    1.0
                } else {
                    smoothstep01((1.0 - d) / 0.25)
                };
                if ov.height_offset != 0 {
                    h_f64 += ov.height_offset as f64 * t;
                }
                if let Some(fh) = ov.flatten_height {
                    h_f64 = h_f64 * (1.0 - t) + (fh as f64) * t;
                }
            }
        }
    }

    ColumnSample {
        height: h_f64.round() as i32,
        biome_index,
    }
}

pub fn generate_map_preview(
    registry: &GameDataRegistry,
    preset: Option<&WorldPresetDef>,
    center_x: i32,
    center_z: i32,
    size: u32,
    step: u32,
) -> MapPreviewOutput {
    let size = size.clamp(16, 256);
    let step = step.clamp(1, 16);
    let seed = preset.map(|p| p.seed).unwrap_or(0);
    let sea_level = preset.map(|p| p.gen.sea_level).unwrap_or(0);

    let half_span = ((size as i32) * (step as i32)) / 2;
    let origin_x = center_x - half_span;
    let origin_z = center_z - half_span;

    let height_noise = GradientNoise::new(seed);
    let biome_noise = GradientNoise::new(seed.wrapping_add(crate::BIOME_NOISE_SEED_OFFSET));

    let total_cells = (size as usize) * (size as usize);
    let mut cells = Vec::with_capacity(total_cells);
    let mut heights = Vec::with_capacity(total_cells);
    let mut water_mask = Vec::with_capacity(total_cells);

    for gz in 0..size {
        let wz = origin_z + (gz as i32) * (step as i32);
        for gx in 0..size {
            let wx = origin_x + (gx as i32) * (step as i32);
            let col = sample_column(wx, wz, registry, preset, &height_noise, &biome_noise);
            cells.push(col.biome_index as u16);
            heights.push(col.height.clamp(i16::MIN as i32, i16::MAX as i32) as i16);
            water_mask.push(if col.height <= sea_level { 1 } else { 0 });
        }
    }

    let biomes = registry
        .biomes
        .iter()
        .map(|b| PreviewBiomeInfo {
            key: b.key.clone(),
            name: b.name.clone(),
            color: b.map_color.clone(),
        })
        .collect();

    MapPreviewOutput {
        size,
        step,
        origin_x,
        origin_z,
        sea_level,
        biomes,
        cells,
        heights,
        water_mask,
    }
}
