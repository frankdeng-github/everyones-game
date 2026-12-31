use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::registry::{DataError, GameDataRegistry};
use crate::resource_id::ResourceId;
use crate::tags::TagFileEntry;
use crate::types::{
    BiomeDef, BlockDef, EntityDef, ItemDef, RecipeDef, SoundGroupDef, StructureDef, WorkbenchState,
    WorldPresetDef,
};
use crate::visual_profile::VisualProfileDef;

pub const SUPPORTED_PACK_FORMAT: u32 = 1;

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct PackManifest {
    pub id: ResourceId,
    pub name: String,
    pub format_version: u32,
}

pub struct DataPackLoader;

impl DataPackLoader {
    pub fn load(base_dir: &Path, overlay_dirs: &[PathBuf]) -> Result<GameDataRegistry, DataError> {
        let mut blocks: Vec<BlockDef> = read_json(&base_dir.join("blocks.json"))?;
        let mut items: Vec<ItemDef> = read_json(&base_dir.join("items.json"))?;
        let mut recipes: Vec<RecipeDef> = read_json(&base_dir.join("recipes.json"))?;
        let mut biomes: Vec<BiomeDef> = read_json(&base_dir.join("biomes.json"))?;
        let mut entities: Vec<EntityDef> = read_json(&base_dir.join("entities.json"))?;

        let mut raw_block_tags = read_optional_tags(&base_dir.join("tags").join("blocks.json"))?;
        let mut raw_item_tags = read_optional_tags(&base_dir.join("tags").join("items.json"))?;
        let mut raw_biome_tags = read_optional_tags(&base_dir.join("tags").join("biomes.json"))?;
        let mut raw_entity_tags = read_optional_tags(&base_dir.join("tags").join("entities.json"))?;

        let mut structures = read_json_dir::<StructureDef>(&base_dir.join("structures"))?;
        let mut maps = read_json_dir::<WorldPresetDef>(&base_dir.join("maps"))?;
        let mut sound_groups =
            read_optional_json::<Vec<SoundGroupDef>>(&base_dir.join("sound_groups.json"))?
                .unwrap_or_default();
        let base_sg_dir = read_json_dir::<SoundGroupDef>(&base_dir.join("sound_groups"))?;
        if !base_sg_dir.is_empty() {
            merge_by_key(&mut sound_groups, base_sg_dir, |g| g.resource_id())?;
        }
        let mut workbench = read_optional_json::<WorkbenchState>(&base_dir.join("workbench.json"))?
            .unwrap_or_default();
        let mut visual_profile = load_visual_profile_file(
            &VisualProfileDef::default(),
            &base_dir.join("visual_profile.json"),
        )?;

        for overlay in overlay_dirs {
            let manifest_path = overlay.join("pack.json");
            if manifest_path.is_file() {
                let manifest: PackManifest = read_json(&manifest_path)?;
                if manifest.format_version != SUPPORTED_PACK_FORMAT {
                    return Err(DataError::UnsupportedPackVersion {
                        path: manifest_path.display().to_string(),
                        version: manifest.format_version,
                    });
                }
            }

            if let Some(ov_blocks) =
                read_optional_json::<Vec<BlockDef>>(&overlay.join("blocks.json"))?
            {
                merge_blocks(&mut blocks, ov_blocks)?;
            }
            if let Some(ov_items) = read_optional_json::<Vec<ItemDef>>(&overlay.join("items.json"))?
            {
                merge_by_key(&mut items, ov_items, |i| i.resource_id())?;
            }
            if let Some(ov_recipes) =
                read_optional_json::<Vec<RecipeDef>>(&overlay.join("recipes.json"))?
            {
                merge_by_key(&mut recipes, ov_recipes, |r| r.resource_id())?;
            }
            if let Some(ov_biomes) =
                read_optional_json::<Vec<BiomeDef>>(&overlay.join("biomes.json"))?
            {
                merge_by_key(&mut biomes, ov_biomes, |b| b.resource_id())?;
            }
            if let Some(ov_entities) =
                read_optional_json::<Vec<EntityDef>>(&overlay.join("entities.json"))?
            {
                merge_by_key(&mut entities, ov_entities, |e| e.resource_id())?;
            }

            merge_tag_file(
                &overlay.join("tags").join("blocks.json"),
                &mut raw_block_tags,
            )?;
            merge_tag_file(&overlay.join("tags").join("items.json"), &mut raw_item_tags)?;
            merge_tag_file(
                &overlay.join("tags").join("biomes.json"),
                &mut raw_biome_tags,
            )?;
            merge_tag_file(
                &overlay.join("tags").join("entities.json"),
                &mut raw_entity_tags,
            )?;

            let ov_structures = read_json_dir::<StructureDef>(&overlay.join("structures"))?;
            if !ov_structures.is_empty() {
                merge_by_key(&mut structures, ov_structures, |s| s.resource_id())?;
            }
            let ov_maps = read_json_dir::<WorldPresetDef>(&overlay.join("maps"))?;
            if !ov_maps.is_empty() {
                merge_by_key(&mut maps, ov_maps, |m| m.resource_id())?;
            }
            if let Some(ov_sg) =
                read_optional_json::<Vec<SoundGroupDef>>(&overlay.join("sound_groups.json"))?
            {
                merge_by_key(&mut sound_groups, ov_sg, |g| g.resource_id())?;
            }
            let ov_sg_dir = read_json_dir::<SoundGroupDef>(&overlay.join("sound_groups"))?;
            if !ov_sg_dir.is_empty() {
                merge_by_key(&mut sound_groups, ov_sg_dir, |g| g.resource_id())?;
            }
            if let Some(ov_wb) =
                read_optional_json::<WorkbenchState>(&overlay.join("workbench.json"))?
            {
                workbench = ov_wb;
            }
            visual_profile =
                load_visual_profile_file(&visual_profile, &overlay.join("visual_profile.json"))?;
        }

        let mut reg = GameDataRegistry::from_raw_v2(
            blocks,
            items,
            recipes,
            biomes,
            entities,
            structures,
            maps,
            sound_groups,
            workbench.active_map,
            raw_block_tags,
            raw_item_tags,
            raw_biome_tags,
            raw_entity_tags,
        )?;
        reg.visual_profile = visual_profile;
        Ok(reg)
    }
}

