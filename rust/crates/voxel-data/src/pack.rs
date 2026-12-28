use std::collections::HashMap;
use std::fs;
use std::path::{Path, PathBuf};

use serde::{Deserialize, Serialize};

use crate::registry::{DataError, GameDataRegistry};
use crate::resource_id::ResourceId;
use crate::tags::TagFileEntry;
use crate::types::{
    BiomeDef, BlockDef, EntityDef, ItemDef, RecipeDef, StructureDef, WorkbenchState, WorldPresetDef,
};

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
        let mut workbench =
            read_optional_json::<WorkbenchState>(&base_dir.join("workbench.json"))?
                .unwrap_or_default();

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
            if let Some(ov_wb) =
                read_optional_json::<WorkbenchState>(&overlay.join("workbench.json"))?
            {
                workbench = ov_wb;
            }
        }

        GameDataRegistry::from_raw_v2(
            blocks,
            items,
            recipes,
            biomes,
            entities,
            structures,
            maps,
            workbench.active_map,
            raw_block_tags,
            raw_item_tags,
            raw_biome_tags,
            raw_entity_tags,
        )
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
