use std::path::Path;
use std::sync::Arc;

use godot::prelude::*;
use voxel_data::GameDataRegistry;
use voxel_sim::{SimCommand, SimRuntime};

struct PixelRealmExtension;

#[gdextension]
unsafe impl ExtensionLibrary for PixelRealmExtension {}

#[derive(GodotClass)]
#[class(base=Node3D)]
pub struct PixelRealmWorld {
    base: Base<Node3D>,
    runtime: Option<SimRuntime>,
}

#[godot_api]
impl INode3D for PixelRealmWorld {
    fn init(base: Base<Node3D>) -> Self {
        Self {
            base,
            runtime: None,
        }
    }
}

#[godot_api]
impl PixelRealmWorld {
    #[signal]
    fn chunk_dirty(cx: i32, cy: i32, cz: i32);

    #[signal]
    fn snapshot_updated(snapshot_json: GString);

    #[signal]
    fn sim_error(message: GString);

    #[func]
    pub fn init_world(&mut self, data_dir: GString, seed: i64) -> bool {
        let path_str = data_dir.to_string();
        match GameDataRegistry::load_from_dir(Path::new(&path_str)) {
            Ok(reg) => {
                self.runtime = Some(SimRuntime::new(seed as u64, Arc::new(reg)));
                true
            }
            Err(e) => {
                let msg = GString::from(e.to_string().as_str());
                self.base_mut().emit_signal("sim_error", &[msg.to_variant()]);
                false
            }
        }
    }

    #[func]
    pub fn step(&mut self, dt: f64) {
        if let Some(rt) = self.runtime.as_mut() {
            let _events = rt.tick(dt as f32);
        }
    }

    #[func]
    pub fn send_command_json(&mut self, cmd_json: GString) -> bool {
        let Some(rt) = self.runtime.as_mut() else {
            return false;
        };
        let s = cmd_json.to_string();
        match serde_json::from_str::<SimCommand>(&s) {
            Ok(cmd) => {
                rt.enqueue(cmd);
                true
            }
            Err(_) => false,
        }
    }

    #[func]
    pub fn get_snapshot_json(&self) -> GString {
        if let Some(rt) = self.runtime.as_ref() {
            let snap = rt.snapshot();
            let json = serde_json::to_string(&snap).unwrap_or_else(|_| "{}".to_string());
            GString::from(json.as_str())
        } else {
            GString::from("{}")
        }
    }

    #[func]
    pub fn get_chunk_mesh_dict(&self, _cx: i32, _cy: i32, _cz: i32) -> VarDictionary {
        VarDictionary::new()
    }

    #[func]
    pub fn get_texture_layers(&self) -> PackedStringArray {
        let mut arr = PackedStringArray::new();
        if let Some(rt) = self.runtime.as_ref() {
            for name in &rt.registry.texture_layers {
                arr.push(&GString::from(name.as_str()));
            }
        }
        arr
    }
}