fn merge_blocks(base: &mut Vec<BlockDef>, overlay: Vec<BlockDef>) -> Result<(), DataError> {
    let mut index_by_rid: HashMap<ResourceId, usize> = HashMap::with_capacity(base.len());
    for (idx, b) in base.iter().enumerate() {
        index_by_rid.insert(b.resource_id()?, idx);
    }
    for mut ov in overlay {
        let rid = ov.resource_id()?;
        if let Some(&idx) = index_by_rid.get(&rid) {
            ov.id = base[idx].id;
            base[idx] = ov;
        } else {
            ov.id = base.len() as u16;
            index_by_rid.insert(rid, base.len());
            base.push(ov);
        }
    }
    Ok(())
}

fn merge_by_key<T>(
    base: &mut Vec<T>,
    overlay: Vec<T>,
    key_fn: impl Fn(&T) -> Result<ResourceId, DataError>,
) -> Result<(), DataError> {
    let mut index_by_rid: HashMap<ResourceId, usize> = HashMap::with_capacity(base.len());
    for (idx, item) in base.iter().enumerate() {
        index_by_rid.insert(key_fn(item)?, idx);
    }
    for ov in overlay {
        let rid = key_fn(&ov)?;
        if let Some(&idx) = index_by_rid.get(&rid) {
            base[idx] = ov;
        } else {
            index_by_rid.insert(rid, base.len());
            base.push(ov);
        }
    }
    Ok(())
}

fn read_optional_tags(path: &Path) -> Result<HashMap<ResourceId, Vec<String>>, DataError> {
    let mut out = HashMap::new();
    merge_tag_file(path, &mut out)?;
    Ok(out)
}

fn merge_tag_file(
    path: &Path,
    acc: &mut HashMap<ResourceId, Vec<String>>,
) -> Result<(), DataError> {
    let Some(entries) = read_optional_json::<Vec<TagFileEntry>>(path)? else {
        return Ok(());
    };
    for entry in entries {
        if entry.replace {
            acc.insert(entry.tag, entry.values);
        } else {
            acc.entry(entry.tag).or_default().extend(entry.values);
        }
    }
    Ok(())
}

