use std::path::Path;

use serde_json::{json, Value};

use crate::region::{ChunkPayloadV2, DecodedChunkV2, RegionStore};
use crate::registry::GameDataRegistry;
use crate::resource_id::ResourceId;
use crate::storage::{ChunkBinaryCodec, StorageError};
use crate::world_meta::WorldMetaSave;

pub const CURRENT_SAVE_SCHEMA_VERSION: u32 = 2;
pub const OVERWORLD_DIM_STR: &str = "everyones_game:overworld";

pub struct DataFixer;

impl DataFixer {
    pub fn migrate_world_meta(mut raw: Value) -> Result<WorldMetaSave, StorageError> {
        let obj = raw.as_object_mut().ok_or_else(|| {
            StorageError::MetaJson("world_meta root must be an object".to_string())
        })?;

        let version = obj
            .get("schema_version")
            .and_then(|v| v.as_u64())
            .unwrap_or(1) as u32;

        if version > CURRENT_SAVE_SCHEMA_VERSION {
            return Err(StorageError::UnsupportedSchemaVersion(version));
        }

        if version <= 1 {
            let default_dim = obj
                .get("default_dimension")
                .and_then(|v| v.as_str())
                .and_then(|s| ResourceId::parse(s).ok())
                .map(|r| r.as_str().to_string())
                .unwrap_or_else(|| OVERWORLD_DIM_STR.to_string());
            obj.insert("default_dimension".to_string(), json!(default_dim));

            if let Some(player) = obj.get_mut("player").and_then(|v| v.as_object_mut()) {
                if !player.contains_key("dimension") {
                    player.insert("dimension".to_string(), json!(default_dim));
                }
                if let Some(inv) = player.get_mut("inventory").and_then(|v| v.as_array_mut()) {
                    normalize_item_array(inv);
                }
            }

            if let Some(stockpile) = obj.get_mut("camp_stockpile").and_then(|v| v.as_array_mut()) {
                normalize_item_array(stockpile);
            }

            if let Some(companions) = obj.get_mut("companions").and_then(|v| v.as_array_mut()) {
                for comp in companions.iter_mut() {
                    if let Some(cobj) = comp.as_object_mut() {
                        if !cobj.contains_key("entity_id") {
                            cobj.insert(
                                "entity_id".to_string(),
                                json!("everyones_game:pixel_companion"),
                            );
                        }
                        if !cobj.contains_key("dimension") {
                            cobj.insert("dimension".to_string(), json!(default_dim));
                        }
                    }
                }
            }

            obj.insert(
                "schema_version".to_string(),
                json!(CURRENT_SAVE_SCHEMA_VERSION),
            );
        }

        serde_json::from_value(raw).map_err(|e| StorageError::MetaJson(e.to_string()))
    }

    pub fn load_world_meta(save_root: &Path) -> Result<Option<WorldMetaSave>, StorageError> {
        let Some(raw) = WorldMetaSave::read_raw_json(save_root)? else {
            return Ok(None);
        };
        Self::migrate_world_meta(raw).map(Some)
    }

    pub fn migrate_egmc_v1_to_v2(
        egmc_bytes: &[u8],
        registry: &GameDataRegistry,
    ) -> Result<Vec<u8>, StorageError> {
        let voxels = ChunkBinaryCodec::decode(egmc_bytes)?;
        ChunkPayloadV2::encode_from_ids(&voxels, registry, None, None)
    }

    pub fn load_chunk_with_legacy_fallback(
        store: &RegionStore,
        dim: &ResourceId,
        cx: i32,
        cy: i32,
        cz: i32,
        registry: &GameDataRegistry,
    ) -> Result<Option<DecodedChunkV2>, StorageError> {
        if let Some(bytes) = store.read_chunk(dim, cx, cy, cz)? {
            return ChunkPayloadV2::decode_to_ids(&bytes, registry).map(Some);
        }

        if dim.as_str() == OVERWORLD_DIM_STR {
            let legacy_path = store.save_root().join(format!("chunk_{cx}_{cy}_{cz}.egmc"));
            if legacy_path.is_file() {
                let voxels = ChunkBinaryCodec::read_file(&legacy_path)?;
                for &id in &voxels {
                    if registry.block_resource_id(id).is_none() {
                        return Err(StorageError::UnknownResourceId(format!("id:{id}")));
                    }
                }
                return Ok(Some(DecodedChunkV2 {
                    voxels,
                    light: None,
                    state_meta: None,
                }));
            }
        }

        Ok(None)
    }
}

fn normalize_item_array(arr: &mut [Value]) {
    for entry in arr.iter_mut() {
        if let Some(obj) = entry.as_object_mut() {
            if !obj.contains_key("item") {
                if let Some(old_key) = obj.remove("item_key") {
                    if let Some(s) = old_key.as_str() {
                        let norm = ResourceId::parse(s)
                            .map(|r| r.as_str().to_string())
                            .unwrap_or_else(|_| s.to_string());
                        obj.insert("item".to_string(), json!(norm));
                    }
                }
            }
        }
    }
}
