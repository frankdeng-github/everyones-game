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

#[derive(Clone, Copy)]
struct BiomeBand {
    biome_index: usize,
    end: f64,
    mid: f64,
}

/// Collect candidate biomes sorted from lowest `base_height` to highest so adjacent noise bands
/// form natural geographic transitions (water/springs -> shore -> plains -> forest -> highlands -> peaks)
/// rather than placing high peaks next to deep water pits.
fn build_sorted_biome_bands(
    registry: &GameDataRegistry,
    preset: Option<&WorldPresetDef>,
) -> Vec<BiomeBand> {
    let biome_count = registry.biomes.len();
    if biome_count == 0 {
        return Vec::new();
    }

    let use_filter = preset.is_some_and(|p| !p.enabled_biomes.is_empty());
    let mut candidates: Vec<(usize, f64)> = Vec::with_capacity(biome_count);
    for (idx, biome) in registry.biomes.iter().enumerate() {
        if let Some(p) = preset {
            if use_filter && !p.enabled_biomes.iter().any(|k| k == &biome.key) {
                continue;
            }
        }
        let w = if preset.is_some() {
            (biome.weight as f64).max(0.0)
        } else {
            1.0
        };
        candidates.push((idx, w));
    }

    if candidates.is_empty() {
        for idx in 0..biome_count {
            candidates.push((idx, 1.0));
        }
    }

    candidates.sort_by_key(|&(idx, _)| (registry.biomes[idx].base_height, idx));

    let total_weight: f64 = candidates.iter().map(|&(_, w)| w).sum();
    let uniform = total_weight <= 0.0;
    let denom = if uniform {
        candidates.len() as f64
    } else {
        total_weight
    };

    let mut bands = Vec::with_capacity(candidates.len());
    let mut cursor = 0.0f64;
    for (i, &(biome_index, w)) in candidates.iter().enumerate() {
        let span = if uniform { 1.0 } else { w } / denom;
        let start = cursor;
        let end = if i + 1 == candidates.len() {
            1.0
        } else {
            (cursor + span).min(1.0)
        };
        if end > start {
            bands.push(BiomeBand {
                biome_index,
                end,
                mid: 0.5 * (start + end),
            });
        }
        cursor = end;
    }

    if bands.is_empty() {
        bands.push(BiomeBand {
            biome_index: candidates[0].0,
            end: 1.0,
            mid: 0.5,
        });
    }
    bands
}

fn sample_biome_elevation(
    b_norm: f64,
    bands: &[BiomeBand],
    registry: &GameDataRegistry,
) -> (usize, f64, f64) {
    if bands.is_empty() || registry.biomes.is_empty() {
        return (0, 6.0, 8.0);
    }

    let mut chosen_biome = bands.last().unwrap().biome_index;
    for band in bands {
        if b_norm < band.end {
            chosen_biome = band.biome_index;
            break;
        }
    }

    // Smoothly interpolate (base_height, height_amplitude) between neighboring biome centers
    // so biome borders form walkable foothills instead of sheer 20-block vertical walls.
    if bands.len() == 1 || b_norm <= bands[0].mid {
        let b = &registry.biomes[bands[0].biome_index];
        return (
            chosen_biome,
            b.base_height as f64,
            b.height_amplitude as f64,
        );
    }
    let last = &bands[bands.len() - 1];
    if b_norm >= last.mid {
        let b = &registry.biomes[last.biome_index];
        return (
            chosen_biome,
            b.base_height as f64,
            b.height_amplitude as f64,
        );
    }

    for pair in bands.windows(2) {
        let a = &pair[0];
        let b = &pair[1];
        if b_norm <= b.mid {
            let span = (b.mid - a.mid).max(1e-6);
            let t = smoothstep01((b_norm - a.mid) / span);
            let ba = &registry.biomes[a.biome_index];
            let bb = &registry.biomes[b.biome_index];
            let base_h = ba.base_height as f64 * (1.0 - t) + bb.base_height as f64 * t;
            let amp = ba.height_amplitude as f64 * (1.0 - t) + bb.height_amplitude as f64 * t;
            return (chosen_biome, base_h, amp);
        }
    }

    let b = &registry.biomes[chosen_biome];
    (
        chosen_biome,
        b.base_height as f64,
        b.height_amplitude as f64,
    )
}

pub fn sample_column(
    wx: i32,
    wz: i32,
    registry: &GameDataRegistry,
    preset: Option<&WorldPresetDef>,
    height_noise: &GradientNoise,
    biome_noise: &GradientNoise,
) -> ColumnSample {
    let bands = build_sorted_biome_bands(registry, preset);
    sample_column_with_bands(wx, wz, registry, preset, &bands, height_noise, biome_noise)
}

