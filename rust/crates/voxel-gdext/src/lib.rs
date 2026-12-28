mod mesh_upload;
mod world_node;

use godot::prelude::*;

pub use world_node::OurWorld;

struct EveryonesGameExtension;

#[gdextension]
unsafe impl ExtensionLibrary for EveryonesGameExtension {}
