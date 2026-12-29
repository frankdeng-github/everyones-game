use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

pub const CURRENT_PROJECT_SCHEMA_VERSION: u32 = 3;

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
pub struct ProjectManifest {
    pub schema_version: u32,
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub description: String,
    #[serde(default = "default_namespace")]
    pub namespace: String,
    #[serde(default = "default_true")]
    pub extends_base_pack: bool,
    #[serde(default = "default_active_map")]
    pub active_map: String,
    #[serde(default)]
    pub ai: ProjectAiConfig,
    #[serde(default)]
    pub export: ProjectExportConfig,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
pub struct ProjectAiConfig {
    #[serde(default)]
    pub style_prompt: String,
    #[serde(default)]
    pub palette_hints: Vec<String>,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Serialize, Deserialize, JsonSchema)]
pub struct ProjectExportConfig {
    #[serde(default)]
    pub target_platforms: Vec<String>,
    #[serde(default)]
    pub bundle_base_pack: bool,
}

fn default_namespace() -> String {
    crate::DEFAULT_NAMESPACE.to_string()
}

fn default_true() -> bool {
    true
}

fn default_active_map() -> String {
    "overworld".to_string()
}