fn read_json_dir<T: serde::de::DeserializeOwned>(dir: &Path) -> Result<Vec<T>, DataError> {
    if !dir.is_dir() {
        return Ok(Vec::new());
    }
    let mut paths: Vec<PathBuf> = fs::read_dir(dir)
        .map_err(|source| DataError::Io {
            path: dir.display().to_string(),
            source,
        })?
        .filter_map(|e| e.ok().map(|entry| entry.path()))
        .filter(|p| p.is_file() && p.extension().and_then(|s| s.to_str()) == Some("json"))
        .collect();
    paths.sort();
    let mut out = Vec::with_capacity(paths.len());
    for p in paths {
        out.push(read_json(&p)?);
    }
    Ok(out)
}

fn read_optional_json<T: serde::de::DeserializeOwned>(path: &Path) -> Result<Option<T>, DataError> {
    if !path.is_file() {
        return Ok(None);
    }
    read_json(path).map(Some)
}

fn load_visual_profile_file(
    base: &VisualProfileDef,
    path: &Path,
) -> Result<VisualProfileDef, DataError> {
    if !path.is_file() {
        return Ok(base.clone());
    }
    let patch: serde_json::Value = read_json(path)?;
    base.merge_overlay_value(&patch, &path.display().to_string())
}

fn read_json<T: serde::de::DeserializeOwned>(path: &Path) -> Result<T, DataError> {
    let raw = fs::read_to_string(path).map_err(|source| DataError::Io {
        path: path.display().to_string(),
        source,
    })?;
    serde_json::from_str(&raw).map_err(|source| DataError::Json {
        path: path.display().to_string(),
        source,
    })
}

#[derive(Debug, Clone)]
pub struct LoadedProject {
    pub manifest: crate::project::ProjectManifest,
    pub registry: GameDataRegistry,
    pub containers: HashMap<String, crate::container::ContainerLayoutDef>,
    pub graphs: HashMap<String, crate::trigger::TriggerGraphDef>,
    pub scripts: HashMap<String, String>,
}

pub struct ProjectLoader;

impl ProjectLoader {
    pub fn load(base_dir: Option<&Path>, project_dir: &Path) -> Result<LoadedProject, DataError> {
        let project_json_path = project_dir.join("project.json");
        let manifest: crate::project::ProjectManifest = read_json(&project_json_path)?;

        let mut blocks: Vec<BlockDef> = Vec::new();
        let mut items: Vec<ItemDef> = Vec::new();
        let mut recipes: Vec<RecipeDef> = Vec::new();
        let mut biomes: Vec<BiomeDef> = Vec::new();
        let mut entities: Vec<EntityDef> = Vec::new();
        let mut structures: Vec<StructureDef> = Vec::new();
        let mut maps: Vec<WorldPresetDef> = Vec::new();
        let mut sound_groups: Vec<SoundGroupDef> = Vec::new();
        let mut containers: HashMap<String, crate::container::ContainerLayoutDef> = HashMap::new();
        let mut graphs: HashMap<String, crate::trigger::TriggerGraphDef> = HashMap::new();
        let mut scripts: HashMap<String, String> = HashMap::new();

        let mut block_tags: HashMap<ResourceId, Vec<String>> = HashMap::new();
        let mut item_tags: HashMap<ResourceId, Vec<String>> = HashMap::new();
        let mut biome_tags: HashMap<ResourceId, Vec<String>> = HashMap::new();
        let mut entity_tags: HashMap<ResourceId, Vec<String>> = HashMap::new();

        let mut visual_profile = VisualProfileDef::default();
        if manifest.extends_base_pack {
            if let Some(base) = base_dir {
                visual_profile =
                    load_visual_profile_file(&visual_profile, &base.join("visual_profile.json"))?;
                Self::merge_dir(
                    base,
                    &mut blocks,
                    &mut items,
                    &mut recipes,
                    &mut biomes,
                    &mut entities,
                    &mut structures,
                    &mut maps,
                    &mut sound_groups,
                    &mut containers,
                    &mut graphs,
                    &mut scripts,
                    &mut block_tags,
                    &mut item_tags,
                    &mut biome_tags,
                    &mut entity_tags,
                )?;
            }
        }

        Self::merge_dir(
            project_dir,
            &mut blocks,
            &mut items,
            &mut recipes,
            &mut biomes,
            &mut entities,
            &mut structures,
            &mut maps,
            &mut sound_groups,
            &mut containers,
            &mut graphs,
            &mut scripts,
            &mut block_tags,
            &mut item_tags,
            &mut biome_tags,
            &mut entity_tags,
        )?;

        visual_profile =
            load_visual_profile_file(&visual_profile, &project_dir.join("visual_profile.json"))?;
        visual_profile = load_visual_profile_file(
            &visual_profile,
            &project_dir.join("data").join("visual_profile.json"),
        )?;

        for (idx, b) in blocks.iter_mut().enumerate() {
            b.id = idx as u16;
            b.normalize_components();
        }

        for (id, graph) in &graphs {
            if graph.has_cycle() {
                return Err(DataError::MissingReference {
                    from: format!("trigger_graph:{id}"),
                    target: "cycle detected in trigger graph".to_string(),
                });
            }
        }

        let item_keys: std::collections::HashSet<&str> =
            items.iter().map(|i| i.key.as_str()).collect();
        for b in &blocks {
            for comp in &b.components {
                match comp {
                    crate::types::BlockComponent::Container { layout_id, .. } => {
                        if !containers.contains_key(layout_id) {
                            return Err(DataError::MissingReference {
                                from: format!("block:{}", b.key),
                                target: format!("container_layout:{layout_id}"),
                            });
                        }
                    }
                    crate::types::BlockComponent::Interactable {
                        trigger_graph,
                        script,
                    }
                    | crate::types::BlockComponent::Tickable {
                        trigger_graph,
                        script,
                        ..
                    } => {
                        if let Some(tg) = trigger_graph {
                            if !graphs.contains_key(tg) {
                                return Err(DataError::MissingReference {
                                    from: format!("block:{}", b.key.clone()),
                                    target: format!("trigger_graph:{tg}"),
                                });
                            }
                        }
                        if let Some(sc) = script {
                            if !scripts.contains_key(sc) {
                                return Err(DataError::MissingReference {
                                    from: format!("block:{}", b.key.clone()),
                                    target: format!("script:{sc}"),
                                });
                            }
                        }
                    }
                    crate::types::BlockComponent::LootDrop { item, .. }
                        if !item_keys.contains(item.as_str()) =>
                    {
                        return Err(DataError::MissingReference {
                            from: format!("block:{}", b.key),
                            target: format!("item:{item}"),
                        });
                    }
                    _ => {}
                }
            }
        }

        let mut registry = GameDataRegistry::from_raw_v2(
            blocks,
            items,
            recipes,
            biomes,
            entities,
            structures,
            maps,
            sound_groups,
            manifest.active_map.clone(),
            block_tags,
            item_tags,
            biome_tags,
            entity_tags,
        )?;
        registry.visual_profile = visual_profile;

        Ok(LoadedProject {
            manifest,
            registry,
            containers,
            graphs,
            scripts,
        })
    }

