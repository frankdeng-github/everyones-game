use std::collections::{BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};

use thiserror::Error;

use crate::pack::DataPackLoader;
use crate::resource_id::ResourceId;
use crate::tags::{resolve_kind, TagKind, TagRegistry};
use crate::types::{
    BiomeDef, BlockComponent, BlockDef, EntityDef, ItemDef, RecipeDef, RecipeIngredient,
    SoundGroupDef, StructureDef, WorldPresetDef,
};
use crate::visual_profile::VisualProfileDef;

#[derive(Debug, Error)]
pub enum DataError {
    #[error("I/O error reading {path}: {source}")]
    Io {
        path: String,
        #[source]
        source: std::io::Error,
    },
    #[error("JSON parse error in {path}: {source}")]
    Json {
        path: String,
        #[source]
        source: serde_json::Error,
    },
    #[error("Block IDs must be sequential starting from 0; expected {expected}, got {got}")]
    NonSequentialBlockId { expected: usize, got: u16 },
    #[error("Duplicate key '{key}' in {kind}")]
    DuplicateKey { kind: &'static str, key: String },
    #[error("Missing reference '{target}' from {from}")]
    MissingReference { from: String, target: String },
    #[error("Invalid ResourceId '{raw}': {reason}")]
    InvalidResourceId { raw: String, reason: String },
    #[error("Cyclic tag reference in {kind}: '{tag}'")]
    CyclicTag { kind: &'static str, tag: String },
    #[error("Unsupported data pack format version {version} in {path}")]
    UnsupportedPackVersion { path: String, version: u32 },
    #[error("Invalid structure '{key}': {reason}")]
    InvalidStructure { key: String, reason: String },
    #[error("Invalid visual_profile: {reason}")]
    InvalidVisualProfile { reason: String },
    #[error("Invalid value for {subject}.{field}: {reason}")]
    InvalidValue {
        subject: String,
        field: &'static str,
        reason: String,
    },
    #[error("Recipe arbitrage cycle detected: {detail}")]
    RecipeArbitrage { detail: String },
}

fn check_f32_range(
    subject: &str,
    field: &'static str,
    val: f32,
    min: f32,
    max: f32,
) -> Result<(), DataError> {
    if !val.is_finite() || val < min || val > max {
        return Err(DataError::InvalidValue {
            subject: subject.to_string(),
            field,
            reason: format!("expected finite value in [{min}, {max}], got {val}"),
        });
    }
    Ok(())
}

fn check_f32_gt(
    subject: &str,
    field: &'static str,
    val: f32,
    min_exclusive: f32,
    max: f32,
) -> Result<(), DataError> {
    if !val.is_finite() || val <= min_exclusive || val > max {
        return Err(DataError::InvalidValue {
            subject: subject.to_string(),
            field,
            reason: format!("expected finite value in ({min_exclusive}, {max}], got {val}"),
        });
    }
    Ok(())
}

fn check_f64_gt(
    subject: &str,
    field: &'static str,
    val: f64,
    min_exclusive: f64,
    max: f64,
) -> Result<(), DataError> {
    if !val.is_finite() || val <= min_exclusive || val > max {
        return Err(DataError::InvalidValue {
            subject: subject.to_string(),
            field,
            reason: format!("expected finite value in ({min_exclusive}, {max}], got {val}"),
        });
    }
    Ok(())
}

fn validate_block_values(b: &BlockDef) -> Result<(), DataError> {
    let subj = format!("block:{}", b.key);
    check_f32_range(&subj, "hardness", b.hardness, 0.0, 100.0)?;
    if b.light_emission > 15 {
        return Err(DataError::InvalidValue {
            subject: subj,
            field: "light_emission",
            reason: format!("expected 0..=15, got {}", b.light_emission),
        });
    }
    check_f32_gt(&subj, "slipperiness", b.slipperiness, 0.0, 1.0)?;
    if b.min_harvest_tier > 10 {
        return Err(DataError::InvalidValue {
            subject: subj,
            field: "min_harvest_tier",
            reason: format!("expected 0..=10, got {}", b.min_harvest_tier),
        });
    }
    for comp in &b.components {
        match comp {
            BlockComponent::Solid {
                hardness,
                blast_resistance,
            } => {
                check_f32_range(&subj, "components.solid.hardness", *hardness, 0.0, 100.0)?;
                check_f32_range(
                    &subj,
                    "components.solid.blast_resistance",
                    *blast_resistance,
                    0.0,
                    10_000.0,
                )?;
            }
            BlockComponent::LightEmitter { level } if *level > 15 => {
                return Err(DataError::InvalidValue {
                    subject: subj,
                    field: "components.light_emitter.level",
                    reason: format!("expected 0..=15, got {level}"),
                });
            }
            BlockComponent::LootDrop { count, .. } if *count == 0 => {
                return Err(DataError::InvalidValue {
                    subject: subj,
                    field: "components.loot_drop.count",
                    reason: "expected >= 1, got 0".to_string(),
                });
            }
            BlockComponent::Container { slots, .. } if *slots == 0 || *slots > 256 => {
                return Err(DataError::InvalidValue {
                    subject: subj,
                    field: "components.container.slots",
                    reason: format!("expected 1..=256, got {slots}"),
                });
            }
            BlockComponent::Tickable { interval_ticks, .. } if *interval_ticks == 0 => {
                return Err(DataError::InvalidValue {
                    subject: subj,
                    field: "components.tickable.interval_ticks",
                    reason: "expected >= 1, got 0".to_string(),
                });
            }
            _ => {}
        }
    }
    Ok(())
}

fn validate_item_values(item: &ItemDef) -> Result<(), DataError> {
    let subj = format!("item:{}", item.key);
    if item.max_stack == 0 || item.max_stack > 999 {
        return Err(DataError::InvalidValue {
            subject: subj,
            field: "max_stack",
            reason: format!("expected 1..=999, got {}", item.max_stack),
        });
    }
    check_f32_range(&subj, "attack_damage", item.attack_damage, 0.0, 1000.0)?;
    check_f32_gt(&subj, "attack_speed", item.attack_speed, 0.0, 20.0)?;
    check_f32_range(&subj, "heal_amount", item.heal_amount, 0.0, 1000.0)?;
    check_f32_gt(&subj, "mining_speed", item.mining_speed, 0.0, 100.0)?;
    if item.harvest_tier > 10 {
        return Err(DataError::InvalidValue {
            subject: subj,
            field: "harvest_tier",
            reason: format!("expected 0..=10, got {}", item.harvest_tier),
        });
    }
    if item.food_hunger > 100 {
        return Err(DataError::InvalidValue {
            subject: subj,
            field: "food_hunger",
            reason: format!("expected 0..=100, got {}", item.food_hunger),
        });
    }
    check_f32_range(&subj, "food_saturation", item.food_saturation, 0.0, 100.0)?;
    Ok(())
}

fn validate_biome_values(biome: &BiomeDef) -> Result<(), DataError> {
    let subj = format!("biome:{}", biome.key);
    if biome.height_amplitude < 0 || biome.height_amplitude > 128 {
        return Err(DataError::InvalidValue {
            subject: subj,
            field: "height_amplitude",
            reason: format!("expected 0..=128, got {}", biome.height_amplitude),
        });
    }
    check_f32_gt(&subj, "weight", biome.weight, 0.0, 100.0)?;
    check_f32_range(&subj, "tree_density", biome.tree_density, 0.0, 10.0)?;
    check_f32_range(&subj, "structure_chance", biome.structure_chance, 0.0, 1.0)?;
    Ok(())
}

fn validate_entity_values(e: &EntityDef) -> Result<(), DataError> {
    let subj = format!("entity:{}", e.key);
    check_f32_gt(&subj, "max_hp", e.max_hp, 0.0, 10_000.0)?;
    check_f32_range(&subj, "move_speed", e.move_speed, 0.0, 30.0)?;
    check_f32_gt(&subj, "width", e.width, 0.0, 16.0)?;
    check_f32_gt(&subj, "height", e.height, 0.0, 32.0)?;
    check_f32_range(&subj, "attack_damage", e.attack_damage, 0.0, 1000.0)?;
    check_f32_range(&subj, "attack_range", e.attack_range, 0.0, 64.0)?;
    check_f32_range(&subj, "attack_cooldown", e.attack_cooldown, 0.05, 60.0)?;
    check_f32_range(&subj, "aggro_range", e.aggro_range, 0.0, 128.0)?;
    for drop in &e.drops {
        if drop.max_count == 0 {
            return Err(DataError::InvalidValue {
                subject: subj.clone(),
                field: "drops.max_count",
                reason: format!("drop '{}' max_count must be >= 1", drop.item),
            });
        }
        if drop.min_count > drop.max_count {
            return Err(DataError::InvalidValue {
                subject: subj.clone(),
                field: "drops.min_count",
                reason: format!(
                    "drop '{}' min_count ({}) > max_count ({})",
                    drop.item, drop.min_count, drop.max_count
                ),
            });
        }
        check_f32_range(&subj, "drops.chance", drop.chance, 0.0, 1.0)?;
    }
    if let Some(rules) = &e.spawn_rules {
        if rules.min_group == 0 {
            return Err(DataError::InvalidValue {
                subject: subj,
                field: "spawn_rules.min_group",
                reason: "expected >= 1, got 0".to_string(),
            });
        }
        if rules.min_group > rules.max_group {
            return Err(DataError::InvalidValue {
                subject: subj,
                field: "spawn_rules.min_group",
                reason: format!(
                    "min_group ({}) > max_group ({})",
                    rules.min_group, rules.max_group
                ),
            });
        }
        if rules.max_nearby > 64 {
            return Err(DataError::InvalidValue {
                subject: subj,
                field: "spawn_rules.max_nearby",
                reason: format!("expected 0..=64, got {}", rules.max_nearby),
            });
        }
    }
    Ok(())
}

fn validate_map_values(m: &WorldPresetDef) -> Result<(), DataError> {
    let subj = format!("map:{}", m.key);
    check_f32_range(&subj, "gen.cave_threshold", m.gen.cave_threshold, 0.0, 1.0)?;
    check_f32_range(&subj, "gen.ore_threshold", m.gen.ore_threshold, 0.0, 1.0)?;
    check_f64_gt(&subj, "gen.biome_scale", m.gen.biome_scale, 0.0, 1.0)?;
    check_f64_gt(&subj, "gen.terrain_scale", m.gen.terrain_scale, 0.0, 1.0)?;
    check_f32_range(
        &subj,
        "gen.tree_multiplier",
        m.gen.tree_multiplier,
        0.0,
        10.0,
    )?;
    for ov in &m.region_overrides {
        if ov.radius_x < 0 || ov.radius_z < 0 {
            return Err(DataError::InvalidValue {
                subject: format!("map:{}/region:{}", m.key, ov.id),
                field: "radius",
                reason: format!(
                    "expected non-negative radius_x/radius_z, got ({}, {})",
                    ov.radius_x, ov.radius_z
                ),
            });
        }
    }
    Ok(())
}

fn validate_recipe_values(r: &RecipeDef) -> Result<(), DataError> {
    let subj = format!("recipe:{}", r.key);
    if r.inputs.is_empty() {
        return Err(DataError::InvalidValue {
            subject: subj,
            field: "inputs",
            reason: "recipe must have at least one input".to_string(),
        });
    }
    for ing in &r.inputs {
        if ing.count == 0 {
            return Err(DataError::InvalidValue {
                subject: subj,
                field: "inputs.count",
                reason: format!("ingredient '{}' count must be >= 1", ing.item),
            });
        }
    }
    if r.output.count == 0 {
        return Err(DataError::InvalidValue {
            subject: subj,
            field: "output.count",
            reason: format!("output '{}' count must be >= 1", r.output.item),
        });
    }
    Ok(())
}

fn check_recipe_arbitrage(
    recipes: &[RecipeDef],
    item_ids: &[ResourceId],
    item_by_rid: &HashMap<ResourceId, usize>,
    tags: &TagRegistry,
) -> Result<(), DataError> {
    let n = item_ids.len();
    if n == 0 || recipes.is_empty() {
        return Ok(());
    }
    // Single-input conversion edges (u -> v) with log-gain ln(out_count / in_count).
    // Any cycle with sum(log_gain) > eps implies infinite free item duplication.
    let mut edges: Vec<(usize, usize, f64, &str)> = Vec::new();
    for r in recipes {
        if r.inputs.len() != 1 {
            continue;
        }
        let ing = &r.inputs[0];
        let out_rid = ResourceId::parse(&r.output.item)?;
        let Some(&v) = item_by_rid.get(&out_rid) else {
            continue;
        };
        let log_gain = (r.output.count as f64 / ing.count as f64).ln();
        if let Some(tag_raw) = ing.item.strip_prefix('#') {
            let tag_rid = ResourceId::parse_tag(tag_raw)?;
            for (u, item_rid) in item_ids.iter().enumerate() {
                if tags.contains(TagKind::Item, &tag_rid, item_rid) {
                    edges.push((u, v, log_gain, r.key.as_str()));
                }
            }
        } else {
            let in_rid = ResourceId::parse(&ing.item)?;
            if let Some(&u) = item_by_rid.get(&in_rid) {
                edges.push((u, v, log_gain, r.key.as_str()));
            }
        }
    }
    if edges.is_empty() {
        return Ok(());
    }
    // Bellman-Ford maximizing log-gain from all vertices simultaneously (init = 0.0).
    let mut best = vec![0.0_f64; n];
    const EPS: f64 = 1e-6;
    for iter in 0..n {
        let mut updated = false;
        for &(u, v, gain, rkey) in &edges {
            let cand = best[u] + gain;
            if cand > best[v] + EPS {
                if iter + 1 == n {
                    return Err(DataError::RecipeArbitrage {
                        detail: format!(
                            "infinite duplication cycle involving recipe '{}' ({} -> {})",
                            rkey, item_ids[u], item_ids[v]
                        ),
                    });
                }
                best[v] = cand;
                updated = true;
            }
        }
        if !updated {
            break;
        }
    }
    Ok(())
}

#[derive(Debug, Clone)]
pub struct GameDataRegistry {
    pub blocks: Vec<BlockDef>,
    pub block_by_key: HashMap<String, u16>,
    pub block_ids: Vec<ResourceId>,
    pub block_by_rid: HashMap<ResourceId, u16>,
    pub items: Vec<ItemDef>,
    pub item_by_key: HashMap<String, usize>,
    pub item_ids: Vec<ResourceId>,
    pub item_by_rid: HashMap<ResourceId, usize>,
    pub recipes: Vec<RecipeDef>,
    pub recipe_by_key: HashMap<String, usize>,
    pub recipe_ids: Vec<ResourceId>,
    pub recipe_by_rid: HashMap<ResourceId, usize>,
    pub biomes: Vec<BiomeDef>,
    pub biome_by_key: HashMap<String, usize>,
    pub biome_ids: Vec<ResourceId>,
    pub biome_by_rid: HashMap<ResourceId, usize>,
    pub entities: Vec<EntityDef>,
    pub entity_by_key: HashMap<String, usize>,
    pub entity_ids: Vec<ResourceId>,
    pub entity_by_rid: HashMap<ResourceId, usize>,
    pub structures: Vec<StructureDef>,
    pub structure_by_key: HashMap<String, usize>,
    pub maps: Vec<WorldPresetDef>,
    pub map_by_key: HashMap<String, usize>,
    pub sound_groups: Vec<SoundGroupDef>,
    pub sound_group_by_key: HashMap<String, usize>,
    pub sound_group_ids: Vec<ResourceId>,
    pub sound_group_by_rid: HashMap<ResourceId, usize>,
    pub active_map: String,
    pub visual_profile: VisualProfileDef,
    pub tags: TagRegistry,
    pub texture_layers: Vec<String>,
    pub texture_layer_by_name: HashMap<String, u16>,
}

impl GameDataRegistry {
    pub fn load_from_dir(dir: &Path) -> Result<Self, DataError> {
        DataPackLoader::load(dir, &[])
    }

    pub fn load_with_packs(base_dir: &Path, overlay_dirs: &[PathBuf]) -> Result<Self, DataError> {
        DataPackLoader::load(base_dir, overlay_dirs)
    }

    #[allow(clippy::too_many_arguments)]
    pub(crate) fn from_raw_v2(
        mut blocks: Vec<BlockDef>,
        items: Vec<ItemDef>,
        recipes: Vec<RecipeDef>,
        biomes: Vec<BiomeDef>,
        entities: Vec<EntityDef>,
        structures: Vec<StructureDef>,
        maps: Vec<WorldPresetDef>,
        sound_groups: Vec<SoundGroupDef>,
        active_map: String,
        raw_block_tags: HashMap<ResourceId, Vec<String>>,
        raw_item_tags: HashMap<ResourceId, Vec<String>>,
        raw_biome_tags: HashMap<ResourceId, Vec<String>>,
        raw_entity_tags: HashMap<ResourceId, Vec<String>>,
    ) -> Result<Self, DataError> {
        let mut sound_group_by_key = HashMap::with_capacity(sound_groups.len());
        let mut sound_group_ids = Vec::with_capacity(sound_groups.len());
        let mut sound_group_by_rid = HashMap::with_capacity(sound_groups.len());
        for (idx, sg) in sound_groups.iter().enumerate() {
            let rid = sg.resource_id()?;
            if sound_group_by_rid.insert(rid.clone(), idx).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "sound_groups",
                    key: rid.to_string(),
                });
            }
            sound_group_by_key.insert(sg.key.clone(), idx);
            sound_group_by_key.insert(rid.short_key().to_string(), idx);
            sound_group_ids.push(rid);
        }
        let mut block_by_key = HashMap::with_capacity(blocks.len());
        let mut block_ids = Vec::with_capacity(blocks.len());
        let mut block_by_rid = HashMap::with_capacity(blocks.len());
        let mut valid_block_rids = HashSet::with_capacity(blocks.len());
        let mut tex_set = BTreeSet::new();

