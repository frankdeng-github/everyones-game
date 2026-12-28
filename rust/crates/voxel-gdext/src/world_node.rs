use std::collections::HashMap;
use std::path::Path;
use std::sync::Arc;

use godot::classes::{MeshInstance3D, ShaderMaterial};
use godot::prelude::*;
use voxel_core::ChunkPos;
use voxel_data::GameDataRegistry;
use voxel_sim::{SimCommand, SimEvent, SimRuntime};

use crate::mesh_upload::create_chunk_node;

const FIXED_DT: f64 = 1.0 / 20.0;
const MAX_CHUNKS_PER_FRAME: usize = 4;

#[derive(GodotClass)]
#[class(base=Node3D)]
pub struct PixelRealmWorld {
    base: Base<Node3D>,
    runtime: Option<SimRuntime>,
    accumulator: f64,
    chunk_material: Option<Gd<ShaderMaterial>>,
    chunk_nodes: HashMap<ChunkPos, Gd<MeshInstance3D>>,
}

#[godot_api]
impl INode3D for PixelRealmWorld {
    fn init(base: Base<Node3D>) -> Self {
        Self {
            base,
            runtime: None,
            accumulator: 0.0,
            chunk_material: None,
            chunk_nodes: HashMap::new(),
        }
    }

    fn process(&mut self, delta: f64) {
        if self.runtime.is_none() {
            return;
        }

        self.accumulator += delta.clamp(0.0, 0.25);
        while self.accumulator >= FIXED_DT {
            self.step(FIXED_DT);
            self.accumulator -= FIXED_DT;
        }

        self.upload_ready_chunks(MAX_CHUNKS_PER_FRAME);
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
                self.accumulator = 0.0;
                true
            }
            Err(e) => {
                let msg = GString::from(e.to_string().as_str());
                self.base_mut()
                    .emit_signal("sim_error", &[msg.to_variant()]);
                false
            }
        }
    }

    #[func]
    pub fn set_chunk_material(&mut self, material: Gd<ShaderMaterial>) {
        self.chunk_material = Some(material);
    }

    #[func]
    pub fn step(&mut self, dt: f64) {
        let Some(rt) = self.runtime.as_mut() else {
            return;
        };
        let events = rt.tick(dt as f32);
        let mut emit_snapshot = false;

        for ev in events {
            match ev {
                SimEvent::ChunkDirty { pos } => {
                    self.base_mut().emit_signal(
                        "chunk_dirty",
                        &[pos.x.to_variant(), pos.y.to_variant(), pos.z.to_variant()],
                    );
                }
                SimEvent::Error { message } => {
                    let msg = GString::from(message.as_str());
                    self.base_mut()
                        .emit_signal("sim_error", &[msg.to_variant()]);
                }
                SimEvent::InventoryChanged
                | SimEvent::CompanionUpdated { .. }
                | SimEvent::Crafted { .. } => {
                    emit_snapshot = true;
                }
                SimEvent::MeshReady { .. } => {}
            }
        }

        if emit_snapshot {
            let snap_json = self.get_snapshot_json();
            self.base_mut()
                .emit_signal("snapshot_updated", &[snap_json.to_variant()]);
        }

        self.upload_ready_chunks(MAX_CHUNKS_PER_FRAME);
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
            Err(e) => {
                let msg = GString::from(format!("Invalid command JSON: {e}").as_str());
                self.base_mut()
                    .emit_signal("sim_error", &[msg.to_variant()]);
                false
            }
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
    pub fn get_chunk_count(&self) -> i32 {
        self.chunk_nodes.len() as i32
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

    fn upload_ready_chunks(&mut self, max_count: usize) {
        let ready = {
            let Some(rt) = self.runtime.as_mut() else {
                return;
            };
            rt.drain_ready_meshes(max_count)
        };

        for (pos, mesh_data) in ready {
            if let Some(mut old_node) = self.chunk_nodes.remove(&pos) {
                old_node.queue_free();
            }

            if let Some(node) = create_chunk_node(pos, &mesh_data, self.chunk_material.as_ref()) {
                self.base_mut().add_child(&node);
                self.chunk_nodes.insert(pos, node);
            }
        }
    }
}
