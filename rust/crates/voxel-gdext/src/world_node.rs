use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use godot::classes::{Material, MeshInstance3D, ShaderMaterial};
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
    chunk_verts: HashMap<ChunkPos, i32>,
    total_vertices: i32,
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
            chunk_verts: HashMap::new(),
            total_vertices: 0,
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
                let mut rt = SimRuntime::new(seed as u64, Arc::new(reg));
                rt.ensure_chunks_around_player(3);
                self.runtime = Some(rt);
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
    pub fn init_world_with_storage(
        &mut self,
        data_dir: GString,
        seed: i64,
        save_dir: GString,
    ) -> bool {
        let path_str = data_dir.to_string();
        let save_str = save_dir.to_string();
        match GameDataRegistry::load_from_dir(Path::new(&path_str)) {
            Ok(reg) => {
                let mut rt = SimRuntime::new_with_storage(
                    seed as u64,
                    Arc::new(reg),
                    PathBuf::from(save_str),
                );
                rt.ensure_chunks_around_player(3);
                self.runtime = Some(rt);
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
        let mat_upcast = material.clone().upcast::<Material>();
        for node in self.chunk_nodes.values_mut() {
            node.set_material_override(&mat_upcast);
        }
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
    pub fn get_total_vertices(&self) -> i32 {
        self.total_vertices
    }

    #[func]
    pub fn get_surface_height(&mut self, wx: i32, wz: i32) -> i32 {
        if let Some(rt) = self.runtime.as_mut() {
            rt.surface_height_at(wx, wz)
        } else {
            0
        }
    }

    #[func]
    #[allow(clippy::too_many_arguments)]
    pub fn raycast_voxel(
        &self,
        ox: f32,
        oy: f32,
        oz: f32,
        dx: f32,
        dy: f32,
        dz: f32,
        max_dist: f32,
    ) -> VarDictionary {
        let mut dict = VarDictionary::new();
        if let Some(rt) = self.runtime.as_ref() {
            if let Some(hit) = rt.raycast_voxel([ox, oy, oz], [dx, dy, dz], max_dist) {
                let place_x = hit.pos.x + hit.normal[0];
                let place_y = hit.pos.y + hit.normal[1];
                let place_z = hit.pos.z + hit.normal[2];
                let _ = dict.insert("hit", true);
                let _ = dict.insert("x", hit.pos.x);
                let _ = dict.insert("y", hit.pos.y);
                let _ = dict.insert("z", hit.pos.z);
                let _ = dict.insert("nx", hit.normal[0]);
                let _ = dict.insert("ny", hit.normal[1]);
                let _ = dict.insert("nz", hit.normal[2]);
                let _ = dict.insert("place_x", place_x);
                let _ = dict.insert("place_y", place_y);
                let _ = dict.insert("place_z", place_z);
                return dict;
            }
        }
        let _ = dict.insert("hit", false);
        dict
    }

    #[func]
    pub fn save_all_dirty(&mut self) -> bool {
        if let Some(rt) = self.runtime.as_mut() {
            rt.flush_all_dirty_to_storage();
            true
        } else {
            false
        }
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
            if let Some(old_verts) = self.chunk_verts.remove(&pos) {
                self.total_vertices -= old_verts;
            }

            let vert_count = mesh_data.positions.len() as i32;
            if let Some(node) = create_chunk_node(pos, &mesh_data, self.chunk_material.as_ref()) {
                self.base_mut().add_child(&node);
                self.chunk_nodes.insert(pos, node);
                self.chunk_verts.insert(pos, vert_count);
                self.total_vertices += vert_count;
            }
        }
    }
}