fn sample_column_with_bands(
    wx: i32,
    wz: i32,
    registry: &GameDataRegistry,
    preset: Option<&WorldPresetDef>,
    bands: &[BiomeBand],
    height_noise: &GradientNoise,
    biome_noise: &GradientNoise,
) -> ColumnSample {
    let biome_scale = preset.map(|p| p.gen.biome_scale).unwrap_or(0.008);
    let terrain_scale = preset.map(|p| p.gen.terrain_scale).unwrap_or(0.02);

    // 2-octave FBM scaled by 1.45 so Perlin's ~[-0.7, 0.7] range spans the full [0, 1) biome spectrum.
    let b_val = biome_noise.fbm2d(
        wx as f64 * biome_scale,
        wz as f64 * biome_scale,
        2,
        2.0,
        0.5,
    ) * 1.45;
    let b_norm = ((b_val + 1.0) * 0.5).clamp(0.0, 0.9999);
    let (mut biome_index, mut base_h, mut amp) = sample_biome_elevation(b_norm, bands, registry);

    // Blend region overrides into (base_h, amp) smoothly from the outer rim so non-flattened
    // mountain/pool overrides shape natural slopes rather than sheer cylindrical pillars.
    if let Some(preset) = preset {
        for ov in &preset.region_overrides {
            if ov.flatten_height.is_some() {
                continue;
            }
            let rx = ov.radius_x.max(1) as f64;
            let rz = ov.radius_z.max(1) as f64;
            let dx = (wx - ov.center_x) as f64 / rx;
            let dz = (wz - ov.center_z) as f64 / rz;
            let d = match ov.shape {
                MapRegionShape::Circle => (dx * dx + dz * dz).sqrt(),
                MapRegionShape::Rect => dx.abs().max(dz.abs()),
            };
            if d <= 1.0 {
                let w = smoothstep01(((1.0 - d) / 0.80).clamp(0.0, 1.0));
                if let Some(ref b_key) = ov.biome {
                    if let Some(idx) = registry.biomes.iter().position(|b| &b.key == b_key) {
                        let ov_b = &registry.biomes[idx];
                        base_h = base_h * (1.0 - w) + (ov_b.base_height as f64) * w;
                        amp = amp * (1.0 - w) + (ov_b.height_amplitude as f64) * w;
                        if w >= 0.45 {
                            biome_index = idx;
                        }
                    }
                }
                if ov.height_offset != 0 {
                    base_h += ov.height_offset as f64 * w;
                }
            }
        }
    }

    let tx = wx as f64 * terrain_scale;
    let tz = wz as f64 * terrain_scale;
    let rolling = height_noise.fbm2d(tx * 0.65, tz * 0.65, 3, 2.0, 0.5) * 1.35;
    let ridge_raw = 1.0 - height_noise.noise2d(tx * 0.9 + 31.7, tz * 0.9 - 19.3).abs() * 1.45;
    let ridge = ridge_raw.clamp(0.0, 1.0).powi(2);
    let mountain_factor = ((amp - 5.0) / 8.0).clamp(0.0, 1.0);
    let shaped =
        rolling * (1.0 - 0.35 * mountain_factor) + (ridge - 0.35) * (0.85 * mountain_factor);
    let mut h_f64 = base_h + shaped * amp;

    // Apply explicit flattened buildable plateaus (e.g., starter camp) last so the inner core stays level.
    if let Some(preset) = preset {
        for ov in &preset.region_overrides {
            let Some(fh) = ov.flatten_height else {
                continue;
            };
            let rx = ov.radius_x.max(1) as f64;
            let rz = ov.radius_z.max(1) as f64;
            let dx = (wx - ov.center_x) as f64 / rx;
            let dz = (wz - ov.center_z) as f64 / rz;
            let d = match ov.shape {
                MapRegionShape::Circle => (dx * dx + dz * dz).sqrt(),
                MapRegionShape::Rect => dx.abs().max(dz.abs()),
            };
            if d <= 1.0 {
                let t = if d <= 0.65 {
                    1.0
                } else {
                    smoothstep01((1.0 - d) / 0.35)
                };
                if let Some(ref b_key) = ov.biome {
                    if let Some(idx) = registry.biomes.iter().position(|b| &b.key == b_key) {
                        if t >= 0.5 {
                            biome_index = idx;
                        }
                    }
                }
                let target_h = fh as f64 + ov.height_offset as f64;
                h_f64 = h_f64 * (1.0 - t) + target_h * t;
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
    let bands = build_sorted_biome_bands(registry, preset);

    let total_cells = (size as usize) * (size as usize);
    let mut cells = Vec::with_capacity(total_cells);
    let mut heights = Vec::with_capacity(total_cells);
    let mut water_mask = Vec::with_capacity(total_cells);

    for gz in 0..size {
        let wz = origin_z + (gz as i32) * (step as i32);
        for gx in 0..size {
            let wx = origin_x + (gx as i32) * (step as i32);
            let col = sample_column_with_bands(
                wx,
                wz,
                registry,
                preset,
                &bands,
                &height_noise,
                &biome_noise,
            );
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
