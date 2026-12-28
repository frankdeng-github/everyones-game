use std::collections::{BTreeSet, HashMap, HashSet};
use std::path::{Path, PathBuf};

use thiserror::Error;

use crate::pack::DataPackLoader;
use crate::resource_id::ResourceId;
use crate::tags::{resolve_kind, TagKind, TagRegistry};
use crate::types::{BiomeDef, BlockDef, EntityDef, ItemDef, RecipeDef, RecipeIngredient};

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
    pub(crate) fn from_raw(
        blocks: Vec<BlockDef>,
        items: Vec<ItemDef>,
        recipes: Vec<RecipeDef>,
        biomes: Vec<BiomeDef>,
        entities: Vec<EntityDef>,
        raw_block_tags: HashMap<ResourceId, Vec<String>>,
        raw_item_tags: HashMap<ResourceId, Vec<String>>,
        raw_biome_tags: HashMap<ResourceId, Vec<String>>,
        raw_entity_tags: HashMap<ResourceId, Vec<String>>,
    ) -> Result<Self, DataError> {
        let mut block_by_key = HashMap::with_capacity(blocks.len());
        let mut block_ids = Vec::with_capacity(blocks.len());
        let mut block_by_rid = HashMap::with_capacity(blocks.len());
        let mut valid_block_rids = HashSet::with_capacity(blocks.len());
        let mut tex_set = BTreeSet::new();

        for (idx, b) in blocks.iter().enumerate() {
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
        }

        let mut biome_by_key = HashMap::with_capacity(biomes.len());
        let mut biome_ids = Vec::with_capacity(biomes.len());
        let mut biome_by_rid = HashMap::with_capacity(biomes.len());
        let mut valid_biome_rids = HashSet::with_capacity(biomes.len());

        for (idx, biome) in biomes.iter().enumerate() {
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
        assert_eq!(reg.blocks.len(), 12);
        assert_eq!(reg.block_id("air"), Some(0));
        assert_eq!(reg.block_id("everyones_game:air"), Some(0));
        assert_eq!(reg.block_id("camp_beacon"), Some(11));
        assert_eq!(reg.recipes.len(), 3);
        assert_eq!(reg.biomes.len(), 4);
        assert_eq!(reg.entities.len(), 2);
        assert!(!reg.texture_layers.is_empty());
        assert!(reg.tags.tag_count(TagKind::Block) >= 4);
        assert!(reg.tags.tag_count(TagKind::Item) >= 3);
    }
}