    #[allow(clippy::too_many_arguments)]
    fn merge_dir(
        dir: &Path,
        blocks: &mut Vec<BlockDef>,
        items: &mut Vec<ItemDef>,
        recipes: &mut Vec<RecipeDef>,
        biomes: &mut Vec<BiomeDef>,
        entities: &mut Vec<EntityDef>,
        structures: &mut Vec<StructureDef>,
        maps: &mut Vec<WorldPresetDef>,
        sound_groups: &mut Vec<SoundGroupDef>,
        containers: &mut HashMap<String, crate::container::ContainerLayoutDef>,
        graphs: &mut HashMap<String, crate::trigger::TriggerGraphDef>,
        scripts: &mut HashMap<String, String>,
        block_tags: &mut HashMap<ResourceId, Vec<String>>,
        item_tags: &mut HashMap<ResourceId, Vec<String>>,
        biome_tags: &mut HashMap<ResourceId, Vec<String>>,
        entity_tags: &mut HashMap<ResourceId, Vec<String>>,
    ) -> Result<(), DataError> {
        Self::merge_optional_vec(dir.join("blocks.json"), blocks, |b| &b.key)?;
        Self::merge_optional_vec(dir.join("items.json"), items, |i| &i.key)?;
        Self::merge_optional_vec(dir.join("recipes.json"), recipes, |r| &r.key)?;
        Self::merge_optional_vec(dir.join("biomes.json"), biomes, |b| &b.key)?;
        Self::merge_optional_vec(dir.join("entities.json"), entities, |e| &e.key)?;
        Self::merge_optional_vec(dir.join("structures.json"), structures, |s| &s.key)?;
        Self::merge_optional_vec(dir.join("maps.json"), maps, |m| &m.key)?;
        Self::merge_optional_vec(dir.join("sound_groups.json"), sound_groups, |g| &g.key)?;

        Self::merge_per_item_dir(dir.join("blocks"), blocks, |b| &b.key)?;
        Self::merge_per_item_dir(dir.join("items"), items, |i| &i.key)?;
        Self::merge_per_item_dir(dir.join("recipes"), recipes, |r| &r.key)?;
        Self::merge_per_item_dir(dir.join("biomes"), biomes, |b| &b.key)?;
        Self::merge_per_item_dir(dir.join("entities"), entities, |e| &e.key)?;
        Self::merge_per_item_dir(dir.join("structures"), structures, |s| &s.key)?;
        Self::merge_per_item_dir(dir.join("maps"), maps, |m| &m.key)?;
        Self::merge_per_item_dir(dir.join("sound_groups"), sound_groups, |g| &g.key)?;

        for c in
            Self::read_per_item_dir::<crate::container::ContainerLayoutDef>(dir.join("containers"))?
        {
            containers.insert(c.id.clone(), c);
        }
        for g in Self::read_per_item_dir::<crate::trigger::TriggerGraphDef>(dir.join("graphs"))? {
            graphs.insert(g.id.clone(), g);
        }

        let scripts_dir = dir.join("scripts");
        if scripts_dir.is_dir() {
            let mut entries: Vec<_> = fs::read_dir(&scripts_dir)
                .map_err(|source| DataError::Io {
                    path: scripts_dir.display().to_string(),
                    source,
                })?
                .filter_map(Result::ok)
                .map(|e| e.path())
                .filter(|p| p.extension().and_then(|s| s.to_str()) == Some("rhai"))
                .collect();
            entries.sort();
            for path in entries {
                if let Some(stem) = path.file_stem().and_then(|s| s.to_str()) {
                    let src = fs::read_to_string(&path).map_err(|source| DataError::Io {
                        path: path.display().to_string(),
                        source,
                    })?;
                    scripts.insert(stem.to_string(), src);
                }
            }
        }

        let tags_dir = dir.join("tags");
        if tags_dir.is_dir() {
            for (sub, map) in [
                ("blocks", block_tags),
                ("items", item_tags),
                ("biomes", biome_tags),
                ("entities", entity_tags),
            ] {
                let sub_dir = tags_dir.join(sub);
                if sub_dir.is_dir() {
                    let _ = &sub_dir;
                    let _ = &map;
                }
            }
        }

        Ok(())
    }

