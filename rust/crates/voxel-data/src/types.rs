use serde::{Deserialize, Serialize};

use crate::registry::DataError;
use crate::resource_id::ResourceId;

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct BlockTextures {
    pub top: String,
    pub side: String,
    pub bottom: String,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct BlockDef {
    pub id: u16,
    pub key: String,
    pub name: String,
    pub solid: bool,
    pub transparent: bool,
    pub hardness: f32,
    pub light_emission: u8,
    pub textures: BlockTextures,
    pub drop_item: Option<String>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct ItemDef {
    pub key: String,
    pub name: String,
    pub max_stack: u16,
    pub place_block: Option<String>,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct RecipeIngredient {
    pub item: String,
    pub count: u16,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct RecipeDef {
    pub key: String,
    pub name: String,
    pub inputs: Vec<RecipeIngredient>,
    pub output: RecipeIngredient,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct BiomeDef {
    pub key: String,
    pub name: String,
    pub base_height: i32,
    pub height_amplitude: i32,
    pub surface_block: String,
    pub subsurface_block: String,
    pub deep_block: String,
}

#[derive(Debug, Clone, Deserialize, Serialize)]
#[serde(deny_unknown_fields)]
pub struct EntityDef {
    pub key: String,
    pub name: String,
    pub max_hp: f32,
    pub move_speed: f32,
    pub width: f32,
    pub height: f32,
}

impl BlockDef {
    pub fn resource_id(&self) -> Result<ResourceId, DataError> {
        ResourceId::parse(&self.key)
    }
}

impl ItemDef {
    pub fn resource_id(&self) -> Result<ResourceId, DataError> {
        ResourceId::parse(&self.key)
    }
}

impl RecipeDef {
    pub fn resource_id(&self) -> Result<ResourceId, DataError> {
        ResourceId::parse(&self.key)
    }
}

impl BiomeDef {
    pub fn resource_id(&self) -> Result<ResourceId, DataError> {
        ResourceId::parse(&self.key)
    }
}

impl EntityDef {
    pub fn resource_id(&self) -> Result<ResourceId, DataError> {
        ResourceId::parse(&self.key)
    }
}
