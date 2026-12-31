use std::fs::{self, File};
use std::io::Write;
use std::path::Path;

use serde::{Deserialize, Serialize};

use crate::components::ItemStack;
use crate::resource_id::ResourceId;
use crate::storage::StorageError;
use crate::types::GameMode;

pub const WORLD_META_FILE: &str = "world_meta.json";

fn default_hunger() -> u8 {
    20
}

fn default_saturation() -> f32 {
    5.0
}

fn default_air_ticks() -> i16 {
    300
}

fn default_day_time_ticks() -> u64 {
    1000
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct PlayerSaveState {
    pub dimension: ResourceId,
    pub position: [f32; 3],
    pub selected_hotbar: usize,
    pub inventory: Vec<ItemStack>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub hp: Option<f32>,
    #[serde(default = "default_hunger")]
    pub hunger: u8,
    #[serde(default = "default_saturation")]
    pub saturation: f32,
    #[serde(default)]
    pub exhaustion: f32,
    #[serde(default = "default_air_ticks")]
    pub air_ticks: i16,
    #[serde(default)]
    pub game_mode: GameMode,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct EntitySaveState {
    pub id: u32,
    pub entity_key: String,
    pub dimension: ResourceId,
    pub position: [f32; 3],
    pub hp: f32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub marker_id: Option<String>,
    #[serde(default)]
    pub home_pos: [f32; 3],
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct CompanionSaveState {
    pub id: u32,
    pub entity_id: ResourceId,
    pub dimension: ResourceId,
    pub position: [f32; 3],
    pub home_beacon: [i32; 3],
    pub mode: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub carried: Option<ItemStack>,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct BeaconSaveState {
    pub dimension: ResourceId,
    pub pos: [i32; 3],
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct DroppedItemSaveState {
    pub id: u32,
    pub dimension: ResourceId,
    pub position: [f32; 3],
    #[serde(default)]
    pub velocity: [f32; 3],
    pub stack: ItemStack,
    #[serde(default)]
    pub age_ticks: u32,
    #[serde(default)]
    pub pickup_delay_ticks: u16,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct WorldMetaSave {
    pub schema_version: u32,
    pub seed: u64,
    pub tick_count: u64,
    pub default_dimension: ResourceId,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub map_preset: Option<String>,
    pub player: PlayerSaveState,
    #[serde(default)]
    pub companions: Vec<CompanionSaveState>,
    #[serde(default)]
    pub entities: Vec<EntitySaveState>,
    #[serde(default)]
    pub beacons: Vec<BeaconSaveState>,
    #[serde(default)]
    pub camp_stockpile: Vec<ItemStack>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub dropped_items: Vec<DroppedItemSaveState>,
    #[serde(default)]
    pub keep_inventory: bool,
    #[serde(default = "default_day_time_ticks")]
    pub day_time_ticks: u64,
    #[serde(default = "default_weather_kind")]
    pub weather: String,
    #[serde(default)]
    pub weather_remaining_ticks: u64,
    #[serde(default = "default_true_meta")]
    pub do_weather_cycle: bool,
}

fn default_weather_kind() -> String {
    "clear".to_string()
}

fn default_true_meta() -> bool {
    true
}

impl WorldMetaSave {
    pub fn write_atomic(save_root: &Path, meta: &Self) -> Result<(), StorageError> {
        fs::create_dir_all(save_root)?;
        let path = save_root.join(WORLD_META_FILE);
        let tmp_path = save_root.join(format!("{WORLD_META_FILE}.tmp"));
        let json =
            serde_json::to_vec_pretty(meta).map_err(|e| StorageError::MetaJson(e.to_string()))?;
        {
            let mut f = File::create(&tmp_path)?;
            f.write_all(&json)?;
            f.sync_all()?;
        }
        fs::rename(&tmp_path, path)?;
        Ok(())
    }

    pub fn read_raw_json(save_root: &Path) -> Result<Option<serde_json::Value>, StorageError> {
        let path = save_root.join(WORLD_META_FILE);
        if !path.is_file() {
            return Ok(None);
        }
        let raw = fs::read_to_string(&path)?;
        let val: serde_json::Value =
            serde_json::from_str(&raw).map_err(|e| StorageError::MetaJson(e.to_string()))?;
        Ok(Some(val))
    }
}
