use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use godot::classes::{Material, MeshInstance3D, ShaderMaterial};
use godot::prelude::*;
use voxel_core::DimChunkPos;
use voxel_core::IntegratedServer;
use voxel_core::{LocalTransport, SimCommand};
use voxel_mesher::ClientWorld;
use voxel_schema::GameDataRegistry;

use crate::mesh_upload::create_chunk_node;

const FIXED_DT: f64 = 1.0 / 20.0;
const MAX_CHUNKS_PER_FRAME: usize = 4;

#[derive(GodotClass)]
#[class(base=Node3D)]
pub struct OurWorld {
    base: Base<Node3D>,
    server: Option<IntegratedServer>,
    client: Option<ClientWorld>,
    accumulator: f64,
    chunk_material: Option<Gd<ShaderMaterial>>,
    chunk_nodes: HashMap<DimChunkPos, Gd<MeshInstance3D>>,
    chunk_verts: HashMap<DimChunkPos, i32>,
    total_vertices: i32,
}

#[godot_api]
impl INode3D for OurWorld {
    fn init(base: Base<Node3D>) -> Self {
        Self {
            base,
            server: None,
            client: None,
            accumulator: 0.0,
            chunk_material: None,
            chunk_nodes: HashMap::new(),
            chunk_verts: HashMap::new(),
            total_vertices: 0,
        }
    }

    fn process(&mut self, delta: f64) {
        if self.server.is_none() || self.client.is_none() {
            return;
        }

        self.accumulator += delta.clamp(0.0, 0.25);
        while self.accumulator >= FIXED_DT {
            self.step(FIXED_DT);
            self.accumulator -= FIXED_DT;
        }

        self.poll_client_and_upload(MAX_CHUNKS_PER_FRAME);
    }
}

#[godot_api]
impl OurWorld {
    #[signal]
    fn snapshot_updated(snapshot_json: GString);

    #[signal]
    fn sim_error(message: GString);

    #[signal]
    fn command_output(ok: bool, message: GString);

    #[func]
    pub fn init_world(&mut self, data_dir: GString, seed: i64) -> bool {
        self.init_internal(&data_dir.to_string(), &[], seed as u64, None)
    }

    #[func]
    pub fn export_schemas_json(&self) -> GString {
        let schemas = voxel_schema::export_all_schemas();
        GString::from(&serde_json::to_string_pretty(&schemas).unwrap_or_default())
    }

    #[func]
    pub fn init_project(
        &mut self,
        base_pack_dir: GString,
        project_dir: GString,
        save_dir: GString,
    ) -> bool {
        let base_str = base_pack_dir.to_string();
        let base_opt = if base_str.is_empty() {
            None
        } else {
            Some(PathBuf::from(&base_str))
        };
        let proj_path = PathBuf::from(project_dir.to_string());
        let loaded = match voxel_schema::ProjectLoader::load(base_opt.as_deref(), &proj_path) {
            Ok(p) => p,
            Err(e) => {
                godot_error!("init_project failed: {e}");
                return false;
            }
        };
        let save_str = save_dir.to_string();
        let save_opt = if save_str.is_empty() {
            None
        } else {
            Some(PathBuf::from(save_str))
        };
        let data_dir = if base_str.is_empty() {
            proj_path.to_string_lossy().to_string()
        } else {
            base_str
        };
        let _ = loaded;
        self.init_internal(&data_dir, &[proj_path], 42, save_opt)
    }

    #[func]
    pub fn init_world_with_storage(
        &mut self,
        data_dir: GString,
        seed: i64,
        save_dir: GString,
    ) -> bool {
        self.init_internal(
            &data_dir.to_string(),
            &[],
            seed as u64,
            Some(PathBuf::from(save_dir.to_string())),
        )
    }

    #[func]
    pub fn init_world_with_packs(
        &mut self,
        data_dir: GString,
        pack_dirs: PackedStringArray,
        seed: i64,
        save_dir: GString,
    ) -> bool {
        let overlays: Vec<PathBuf> = pack_dirs
            .as_slice()
            .iter()
            .map(|s| PathBuf::from(s.to_string()))
            .collect();
        let save_str = save_dir.to_string();
        let save_opt = if save_str.is_empty() {
            None
        } else {
            Some(PathBuf::from(save_str))
        };
        self.init_internal(&data_dir.to_string(), &overlays, seed as u64, save_opt)
    }

