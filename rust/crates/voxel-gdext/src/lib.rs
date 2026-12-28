mod mesh_upload;
mod world_node;

use godot::prelude::*;

pub use world_node::PixelRealmWorld;

struct PixelRealmExtension;

#[gdextension]
unsafe impl ExtensionLibrary for PixelRealmExtension {}
