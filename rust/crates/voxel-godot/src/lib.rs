mod editor_bridge;
mod mesh_upload;
mod rid_renderer;
mod world_node;

use godot::prelude::*;

pub use editor_bridge::EditorToolBridge;
pub use world_node::{OurWorld, VoxelWorldBridge};

struct EveryonesGameExtension;

#[gdextension]
unsafe impl ExtensionLibrary for EveryonesGameExtension {}