        for (idx, b) in blocks.iter_mut().enumerate() {
            b.normalize_components();
            validate_block_values(b)?;
            if b.id as usize != idx {
                return Err(DataError::NonSequentialBlockId {
                    expected: idx,
                    got: b.id,
                });
            }
            let rid = b.resource_id()?;
            if block_by_rid.insert(rid.clone(), b.id).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "blocks",
                    key: rid.to_string(),
                });
            }
            block_by_key.insert(b.key.clone(), b.id);
            block_by_key.insert(rid.short_key().to_string(), b.id);
            valid_block_rids.insert(rid.clone());
            block_ids.push(rid);
            if b.id != 0 {
                tex_set.insert(b.textures.top.clone());
                tex_set.insert(b.textures.side.clone());
                tex_set.insert(b.textures.bottom.clone());
            }
        }

        let mut item_by_key = HashMap::with_capacity(items.len());
        let mut item_ids = Vec::with_capacity(items.len());
        let mut item_by_rid = HashMap::with_capacity(items.len());
        let mut valid_item_rids = HashSet::with_capacity(items.len());

        for (idx, item) in items.iter().enumerate() {
            validate_item_values(item)?;
            let rid = item.resource_id()?;
            if item_by_rid.insert(rid.clone(), idx).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "items",
                    key: rid.to_string(),
                });
            }
            item_by_key.insert(item.key.clone(), idx);
            item_by_key.insert(rid.short_key().to_string(), idx);
            valid_item_rids.insert(rid.clone());
            item_ids.push(rid);
            if let Some(block_key) = &item.place_block {
                let target_rid = ResourceId::parse(block_key)?;
                if !block_by_rid.contains_key(&target_rid) {
                    return Err(DataError::MissingReference {
                        from: format!("item:{}", item.key),
                        target: format!("block:{block_key}"),
                    });
                }
            }
        }

        for b in &blocks {
            if let Some(drop) = &b.drop_item {
                let target_rid = ResourceId::parse(drop)?;
                if !item_by_rid.contains_key(&target_rid) {
                    return Err(DataError::MissingReference {
                        from: format!("block:{}", b.key),
                        target: format!("item:{drop}"),
                    });
                }
            }
            if !sound_groups.is_empty() {
                if let Some(sg) = b
                    .sound_group
                    .as_deref()
                    .map(str::trim)
                    .filter(|s| !s.is_empty())
                {
                    let sg_rid = ResourceId::parse(sg)?;
                    if !sound_group_by_rid.contains_key(&sg_rid) {
                        return Err(DataError::MissingReference {
                            from: format!("block:{}", b.key),
                            target: format!("sound_group:{sg}"),
                        });
                    }
                }
            }
        }

        let mut biome_by_key = HashMap::with_capacity(biomes.len());
        let mut biome_ids = Vec::with_capacity(biomes.len());
        let mut biome_by_rid = HashMap::with_capacity(biomes.len());
        let mut valid_biome_rids = HashSet::with_capacity(biomes.len());

        for (idx, biome) in biomes.iter().enumerate() {
            validate_biome_values(biome)?;
            let rid = biome.resource_id()?;
            if biome_by_rid.insert(rid.clone(), idx).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "biomes",
                    key: rid.to_string(),
                });
            }
            biome_by_key.insert(biome.key.clone(), idx);
            biome_by_key.insert(rid.short_key().to_string(), idx);
            valid_biome_rids.insert(rid.clone());
            biome_ids.push(rid);
            for blk in [
                &biome.surface_block,
                &biome.subsurface_block,
                &biome.deep_block,
            ] {
                let target_rid = ResourceId::parse(blk)?;
                if !block_by_rid.contains_key(&target_rid) {
                    return Err(DataError::MissingReference {
                        from: format!("biome:{}", biome.key),
                        target: format!("block:{blk}"),
                    });
                }
            }
        }

        let mut entity_by_key = HashMap::with_capacity(entities.len());
        let mut entity_ids = Vec::with_capacity(entities.len());
        let mut entity_by_rid = HashMap::with_capacity(entities.len());
        let mut valid_entity_rids = HashSet::with_capacity(entities.len());

        for (idx, e) in entities.iter().enumerate() {
            validate_entity_values(e)?;
            let rid = e.resource_id()?;
            if entity_by_rid.insert(rid.clone(), idx).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "entities",
                    key: rid.to_string(),
                });
            }
            entity_by_key.insert(e.key.clone(), idx);
            entity_by_key.insert(rid.short_key().to_string(), idx);
            valid_entity_rids.insert(rid.clone());
            entity_ids.push(rid);

            for drop in &e.drops {
                let drop_rid = ResourceId::parse(&drop.item)?;
                if !item_by_rid.contains_key(&drop_rid) {
                    return Err(DataError::MissingReference {
                        from: format!("entity:{}", e.key),
                        target: format!("item:{}", drop.item),
                    });
                }
            }
            if let Some(rules) = &e.spawn_rules {
                for bkey in &rules.biomes {
                    let b_rid = ResourceId::parse(bkey)?;
                    if !biome_by_rid.contains_key(&b_rid) {
                        return Err(DataError::MissingReference {
                            from: format!("entity:{}", e.key),
                            target: format!("biome:{bkey}"),
                        });
                    }
                }
            }
        }

        let mut structure_by_key = HashMap::with_capacity(structures.len());
        let mut valid_structure_rids = HashSet::with_capacity(structures.len());
        for (idx, st) in structures.iter().enumerate() {
            let rid = st.resource_id()?;
            if !valid_structure_rids.insert(rid.clone()) {
                return Err(DataError::DuplicateKey {
                    kind: "structures",
                    key: rid.to_string(),
                });
            }
            let [w, h, d] = st.size;
            if w == 0 || h == 0 || d == 0 || w > 32 || h > 32 || d > 32 {
                return Err(DataError::InvalidStructure {
                    key: st.key.clone(),
                    reason: format!("size {:?} must be 1..=32 on each axis", st.size),
                });
            }
            if st.layers.len() != h as usize {
                return Err(DataError::InvalidStructure {
                    key: st.key.clone(),
                    reason: format!("expected {} Y layers, got {}", h, st.layers.len()),
                });
            }
            for (y, layer) in st.layers.iter().enumerate() {
                if layer.len() != d as usize {
                    return Err(DataError::InvalidStructure {
                        key: st.key.clone(),
                        reason: format!("layer {y} expected {d} rows, got {}", layer.len()),
                    });
                }
                for (z, row) in layer.iter().enumerate() {
                    if row.chars().count() != w as usize {
                        return Err(DataError::InvalidStructure {
                            key: st.key.clone(),
                            reason: format!(
                                "layer {y} row {z} expected {w} chars, got {}",
                                row.chars().count()
                            ),
                        });
                    }
                }
            }
            for (sym, blk_key) in &st.palette {
                if sym.chars().count() != 1 {
                    return Err(DataError::InvalidStructure {
                        key: st.key.clone(),
                        reason: format!("palette key '{sym}' must be a single character"),
                    });
                }
                let blk_rid = ResourceId::parse(blk_key)?;
                if !block_by_rid.contains_key(&blk_rid) {
                    return Err(DataError::MissingReference {
                        from: format!("structure:{}", st.key),
                        target: format!("block:{blk_key}"),
                    });
                }
            }
            for bkey in &st.biomes {
                let b_rid = ResourceId::parse(bkey)?;
                if !biome_by_rid.contains_key(&b_rid) {
                    return Err(DataError::MissingReference {
                        from: format!("structure:{}", st.key),
                        target: format!("biome:{bkey}"),
                    });
                }
            }
            structure_by_key.insert(st.key.clone(), idx);
            structure_by_key.insert(rid.short_key().to_string(), idx);
        }

        let mut map_by_key = HashMap::with_capacity(maps.len());
        let mut valid_map_rids = HashSet::with_capacity(maps.len());
        for (idx, m) in maps.iter().enumerate() {
            validate_map_values(m)?;
            let rid = m.resource_id()?;
            if !valid_map_rids.insert(rid.clone()) {
                return Err(DataError::DuplicateKey {
                    kind: "maps",
                    key: rid.to_string(),
                });
            }
            for bkey in &m.enabled_biomes {
                let b_rid = ResourceId::parse(bkey)?;
                if !biome_by_rid.contains_key(&b_rid) {
                    return Err(DataError::MissingReference {
                        from: format!("map:{}", m.key),
                        target: format!("biome:{bkey}"),
                    });
                }
            }
            for ov in &m.region_overrides {
                if let Some(bkey) = &ov.biome {
                    let b_rid = ResourceId::parse(bkey)?;
                    if !biome_by_rid.contains_key(&b_rid) {
                        return Err(DataError::MissingReference {
                            from: format!("map:{}/region:{}", m.key, ov.id),
                            target: format!("biome:{bkey}"),
                        });
                    }
                }
            }
            for mk in &m.markers {
                if let Some(ekey) = &mk.entity_key {
                    let e_rid = ResourceId::parse(ekey)?;
                    if !entity_by_rid.contains_key(&e_rid) {
                        return Err(DataError::MissingReference {
                            from: format!("map:{}/marker:{}", m.key, mk.id),
                            target: format!("entity:{ekey}"),
                        });
                    }
                }
                if let Some(skey) = &mk.structure_key {
                    let s_rid = ResourceId::parse(skey)?;
                    if !valid_structure_rids.contains(&s_rid) {
                        return Err(DataError::MissingReference {
                            from: format!("map:{}/marker:{}", m.key, mk.id),
                            target: format!("structure:{skey}"),
                        });
                    }
                }
            }
            map_by_key.insert(m.key.clone(), idx);
            map_by_key.insert(rid.short_key().to_string(), idx);
        }

        let tags = TagRegistry::from_resolved(
            resolve_kind(TagKind::Block, &raw_block_tags, &valid_block_rids)?,
            resolve_kind(TagKind::Item, &raw_item_tags, &valid_item_rids)?,
            resolve_kind(TagKind::Biome, &raw_biome_tags, &valid_biome_rids)?,
            resolve_kind(TagKind::Entity, &raw_entity_tags, &valid_entity_rids)?,
        );

        let mut recipe_by_key = HashMap::with_capacity(recipes.len());
        let mut recipe_ids = Vec::with_capacity(recipes.len());
        let mut recipe_by_rid = HashMap::with_capacity(recipes.len());

        for (idx, r) in recipes.iter().enumerate() {
            validate_recipe_values(r)?;
            let rid = r.resource_id()?;
            if recipe_by_rid.insert(rid.clone(), idx).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "recipes",
                    key: rid.to_string(),
                });
            }
            recipe_by_key.insert(r.key.clone(), idx);
            recipe_by_key.insert(rid.short_key().to_string(), idx);
            recipe_ids.push(rid);

            for ing in &r.inputs {
                if let Some(tag_raw) = ing.item.strip_prefix('#') {
                    let tag_rid = ResourceId::parse_tag(tag_raw)?;
                    if !tags.has_tag(TagKind::Item, &tag_rid) {
                        return Err(DataError::MissingReference {
                            from: format!("recipe:{}", r.key),
                            target: format!("item_tag:#{tag_rid}"),
                        });
                    }
                } else {
                    let target_rid = ResourceId::parse(&ing.item)?;
                    if !item_by_rid.contains_key(&target_rid) {
                        return Err(DataError::MissingReference {
                            from: format!("recipe:{}", r.key),
                            target: format!("item:{}", ing.item),
                        });
                    }
                }
            }
            let out_rid = ResourceId::parse(&r.output.item)?;
            if !item_by_rid.contains_key(&out_rid) {
                return Err(DataError::MissingReference {
                    from: format!("recipe:{}", r.key),
                    target: format!("item:{}", r.output.item),
                });
            }
        }

        check_recipe_arbitrage(&recipes, &item_ids, &item_by_rid, &tags)?;

        let texture_layers: Vec<String> = tex_set.into_iter().collect();
        let mut texture_layer_by_name = HashMap::with_capacity(texture_layers.len());
        for (idx, name) in texture_layers.iter().enumerate() {
            texture_layer_by_name.insert(name.clone(), idx as u16);
        }

        Ok(Self {
            blocks,
            block_by_key,
            block_ids,
            block_by_rid,
            items,
            item_by_key,
            item_ids,
            item_by_rid,
            recipes,
            recipe_by_key,
            recipe_ids,
            recipe_by_rid,
            biomes,
            biome_by_key,
            biome_ids,
            biome_by_rid,
            entities,
            entity_by_key,
            entity_ids,
            entity_by_rid,
            structures,
            structure_by_key,
            maps,
            map_by_key,
            sound_groups,
            sound_group_by_key,
            sound_group_ids,
            sound_group_by_rid,
            active_map,
            visual_profile: VisualProfileDef::default(),
            tags,
            texture_layers,
            texture_layer_by_name,
        })
    }

    #[inline]
    pub fn block(&self, id: u16) -> Option<&BlockDef> {
        self.blocks.get(id as usize)
    }

    #[inline]
    pub fn block_id(&self, key: &str) -> Option<u16> {
        if let Some(&id) = self.block_by_key.get(key) {
            return Some(id);
        }
        ResourceId::parse(key)
            .ok()
            .and_then(|rid| self.block_by_rid.get(&rid).copied())
    }

    #[inline]
    pub fn block_id_by_rid(&self, rid: &ResourceId) -> Option<u16> {
        self.block_by_rid.get(rid).copied()
    }

    #[inline]
    pub fn block_resource_id(&self, id: u16) -> Option<&ResourceId> {
        self.block_ids.get(id as usize)
    }

    pub fn item_by_id(&self, key: &str) -> Option<&ItemDef> {
        if let Some(&idx) = self.item_by_key.get(key) {
            return self.items.get(idx);
        }
        ResourceId::parse(key)
            .ok()
            .and_then(|rid| self.item_by_rid.get(&rid).copied())
            .and_then(|idx| self.items.get(idx))
    }

    pub fn recipe_by_id(&self, key: &str) -> Option<&RecipeDef> {
        if let Some(&idx) = self.recipe_by_key.get(key) {
            return self.recipes.get(idx);
        }
        ResourceId::parse(key)
            .ok()
            .and_then(|rid| self.recipe_by_rid.get(&rid).copied())
            .and_then(|idx| self.recipes.get(idx))
    }

    pub fn entity_by_id(&self, key: &str) -> Option<&EntityDef> {
        if let Some(&idx) = self.entity_by_key.get(key) {
            return self.entities.get(idx);
        }
        ResourceId::parse(key)
            .ok()
            .and_then(|rid| self.entity_by_rid.get(&rid).copied())
            .and_then(|idx| self.entities.get(idx))
    }

    pub fn biome_by_id(&self, key: &str) -> Option<&BiomeDef> {
        if let Some(&idx) = self.biome_by_key.get(key) {
            return self.biomes.get(idx);
        }
        ResourceId::parse(key)
            .ok()
            .and_then(|rid| self.biome_by_rid.get(&rid).copied())
            .and_then(|idx| self.biomes.get(idx))
    }

    pub fn structure_by_id(&self, key: &str) -> Option<&StructureDef> {
        self.structure_by_key
            .get(key)
            .and_then(|&idx| self.structures.get(idx))
    }

    pub fn map_by_id(&self, key: &str) -> Option<&WorldPresetDef> {
        self.map_by_key.get(key).and_then(|&idx| self.maps.get(idx))
    }

    pub fn sound_group_by_id(&self, key: &str) -> Option<&SoundGroupDef> {
        if let Some(&idx) = self.sound_group_by_key.get(key) {
            return self.sound_groups.get(idx);
        }
        ResourceId::parse(key)
            .ok()
            .and_then(|rid| self.sound_group_by_rid.get(&rid).copied())
            .and_then(|idx| self.sound_groups.get(idx))
    }

    pub fn active_map_preset(&self) -> Option<&WorldPresetDef> {
        self.map_by_id(&self.active_map)
            .or_else(|| self.maps.first())
    }

    pub fn ingredient_matches(&self, ing: &RecipeIngredient, item_key_or_rid: &str) -> bool {
        let Ok(candidate) = ResourceId::parse(item_key_or_rid) else {
            return false;
        };
        if let Some(tag_raw) = ing.item.strip_prefix('#') {
            let Ok(tag_rid) = ResourceId::parse_tag(tag_raw) else {
                return false;
            };
            self.tags.contains(TagKind::Item, &tag_rid, &candidate)
        } else {
            ResourceId::parse(&ing.item)
                .map(|target| target == candidate)
                .unwrap_or(false)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn loads_repo_data_dir() {
        let data_dir = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../..")
            .join("data");
        let reg = GameDataRegistry::load_from_dir(&data_dir).expect("load data dir");
        assert_eq!(reg.blocks.len(), 13);
        assert_eq!(reg.block_id("air"), Some(0));
        assert_eq!(reg.block_id("everyones_game:air"), Some(0));
        assert_eq!(reg.block_id("camp_beacon"), Some(11));
        assert_eq!(reg.block_id("torch"), Some(12));
        assert_eq!(reg.recipes.len(), 13);
        assert_eq!(reg.biomes.len(), 4);
        assert_eq!(reg.entities.len(), 6);
        assert_eq!(reg.structures.len(), 2);
        assert_eq!(reg.maps.len(), 2);
        assert_eq!(reg.active_map, "sunlit_grove");
        assert!(!reg.texture_layers.is_empty());
        assert!(reg.tags.tag_count(TagKind::Block) >= 4);
        assert!(reg.tags.tag_count(TagKind::Item) >= 3);
    }

    fn load_base_raw() -> GameDataRegistry {
        let data_dir = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../..")
            .join("data");
        GameDataRegistry::load_from_dir(&data_dir).expect("load base data")
    }

    fn rebuild_with(
        reg: &GameDataRegistry,
        blocks: Vec<BlockDef>,
        items: Vec<ItemDef>,
        recipes: Vec<RecipeDef>,
        biomes: Vec<BiomeDef>,
        entities: Vec<EntityDef>,
    ) -> Result<GameDataRegistry, DataError> {
        GameDataRegistry::from_raw_v2(
            blocks,
            items,
            recipes,
            biomes,
            entities,
            reg.structures.clone(),
            reg.maps.clone(),
            reg.sound_groups.clone(),
            reg.active_map.clone(),
            HashMap::new(),
            HashMap::new(),
            HashMap::new(),
            HashMap::new(),
        )
    }

    #[test]
    fn rejects_invalid_entity_numeric_bounds() {
        let base = load_base_raw();

        let mut bad_hp = base.entities.clone();
        bad_hp[0].max_hp = 0.0;
        assert!(matches!(
            rebuild_with(
                &base,
                base.blocks.clone(),
                base.items.clone(),
                base.recipes.clone(),
                base.biomes.clone(),
                bad_hp
            ),
            Err(DataError::InvalidValue {
                field: "max_hp",
                ..
            })
        ));

        let mut bad_cd = base.entities.clone();
        bad_cd[0].attack_cooldown = 0.0;
        assert!(matches!(
            rebuild_with(
                &base,
                base.blocks.clone(),
                base.items.clone(),
                base.recipes.clone(),
                base.biomes.clone(),
                bad_cd
            ),
            Err(DataError::InvalidValue {
                field: "attack_cooldown",
                ..
            })
        ));

        let mut bad_speed = base.entities.clone();
        bad_speed[0].move_speed = 500.0;
        assert!(matches!(
            rebuild_with(
                &base,
                base.blocks.clone(),
                base.items.clone(),
                base.recipes.clone(),
                base.biomes.clone(),
                bad_speed
            ),
            Err(DataError::InvalidValue {
                field: "move_speed",
                ..
            })
        ));

        let mut bad_drop = base.entities.clone();
        let slime = bad_drop.iter_mut().find(|e| !e.drops.is_empty()).unwrap();
        slime.drops[0].chance = 1.5;
        assert!(matches!(
            rebuild_with(
                &base,
                base.blocks.clone(),
                base.items.clone(),
                base.recipes.clone(),
                base.biomes.clone(),
                bad_drop
            ),
            Err(DataError::InvalidValue {
                field: "drops.chance",
                ..
            })
        ));

        let mut bad_minmax = base.entities.clone();
        let slime = bad_minmax.iter_mut().find(|e| !e.drops.is_empty()).unwrap();
        slime.drops[0].min_count = 5;
        slime.drops[0].max_count = 2;
        assert!(matches!(
            rebuild_with(
                &base,
                base.blocks.clone(),
                base.items.clone(),
                base.recipes.clone(),
                base.biomes.clone(),
                bad_minmax
            ),
            Err(DataError::InvalidValue {
                field: "drops.min_count",
                ..
            })
        ));
    }

    #[test]
    fn rejects_invalid_item_block_biome_and_recipe_values() {
        let base = load_base_raw();

        let mut bad_items = base.items.clone();
        bad_items[0].max_stack = 0;
        assert!(matches!(
            rebuild_with(
                &base,
                base.blocks.clone(),
                bad_items,
                base.recipes.clone(),
                base.biomes.clone(),
                base.entities.clone()
            ),
            Err(DataError::InvalidValue {
                field: "max_stack",
                ..
            })
        ));

        let mut bad_blocks = base.blocks.clone();
        bad_blocks[1].light_emission = 20;
        assert!(matches!(
            rebuild_with(
                &base,
                bad_blocks,
                base.items.clone(),
                base.recipes.clone(),
                base.biomes.clone(),
                base.entities.clone()
            ),
            Err(DataError::InvalidValue {
                field: "light_emission",
                ..
            })
        ));

        let mut bad_biomes = base.biomes.clone();
        bad_biomes[0].height_amplitude = -3;
        assert!(matches!(
            rebuild_with(
                &base,
                base.blocks.clone(),
                base.items.clone(),
                base.recipes.clone(),
                bad_biomes,
                base.entities.clone()
            ),
            Err(DataError::InvalidValue {
                field: "height_amplitude",
                ..
            })
        ));

        let mut bad_recipes = base.recipes.clone();
        bad_recipes[0].inputs.clear();
        assert!(matches!(
            rebuild_with(
                &base,
                base.blocks.clone(),
                base.items.clone(),
                bad_recipes,
                base.biomes.clone(),
                base.entities.clone()
            ),
            Err(DataError::InvalidValue {
                field: "inputs",
                ..
            })
        ));
    }

    #[test]
    fn detects_infinite_recipe_arbitrage_and_allows_conservative_reversibles() {
        let base = load_base_raw();

        // Conservative 1-to-1 reversible loop (1 oak_log -> 4 planks, 4 planks -> 1 oak_log) is OK
        let mut ok_recipes = base.recipes.clone();
        ok_recipes.push(RecipeDef {
            key: "pack_planks_to_log".to_string(),
            name: "Recombine Planks".to_string(),
            inputs: vec![RecipeIngredient {
                item: "planks".to_string(),
                count: 4,
            }],
            output: RecipeIngredient {
                item: "oak_log".to_string(),
                count: 1,
            },
        });
        assert!(rebuild_with(
            &base,
            base.blocks.clone(),
            base.items.clone(),
            ok_recipes,
            base.biomes.clone(),
            base.entities.clone(),
        )
        .is_ok());

        // Infinite dupe loop (1 oak_log -> 4 planks -> 2 oak_log => 2x gain!) MUST fail
        let mut dupe_recipes = base.recipes.clone();
        dupe_recipes.push(RecipeDef {
            key: "dupe_planks_to_log".to_string(),
            name: "Broken Recombine".to_string(),
            inputs: vec![RecipeIngredient {
                item: "planks".to_string(),
                count: 2,
            }],
            output: RecipeIngredient {
                item: "oak_log".to_string(),
                count: 1,
            },
        });
        assert!(matches!(
            rebuild_with(
                &base,
                base.blocks.clone(),
                base.items.clone(),
                dupe_recipes,
                base.biomes.clone(),
                base.entities.clone(),
            ),
            Err(DataError::RecipeArbitrage { .. })
        ));
    }
}
