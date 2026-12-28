use std::collections::{BTreeSet, HashMap};
use std::fs;
use std::path::Path;

use thiserror::Error;

use crate::types::{BiomeDef, BlockDef, EntityDef, ItemDef, RecipeDef};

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
}

#[derive(Debug, Clone)]
pub struct GameDataRegistry {
    pub blocks: Vec<BlockDef>,
    pub block_by_key: HashMap<String, u16>,
    pub items: Vec<ItemDef>,
    pub item_by_key: HashMap<String, usize>,
    pub recipes: Vec<RecipeDef>,
    pub recipe_by_key: HashMap<String, usize>,
    pub biomes: Vec<BiomeDef>,
    pub biome_by_key: HashMap<String, usize>,
    pub entities: Vec<EntityDef>,
    pub entity_by_key: HashMap<String, usize>,
    pub texture_layers: Vec<String>,
    pub texture_layer_by_name: HashMap<String, u16>,
}

impl GameDataRegistry {
    pub fn load_from_dir(dir: &Path) -> Result<Self, DataError> {
        let blocks: Vec<BlockDef> = read_json(&dir.join("blocks.json"))?;
        let items: Vec<ItemDef> = read_json(&dir.join("items.json"))?;
        let recipes: Vec<RecipeDef> = read_json(&dir.join("recipes.json"))?;
        let biomes: Vec<BiomeDef> = read_json(&dir.join("biomes.json"))?;
        let entities: Vec<EntityDef> = read_json(&dir.join("entities.json"))?;

        let mut block_by_key = HashMap::with_capacity(blocks.len());
        let mut tex_set = BTreeSet::new();
        for (idx, b) in blocks.iter().enumerate() {
            if b.id as usize != idx {
                return Err(DataError::NonSequentialBlockId {
                    expected: idx,
                    got: b.id,
                });
            }
            if block_by_key.insert(b.key.clone(), b.id).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "blocks",
                    key: b.key.clone(),
                });
            }
            if b.id != 0 {
                tex_set.insert(b.textures.top.clone());
                tex_set.insert(b.textures.side.clone());
                tex_set.insert(b.textures.bottom.clone());
            }
        }

        let mut item_by_key = HashMap::with_capacity(items.len());
        for (idx, item) in items.iter().enumerate() {
            if item_by_key.insert(item.key.clone(), idx).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "items",
                    key: item.key.clone(),
                });
            }
            if let Some(block_key) = &item.place_block {
                if !block_by_key.contains_key(block_key) {
                    return Err(DataError::MissingReference {
                        from: format!("item:{}", item.key),
                        target: format!("block:{block_key}"),
                    });
                }
            }
        }

        for b in &blocks {
            if let Some(drop) = &b.drop_item {
                if !item_by_key.contains_key(drop) {
                    return Err(DataError::MissingReference {
                        from: format!("block:{}", b.key),
                        target: format!("item:{drop}"),
                    });
                }
            }
        }

        let mut recipe_by_key = HashMap::with_capacity(recipes.len());
        for (idx, r) in recipes.iter().enumerate() {
            if recipe_by_key.insert(r.key.clone(), idx).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "recipes",
                    key: r.key.clone(),
                });
            }
            for ing in &r.inputs {
                if !item_by_key.contains_key(&ing.item) {
                    return Err(DataError::MissingReference {
                        from: format!("recipe:{}", r.key),
                        target: format!("item:{}", ing.item),
                    });
                }
            }
            if !item_by_key.contains_key(&r.output.item) {
                return Err(DataError::MissingReference {
                    from: format!("recipe:{}", r.key),
                    target: format!("item:{}", r.output.item),
                });
            }
        }

        let mut biome_by_key = HashMap::with_capacity(biomes.len());
        for (idx, biome) in biomes.iter().enumerate() {
            if biome_by_key.insert(biome.key.clone(), idx).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "biomes",
                    key: biome.key.clone(),
                });
            }
            for blk in [
                &biome.surface_block,
                &biome.subsurface_block,
                &biome.deep_block,
            ] {
                if !block_by_key.contains_key(blk) {
                    return Err(DataError::MissingReference {
                        from: format!("biome:{}", biome.key),
                        target: format!("block:{blk}"),
                    });
                }
            }
        }

        let mut entity_by_key = HashMap::with_capacity(entities.len());
        for (idx, e) in entities.iter().enumerate() {
            if entity_by_key.insert(e.key.clone(), idx).is_some() {
                return Err(DataError::DuplicateKey {
                    kind: "entities",
                    key: e.key.clone(),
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
            items,
            item_by_key,
            recipes,
            recipe_by_key,
            biomes,
            biome_by_key,
            entities,
            entity_by_key,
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
        self.block_by_key.get(key).copied()
    }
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
        assert_eq!(reg.block_id("camp_beacon"), Some(11));
        assert_eq!(reg.recipes.len(), 3);
        assert_eq!(reg.biomes.len(), 4);
        assert_eq!(reg.entities.len(), 2);
        assert!(!reg.texture_layers.is_empty());
    }
}
