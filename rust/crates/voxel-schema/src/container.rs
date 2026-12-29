use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
pub struct ContainerLayoutDef {
    pub id: String,
    pub title: String,
    pub rows: u16,
    pub cols: u16,
    #[serde(default)]
    pub slots: Vec<ContainerSlotDef>,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
pub struct ContainerSlotDef {
    pub index: u16,
    #[serde(default)]
    pub label: String,
    #[serde(default)]
    pub accept_tags: Vec<String>,
}