    fn merge_optional_vec<T, F>(
        path: std::path::PathBuf,
        target: &mut Vec<T>,
        key_fn: F,
    ) -> Result<(), DataError>
    where
        T: serde::de::DeserializeOwned,
        F: Fn(&T) -> &str,
    {
        if !path.is_file() {
            return Ok(());
        }
        let items: Vec<T> = read_json(&path)?;
        for item in items {
            let k = key_fn(&item).to_string();
            if let Some(pos) = target.iter().position(|existing| key_fn(existing) == k) {
                target[pos] = item;
            } else {
                target.push(item);
            }
        }
        Ok(())
    }

    fn merge_per_item_dir<T, F>(
        dir: std::path::PathBuf,
        target: &mut Vec<T>,
        key_fn: F,
    ) -> Result<(), DataError>
    where
        T: serde::de::DeserializeOwned,
        F: Fn(&T) -> &str,
    {
        for item in Self::read_per_item_dir::<T>(dir)? {
            let k = key_fn(&item).to_string();
            if let Some(pos) = target.iter().position(|existing| key_fn(existing) == k) {
                target[pos] = item;
            } else {
                target.push(item);
            }
        }
        Ok(())
    }

    fn read_per_item_dir<T: serde::de::DeserializeOwned>(
        dir: std::path::PathBuf,
    ) -> Result<Vec<T>, DataError> {
        if !dir.is_dir() {
            return Ok(Vec::new());
        }
        let mut entries: Vec<_> = fs::read_dir(&dir)
            .map_err(|source| DataError::Io {
                path: dir.display().to_string(),
                source,
            })?
            .filter_map(Result::ok)
            .map(|e| e.path())
            .filter(|p| p.extension().and_then(|s| s.to_str()) == Some("json"))
            .collect();
        entries.sort();
        let mut out = Vec::with_capacity(entries.len());
        for path in entries {
            let item: T = read_json(&path)?;
            out.push(item);
        }
        Ok(out)
    }
}
