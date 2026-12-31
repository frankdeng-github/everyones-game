use schemars::schema_for;
use serde_json::{json, Value};

use crate::container::ContainerLayoutDef;
use crate::project::ProjectManifest;
use crate::trigger::TriggerGraphDef;
use crate::types::{
    BiomeDef, BlockDef, EntityDef, ItemDef, RecipeDef, SoundGroupDef, StructureDef, WorldPresetDef,
};
use crate::visual_profile::VisualProfileDef;

pub fn export_all_schemas() -> Value {
    json!({
        "project": schema_for!(ProjectManifest),
        "block": schema_for!(BlockDef),
        "item": schema_for!(ItemDef),
        "recipe": schema_for!(RecipeDef),
        "entity": schema_for!(EntityDef),
        "biome": schema_for!(BiomeDef),
        "sound_group": schema_for!(SoundGroupDef),
        "structure": schema_for!(StructureDef),
        "world_preset": schema_for!(WorldPresetDef),
        "container_layout": schema_for!(ContainerLayoutDef),
        "trigger_graph": schema_for!(TriggerGraphDef),
        "visual_profile": schema_for!(VisualProfileDef),
    })
}