    #[func]
    pub fn init_world_with_preset(
        &mut self,
        data_dir: GString,
        preset_key: GString,
        save_dir: GString,
    ) -> bool {
        let preset_str = preset_key.to_string();
        let preset_opt = if preset_str.is_empty() {
            None
        } else {
            Some(preset_str)
        };
        let save_str = save_dir.to_string();
        let save_opt = if save_str.is_empty() {
            None
        } else {
            Some(PathBuf::from(save_str))
        };
        self.init_internal_with_preset(&data_dir.to_string(), &[], 42, save_opt, preset_opt)
    }

    #[func]
    pub fn execute_command(&mut self, line: GString) -> GString {
        let Some(srv) = self.server.as_mut() else {
            let msg = "World not initialized";
            self.base_mut().emit_signal(
                "command_output",
                &[false.to_variant(), GString::from(msg).to_variant()],
            );
            return GString::from(
                serde_json::json!({"ok": false, "message": msg})
                    .to_string()
                    .as_str(),
            );
        };
        let res = srv.execute_command_direct(&line.to_string());
        srv.tick(FIXED_DT as f32);
        self.poll_client_and_upload(MAX_CHUNKS_PER_FRAME);
        self.base_mut().emit_signal(
            "command_output",
            &[
                res.ok.to_variant(),
                GString::from(res.message.as_str()).to_variant(),
            ],
        );
        GString::from(
            serde_json::json!({"ok": res.ok, "message": res.message})
                .to_string()
                .as_str(),
        )
    }

    #[func]
    pub fn set_unload_grace_ticks(&mut self, ticks: i32) {
        if let Some(srv) = self.server.as_mut() {
            srv.set_unload_grace_ticks(ticks.max(0) as u32);
        }
    }

    #[func]
    pub fn get_server_loaded_chunk_count(&self) -> i32 {
        self.server
            .as_ref()
            .map(|s| s.loaded_chunk_count() as i32)
            .unwrap_or(0)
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
        if let Some(srv) = self.server.as_mut() {
            srv.tick(dt as f32);
        }
        self.poll_client_and_upload(MAX_CHUNKS_PER_FRAME);
    }

