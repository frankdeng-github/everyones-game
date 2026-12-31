use std::collections::BTreeMap;

use schemars::JsonSchema;
use serde::{Deserialize, Serialize};

use crate::registry::DataError;
use crate::resource_id::ResourceId;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum ItemKind {
    Block,
    #[default]
    Material,
    Weapon,
    Tool,
    Consumable,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum ToolKind {
    #[default]
    None,
    Pickaxe,
    Axe,
    Shovel,
    Sword,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum GameMode {
    #[default]
    Survival,
    Creative,
}

impl GameMode {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Survival => "survival",
            Self::Creative => "creative",
        }
    }

    pub fn parse_loose(raw: &str) -> Option<Self> {
        match raw.trim().to_ascii_lowercase().as_str() {
            "survival" | "s" | "0" => Some(Self::Survival),
            "creative" | "c" | "1" => Some(Self::Creative),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum EntityCategory {
    Player,
    Companion,
    Npc,
    #[default]
    Creature,
    Monster,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum EntityFaction {
    Player,
    Friendly,
    #[default]
    Passive,
    Neutral,
    Hostile,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum EntityVisualType {
    #[default]
    #[serde(rename = "sprite_2d")]
    Sprite2d,
    VoxelModel,
    #[serde(rename = "model_3d")]
    Model3d,
}

impl EntityVisualType {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Sprite2d => "sprite_2d",
            Self::VoxelModel => "voxel_model",
            Self::Model3d => "model_3d",
        }
    }

    pub fn is_3d(self) -> bool {
        matches!(self, Self::VoxelModel | Self::Model3d)
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum EntityAiProfile {
    PlayerControlled,
    GatherCompanion,
    StaticNpc,
    #[default]
    WanderFlee,
    GuardRetaliate,
    PatrolChaseMelee,
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct BlockSoundOverrides {
    #[serde(rename = "break", default, skip_serializing_if = "Option::is_none")]
    pub break_sfx: Option<String>,
    #[serde(rename = "place", default, skip_serializing_if = "Option::is_none")]
    pub place_sfx: Option<String>,
    #[serde(rename = "step", default, skip_serializing_if = "Option::is_none")]
    pub step_sfx: Option<String>,
    #[serde(rename = "interact", default, skip_serializing_if = "Option::is_none")]
    pub interact_sfx: Option<String>,
}

impl BlockSoundOverrides {
    pub fn is_empty(&self) -> bool {
        self.break_sfx.as_deref().unwrap_or("").is_empty()
            && self.place_sfx.as_deref().unwrap_or("").is_empty()
            && self.step_sfx.as_deref().unwrap_or("").is_empty()
            && self.interact_sfx.as_deref().unwrap_or("").is_empty()
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct ItemSoundOverrides {
    #[serde(rename = "use", default, skip_serializing_if = "Option::is_none")]
    pub use_sfx: Option<String>,
    #[serde(rename = "hit", default, skip_serializing_if = "Option::is_none")]
    pub hit_sfx: Option<String>,
    #[serde(rename = "place", default, skip_serializing_if = "Option::is_none")]
    pub place_sfx: Option<String>,
}

impl ItemSoundOverrides {
    pub fn is_empty(&self) -> bool {
        self.use_sfx.as_deref().unwrap_or("").is_empty()
            && self.hit_sfx.as_deref().unwrap_or("").is_empty()
            && self.place_sfx.as_deref().unwrap_or("").is_empty()
    }
}

#[derive(Debug, Clone, Default, PartialEq, Eq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct EntitySoundOverrides {
    #[serde(rename = "hurt", default, skip_serializing_if = "Option::is_none")]
    pub hurt_sfx: Option<String>,
    #[serde(rename = "attack", default, skip_serializing_if = "Option::is_none")]
    pub attack_sfx: Option<String>,
    #[serde(rename = "interact", default, skip_serializing_if = "Option::is_none")]
    pub interact_sfx: Option<String>,
}

impl EntitySoundOverrides {
    pub fn is_empty(&self) -> bool {
        self.hurt_sfx.as_deref().unwrap_or("").is_empty()
            && self.attack_sfx.as_deref().unwrap_or("").is_empty()
            && self.interact_sfx.as_deref().unwrap_or("").is_empty()
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct SoundGroupDef {
    pub key: String,
    pub name: String,
    #[serde(rename = "break", default, skip_serializing_if = "Option::is_none")]
    pub break_sfx: Option<String>,
    #[serde(rename = "place", default, skip_serializing_if = "Option::is_none")]
    pub place_sfx: Option<String>,
    #[serde(rename = "step", default, skip_serializing_if = "Option::is_none")]
    pub step_sfx: Option<String>,
    #[serde(rename = "interact", default, skip_serializing_if = "Option::is_none")]
    pub interact_sfx: Option<String>,
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct BlockTextures {
    pub top: String,
    pub side: String,
    pub bottom: String,
}

#[derive(Debug, Clone, PartialEq, Serialize, Deserialize, JsonSchema)]
#[serde(tag = "type", rename_all = "snake_case")]
pub enum BlockComponent {
    Solid {
        hardness: f32,
        #[serde(default)]
        blast_resistance: f32,
    },
    Transparent,
    LightEmitter {
        level: u8,
    },
    LootDrop {
        item: String,
        #[serde(default = "default_one_u16")]
        count: u16,
    },
    Container {
        slots: u16,
        layout_id: String,
    },
    Interactable {
        #[serde(default)]
        trigger_graph: Option<String>,
        #[serde(default)]
        script: Option<String>,
    },
    Tickable {
        interval_ticks: u32,
        #[serde(default)]
        trigger_graph: Option<String>,
        #[serde(default)]
        script: Option<String>,
    },
    Sounds {
        #[serde(default, skip_serializing_if = "Option::is_none")]
        group: Option<String>,
        #[serde(default, skip_serializing_if = "Option::is_none")]
        overrides: Option<BlockSoundOverrides>,
    },
}

fn default_slipperiness() -> f32 {
    0.6
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct BlockDef {
    #[serde(default)]
    pub id: u16,
    pub key: String,
    pub name: String,
    #[serde(default)]
    pub solid: bool,
    #[serde(default)]
    pub transparent: bool,
    #[serde(default)]
    pub hardness: f32,
    #[serde(default)]
    pub light_emission: u8,
    pub textures: BlockTextures,
    #[serde(default)]
    pub drop_item: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub preferred_tool: Option<ToolKind>,
    #[serde(default)]
    pub requires_tool: bool,
    #[serde(default)]
    pub min_harvest_tier: u8,
    #[serde(default = "default_slipperiness")]
    pub slipperiness: f32,
    #[serde(default)]
    pub replaceable: bool,
    #[serde(default)]
    pub gravity_fall: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sound_group: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sounds: Option<BlockSoundOverrides>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub components: Vec<BlockComponent>,
}

impl BlockDef {
    /// Bidirectional normalization between legacy flat fields and `components`:
    /// - If `components` is empty, populates `components` from legacy flat fields (`solid`, `transparent`, `light_emission`, `drop_item`).
    /// - If `components` is non-empty, updates legacy flat fields (`solid`, `transparent`, `hardness`, `light_emission`, `drop_item`) from `components`.
    pub fn normalize_components(&mut self) {
        if self.components.is_empty() {
            if self.solid {
                self.components.push(BlockComponent::Solid {
                    hardness: self.hardness,
                    blast_resistance: self.hardness,
                });
            }
            if self.transparent {
                self.components.push(BlockComponent::Transparent);
            }
            if self.light_emission > 0 {
                self.components.push(BlockComponent::LightEmitter {
                    level: self.light_emission,
                });
            }
            if let Some(ref item) = self.drop_item {
                self.components.push(BlockComponent::LootDrop {
                    item: item.clone(),
                    count: 1,
                });
            }
        } else {
            for comp in &self.components {
                match comp {
                    BlockComponent::Solid { hardness, .. } => {
                        self.solid = true;
                        self.hardness = *hardness;
                    }
                    BlockComponent::Transparent => {
                        self.transparent = true;
                    }
                    BlockComponent::LightEmitter { level } => {
                        self.light_emission = *level;
                    }
                    BlockComponent::LootDrop { item, .. } => {
                        self.drop_item = Some(item.clone());
                    }
                    BlockComponent::Sounds { group, overrides } => {
                        if group.is_some() {
                            self.sound_group = group.clone();
                        }
                        if overrides.is_some() {
                            self.sounds = overrides.clone();
                        }
                    }
                    _ => {}
                }
            }
        }
    }
}

fn default_mining_speed() -> f32 {
    1.0
}

fn default_attack_speed() -> f32 {
    4.0
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct ItemDef {
    pub key: String,
    pub name: String,
    pub max_stack: u16,
    pub place_block: Option<String>,
    #[serde(default)]
    pub kind: Option<ItemKind>,
    #[serde(default)]
    pub attack_damage: f32,
    #[serde(default = "default_attack_speed")]
    pub attack_speed: f32,
    #[serde(default)]
    pub heal_amount: f32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tool_type: Option<ToolKind>,
    #[serde(default = "default_mining_speed")]
    pub mining_speed: f32,
    #[serde(default)]
    pub harvest_tier: u8,
    #[serde(default)]
    pub max_durability: u16,
    #[serde(default)]
    pub food_hunger: u8,
    #[serde(default)]
    pub food_saturation: f32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sounds: Option<ItemSoundOverrides>,
}

impl ItemDef {
    pub fn resolved_kind(&self) -> ItemKind {
        if let Some(k) = self.kind {
            k
        } else if self.place_block.is_some() {
            ItemKind::Block
        } else if self.tool_type.is_some_and(|t| t != ToolKind::None) {
            ItemKind::Tool
        } else {
            ItemKind::Material
        }
    }

    pub fn resolved_tool_kind(&self) -> ToolKind {
        if let Some(t) = self.tool_type {
            t
        } else if matches!(self.kind, Some(ItemKind::Weapon)) {
            ToolKind::Sword
        } else {
            ToolKind::None
        }
    }
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct RecipeIngredient {
    pub item: String,
    pub count: u16,
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct RecipeDef {
    pub key: String,
    pub name: String,
    pub inputs: Vec<RecipeIngredient>,
    pub output: RecipeIngredient,
}

fn default_map_color() -> String {
    "#6ba353".to_string()
}

fn default_one_f32() -> f32 {
    1.0
}

fn default_structure_chance() -> f32 {
    0.02
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct BiomeDef {
    pub key: String,
    pub name: String,
    pub base_height: i32,
    pub height_amplitude: i32,
    pub surface_block: String,
    pub subsurface_block: String,
    pub deep_block: String,
    #[serde(default = "default_map_color")]
    pub map_color: String,
    #[serde(default = "default_one_f32")]
    pub weight: f32,
    #[serde(default = "default_one_f32")]
    pub tree_density: f32,
    #[serde(default = "default_structure_chance")]
    pub structure_chance: f32,
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct LootDropDef {
    pub item: String,
    #[serde(default = "default_one_u16")]
    pub min_count: u16,
    #[serde(default = "default_one_u16")]
    pub max_count: u16,
    #[serde(default = "default_one_f32")]
    pub chance: f32,
}

fn default_one_u16() -> u16 {
    1
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct EntitySpawnRules {
    #[serde(default)]
    pub biomes: Vec<String>,
    #[serde(default = "default_one_u16")]
    pub weight: u16,
    #[serde(default = "default_max_nearby")]
    pub max_nearby: u8,
    #[serde(default = "default_one_u8")]
    pub min_group: u8,
    #[serde(default = "default_one_u8")]
    pub max_group: u8,
}

fn default_max_nearby() -> u8 {
    4
}

fn default_one_u8() -> u8 {
    1
}

fn default_attack_range() -> f32 {
    1.8
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct EntityDef {
    pub key: String,
    pub name: String,
    pub max_hp: f32,
    pub move_speed: f32,
    pub width: f32,
    pub height: f32,
    #[serde(default)]
    pub category: Option<EntityCategory>,
    #[serde(default)]
    pub faction: Option<EntityFaction>,
    #[serde(default)]
    pub visual_type: EntityVisualType,
    #[serde(default)]
    pub sprite: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub model: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub art_prompt: Option<String>,
    #[serde(default)]
    pub ai_profile: Option<EntityAiProfile>,
    #[serde(default)]
    pub attack_damage: f32,
    #[serde(default = "default_attack_range")]
    pub attack_range: f32,
    #[serde(default = "default_one_f32")]
    pub attack_cooldown: f32,
    #[serde(default)]
    pub aggro_range: f32,
    #[serde(default)]
    pub drops: Vec<LootDropDef>,
    #[serde(default)]
    pub spawn_rules: Option<EntitySpawnRules>,
    #[serde(default)]
    pub dialogue: Vec<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sounds: Option<EntitySoundOverrides>,
}

impl EntityDef {
    pub fn resolved_category(&self) -> EntityCategory {
        if let Some(c) = self.category {
            return c;
        }
        match self.key.as_str() {
            "player" => EntityCategory::Player,
            "pixel_companion" => EntityCategory::Companion,
            _ => EntityCategory::Creature,
        }
    }

    pub fn resolved_faction(&self) -> EntityFaction {
        if let Some(f) = self.faction {
            return f;
        }
        match self.resolved_category() {
            EntityCategory::Player => EntityFaction::Player,
            EntityCategory::Companion | EntityCategory::Npc => EntityFaction::Friendly,
            EntityCategory::Creature => EntityFaction::Passive,
            EntityCategory::Monster => EntityFaction::Hostile,
        }
    }

    pub fn resolved_sprite(&self) -> &str {
        if let Some(s) = &self.sprite {
            return s.as_str();
        }
        match self.key.as_str() {
            "player" => "hero",
            "pixel_companion" => "companion",
            other => other,
        }
    }

    pub fn resolved_model(&self) -> &str {
        if let Some(m) = &self.model {
            if !m.is_empty() {
                return m.as_str();
            }
        }
        self.resolved_sprite()
    }

    pub fn resolved_ai_profile(&self) -> EntityAiProfile {
        if let Some(ai) = self.ai_profile {
            return ai;
        }
        match self.resolved_category() {
            EntityCategory::Player => EntityAiProfile::PlayerControlled,
            EntityCategory::Companion => EntityAiProfile::GatherCompanion,
            EntityCategory::Npc => EntityAiProfile::StaticNpc,
            EntityCategory::Creature => EntityAiProfile::WanderFlee,
            EntityCategory::Monster => EntityAiProfile::PatrolChaseMelee,
        }
    }
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct StructureDef {
    pub key: String,
    pub name: String,
    pub size: [u16; 3],
    #[serde(default)]
    pub anchor: [i32; 3],
    #[serde(default)]
    pub biomes: Vec<String>,
    pub palette: BTreeMap<String, String>,
    pub layers: Vec<Vec<String>>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum MapRegionShape {
    #[default]
    Circle,
    Rect,
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct MapRegionOverride {
    pub id: String,
    pub name: String,
    #[serde(default)]
    pub shape: MapRegionShape,
    pub center_x: i32,
    pub center_z: i32,
    pub radius_x: i32,
    pub radius_z: i32,
    #[serde(default)]
    pub biome: Option<String>,
    #[serde(default)]
    pub height_offset: i32,
    #[serde(default)]
    pub flatten_height: Option<i32>,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum MapMarkerKind {
    PlayerSpawn,
    Npc,
    MonsterNest,
    CreatureHabitat,
    Structure,
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct MapMarkerDef {
    pub id: String,
    pub kind: MapMarkerKind,
    pub label: String,
    pub x: i32,
    pub z: i32,
    #[serde(default)]
    pub y_override: Option<i32>,
    #[serde(default)]
    pub entity_key: Option<String>,
    #[serde(default)]
    pub structure_key: Option<String>,
    #[serde(default = "default_one_u8")]
    pub count: u8,
    #[serde(default)]
    pub radius: u16,
    #[serde(default)]
    pub respawn_secs: u16,
}

fn default_cave_threshold() -> f32 {
    0.42
}

fn default_ore_threshold() -> f32 {
    0.48
}

fn default_biome_scale() -> f64 {
    0.008
}

fn default_terrain_scale() -> f64 {
    0.02
}

fn default_true() -> bool {
    true
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct WorldGenParams {
    #[serde(default)]
    pub sea_level: i32,
    #[serde(default = "default_cave_threshold")]
    pub cave_threshold: f32,
    #[serde(default = "default_ore_threshold")]
    pub ore_threshold: f32,
    #[serde(default = "default_biome_scale")]
    pub biome_scale: f64,
    #[serde(default = "default_terrain_scale")]
    pub terrain_scale: f64,
    #[serde(default = "default_one_f32")]
    pub tree_multiplier: f32,
    #[serde(default = "default_true")]
    pub enable_caves: bool,
    #[serde(default = "default_true")]
    pub enable_trees: bool,
    #[serde(default = "default_true")]
    pub enable_structures: bool,
}

impl Default for WorldGenParams {
    fn default() -> Self {
        Self {
            sea_level: 0,
            cave_threshold: default_cave_threshold(),
            ore_threshold: default_ore_threshold(),
            biome_scale: default_biome_scale(),
            terrain_scale: default_terrain_scale(),
            tree_multiplier: 1.0,
            enable_caves: true,
            enable_trees: true,
            enable_structures: true,
        }
    }
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct WorldPresetDef {
    pub key: String,
    pub name: String,
    #[serde(default)]
    pub description: String,
    pub seed: u64,
    pub spawn: [i32; 3],
    #[serde(default)]
    pub gen: WorldGenParams,
    #[serde(default)]
    pub enabled_biomes: Vec<String>,
    #[serde(default)]
    pub region_overrides: Vec<MapRegionOverride>,
    #[serde(default)]
    pub markers: Vec<MapMarkerDef>,
}

fn default_active_map() -> String {
    "sunlit_grove".to_string()
}

#[derive(Debug, Clone, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct WorkbenchState {
    #[serde(default = "default_active_map")]
    pub active_map: String,
}

impl Default for WorkbenchState {
    fn default() -> Self {
        Self {
            active_map: default_active_map(),
        }
    }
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

impl StructureDef {
    pub fn resource_id(&self) -> Result<ResourceId, DataError> {
        ResourceId::parse(&self.key)
    }
}

impl WorldPresetDef {
    pub fn resource_id(&self) -> Result<ResourceId, DataError> {
        ResourceId::parse(&self.key)
    }
}

impl SoundGroupDef {
    pub fn resource_id(&self) -> Result<ResourceId, DataError> {
        ResourceId::parse(&self.key)
    }
}