    #[func]
    pub fn send_command_json(&mut self, cmd_json: GString) -> bool {
        let Some(cli) = self.client.as_ref() else {
            return false;
        };
        let s = cmd_json.to_string();
        match serde_json::from_str::<SimCommand>(&s) {
            Ok(cmd) => cli.send_command(cmd),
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
        if let Some(cli) = self.client.as_ref() {
            if let Some(snap) = cli.latest_snapshot() {
                let json = serde_json::to_string(snap).unwrap_or_else(|_| "{}".to_string());
                return GString::from(json.as_str());
            }
        }
        if let Some(srv) = self.server.as_ref() {
            let snap = srv.snapshot();
            let json = serde_json::to_string(&snap).unwrap_or_else(|_| "{}".to_string());
            return GString::from(json.as_str());
        }
        GString::from("{}")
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
        if let Some(srv) = self.server.as_mut() {
            let h = srv.surface_height_at(wx, wz);
            if let Some(cli) = self.client.as_mut() {
                cli.poll();
            }
            h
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
        if let Some(cli) = self.client.as_ref() {
            if let Some(hit) = cli.raycast_voxel([ox, oy, oz], [dx, dy, dz], max_dist) {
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
        if let Some(srv) = self.server.as_mut() {
            srv.flush_all_dirty_to_storage();
            true
        } else {
            false
        }
    }

    #[func]
    pub fn get_texture_layers(&self) -> PackedStringArray {
        let mut arr = PackedStringArray::new();
        if let Some(cli) = self.client.as_ref() {
            for name in &cli.registry.texture_layers {
                arr.push(&GString::from(name.as_str()));
            }
        }
        arr
    }

    fn init_internal(
        &mut self,
        data_dir: &str,
        pack_dirs: &[PathBuf],
        seed: u64,
        save_dir: Option<PathBuf>,
    ) -> bool {
        self.init_internal_with_preset(data_dir, pack_dirs, seed, save_dir, None)
    }

    fn init_internal_with_preset(
        &mut self,
        data_dir: &str,
        pack_dirs: &[PathBuf],
        seed: u64,
        save_dir: Option<PathBuf>,
        preset_key: Option<String>,
    ) -> bool {
        for (_, mut node) in self.chunk_nodes.drain() {
            node.queue_free();
        }
        self.chunk_verts.clear();
        self.total_vertices = 0;

        let reg_res = if pack_dirs.is_empty() {
            GameDataRegistry::load_from_dir(Path::new(data_dir))
        } else {
            GameDataRegistry::load_with_packs(Path::new(data_dir), pack_dirs)
        };
        match reg_res {
            Ok(reg) => {
                let arc_reg = Arc::new(reg);
                let (client_tx, server_tx) = LocalTransport::pair();
                let srv = IntegratedServer::new_with_preset(
                    seed,
                    Arc::clone(&arc_reg),
                    Some(PathBuf::from(data_dir)),
                    preset_key,
                    save_dir,
                    Box::new(server_tx),
                );
                let cli = ClientWorld::new(arc_reg, Box::new(client_tx));
                self.server = Some(srv);
                self.client = Some(cli);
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

    fn poll_client_and_upload(&mut self, max_count: usize) {
        let (active_dim, unloaded, ready, snap_opt, cmd_outputs, errors) = {
            let Some(cli) = self.client.as_mut() else {
                return;
            };
            cli.poll();
            let active_dim = cli.active_dimension().clone();
            let unloaded = cli.drain_unloaded_chunks();
            let ready = cli.drain_ready_meshes(max_count);
            let snap_opt = cli.take_snapshot_if_dirty();
            let cmd_outputs = cli.drain_command_outputs();
            let errors = cli.drain_errors();
            (active_dim, unloaded, ready, snap_opt, cmd_outputs, errors)
        };

        let stale_dims: Vec<_> = self
            .chunk_nodes
            .keys()
            .filter(|dpos| dpos.dim != active_dim)
            .cloned()
            .collect();
        for dpos in stale_dims {
            if let Some(mut old_node) = self.chunk_nodes.remove(&dpos) {
                old_node.queue_free();
            }
            if let Some(old_verts) = self.chunk_verts.remove(&dpos) {
                self.total_vertices -= old_verts;
            }
        }

        for dpos in unloaded {
            if let Some(mut old_node) = self.chunk_nodes.remove(&dpos) {
                old_node.queue_free();
            }
            if let Some(old_verts) = self.chunk_verts.remove(&dpos) {
                self.total_vertices -= old_verts;
            }
        }

        for (dpos, mesh_data) in ready {
            if let Some(mut old_node) = self.chunk_nodes.remove(&dpos) {
                old_node.queue_free();
            }
            if let Some(old_verts) = self.chunk_verts.remove(&dpos) {
                self.total_vertices -= old_verts;
            }

            let vert_count = mesh_data.positions.len() as i32;
            if let Some(node) =
                create_chunk_node(dpos.pos, &mesh_data, self.chunk_material.as_ref())
            {
                self.base_mut().add_child(&node);
                self.chunk_nodes.insert(dpos.clone(), node);
                self.chunk_verts.insert(dpos, vert_count);
                self.total_vertices += vert_count;
            }
        }

        if let Some(snap) = snap_opt {
            let json = serde_json::to_string(&snap).unwrap_or_else(|_| "{}".to_string());
            let gjson = GString::from(json.as_str());
            self.base_mut()
                .emit_signal("snapshot_updated", &[gjson.to_variant()]);
        }

        for (ok, message) in cmd_outputs {
            let msg = GString::from(message.as_str());
            self.base_mut()
                .emit_signal("command_output", &[ok.to_variant(), msg.to_variant()]);
        }

        for err in errors {
            let msg = GString::from(err.as_str());
            self.base_mut()
                .emit_signal("sim_error", &[msg.to_variant()]);
        }
    }
}
