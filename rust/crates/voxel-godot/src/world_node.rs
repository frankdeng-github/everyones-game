use std::path::{Path, PathBuf};
use std::sync::Arc;

use godot::classes::ShaderMaterial;
use godot::prelude::*;
use voxel_core::editor::{
    export_region_to_structure, plan_brush_box, plan_brush_replace, plan_brush_sphere, EditBatch,
    EditHistory,
};
use voxel_core::{IntegratedServer, LocalTransport, SimCommand};
use voxel_mesher::ClientWorld;
use voxel_schema::GameDataRegistry;

use crate::rid_renderer::RidChunkRenderer;

const FIXED_DT: f64 = 1.0 / 20.0;
const DEFAULT_UPLOAD_BUDGET: usize = 6;

pub(crate) struct WorldBridgeCore {
    pub(crate) server: Option<IntegratedServer>,
    pub(crate) client: Option<ClientWorld>,
    pub(crate) accumulator: f64,
    pub(crate) upload_budget: usize,
    pub(crate) chunk_material: Option<Gd<ShaderMaterial>>,
    pub(crate) renderer: RidChunkRenderer,
    pub(crate) edit_history: EditHistory,
    pub(crate) data_dir: Option<String>,
    pub(crate) pack_dirs: Vec<PathBuf>,
    pub(crate) base_pack_dir: Option<PathBuf>,
    pub(crate) project_dir: Option<PathBuf>,
}

impl Default for WorldBridgeCore {
    fn default() -> Self {
        Self {
            server: None,
            client: None,
            accumulator: 0.0,
            upload_budget: DEFAULT_UPLOAD_BUDGET,
            chunk_material: None,
            renderer: RidChunkRenderer::new(),
            edit_history: EditHistory::default(),
            data_dir: None,
            pack_dirs: Vec::new(),
            base_pack_dir: None,
            project_dir: None,
        }
    }
}

struct PollEvents {
    snapshot_json: Option<String>,
    command_outputs: Vec<(bool, String)>,
    errors: Vec<String>,
}

impl WorldBridgeCore {
    pub(crate) fn clear_renderer(&mut self) {
        self.renderer.clear();
    }

    pub(crate) fn process(
        &mut self,
        delta: f64,
        scenario: Option<Rid>,
    ) -> Vec<(&'static str, Vec<Variant>)> {
        if self.server.is_none() || self.client.is_none() {
            return Vec::new();
        }
        self.accumulator += delta.clamp(0.0, 0.25);
        let mut signals = Vec::new();
        while self.accumulator >= FIXED_DT {
            if let Some(srv) = self.server.as_mut() {
                srv.tick(FIXED_DT as f32);
            }
            signals.extend(self.poll_and_collect_signals(scenario));
            self.accumulator -= FIXED_DT;
        }
        signals.extend(self.poll_and_collect_signals(scenario));
        signals
    }

    pub(crate) fn step(
        &mut self,
        dt: f64,
        scenario: Option<Rid>,
    ) -> Vec<(&'static str, Vec<Variant>)> {
        if let Some(srv) = self.server.as_mut() {
            srv.tick(dt as f32);
        }
        self.poll_and_collect_signals(scenario)
    }

    fn poll_and_collect_signals(
        &mut self,
        scenario: Option<Rid>,
    ) -> Vec<(&'static str, Vec<Variant>)> {
        let events = self.poll_client_and_upload(scenario);
        let mut signals = Vec::new();
        if let Some(json) = events.snapshot_json {
            signals.push((
                "snapshot_updated",
                vec![GString::from(json.as_str()).to_variant()],
            ));
        }
        for (ok, msg) in events.command_outputs {
            signals.push((
                "command_output",
                vec![ok.to_variant(), GString::from(msg.as_str()).to_variant()],
            ));
        }
        for err in events.errors {
            signals.push(("sim_error", vec![GString::from(err.as_str()).to_variant()]));
        }
        signals
    }

    fn poll_client_and_upload(&mut self, scenario: Option<Rid>) -> PollEvents {
        let Some(cli) = self.client.as_mut() else {
            return PollEvents {
                snapshot_json: None,
                command_outputs: Vec::new(),
                errors: Vec::new(),
            };
        };

        cli.poll();
        let active_dim = cli.active_dimension().clone();
        let unloaded = cli.drain_unloaded_chunks();
        let ready = cli.drain_ready_meshes(self.upload_budget);
        let snap_opt = cli.take_snapshot_if_dirty();
        let command_outputs = cli.drain_command_outputs();
        let errors = cli.drain_errors();

        self.renderer.remove_stale_dimensions(&active_dim);
        for dpos in unloaded {
            self.renderer.remove_chunk(&dpos);
        }
        for (dpos, mesh_data) in ready {
            self.renderer.upload_chunk(dpos, &mesh_data, scenario);
        }

        let snapshot_json =
            snap_opt.map(|snap| serde_json::to_string(&snap).unwrap_or_else(|_| "{}".to_string()));
        PollEvents {
            snapshot_json,
            command_outputs,
            errors,
        }
    }

    pub(crate) fn init_internal(
        &mut self,
        data_dir: &str,
        pack_dirs: &[PathBuf],
        seed: u64,
        save_dir: Option<PathBuf>,
        preset_key: Option<String>,
    ) -> Result<(), String> {
        self.renderer.clear();
        self.edit_history.clear();

        let reg = if pack_dirs.is_empty() {
            GameDataRegistry::load_from_dir(Path::new(data_dir))
        } else {
            GameDataRegistry::load_with_packs(Path::new(data_dir), pack_dirs)
        }
        .map_err(|e| e.to_string())?;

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
        self.data_dir = Some(data_dir.to_string());
        self.pack_dirs = pack_dirs.to_vec();
        Ok(())
    }

    pub(crate) fn init_project(
        &mut self,
        base_pack_dir: &str,
        project_dir: &str,
        save_dir: &str,
    ) -> Result<(), String> {
        let base_opt = if base_pack_dir.is_empty() {
            None
        } else {
            Some(PathBuf::from(base_pack_dir))
        };
        let proj_path = PathBuf::from(project_dir);
        let _loaded = voxel_schema::ProjectLoader::load(base_opt.as_deref(), &proj_path)
            .map_err(|e| format!("init_project failed: {e}"))?;

        let save_opt = if save_dir.is_empty() {
            None
        } else {
            Some(PathBuf::from(save_dir))
        };
        let data_dir = if base_pack_dir.is_empty() {
            project_dir.to_string()
        } else {
            base_pack_dir.to_string()
        };

        self.base_pack_dir = base_opt;
        self.project_dir = Some(proj_path.clone());
        self.init_internal(&data_dir, &[proj_path], 42, save_opt, None)
    }

    pub(crate) fn reload_project_hot(&mut self) -> Result<PackedStringArray, String> {
        let reg = if let Some(proj_path) = self.project_dir.as_ref() {
            let _loaded =
                voxel_schema::ProjectLoader::load(self.base_pack_dir.as_deref(), proj_path)
                    .map_err(|e| format!("reload_project_hot failed: {e}"))?;
            if let Some(base) = self.base_pack_dir.as_ref() {
                GameDataRegistry::load_with_packs(base, std::slice::from_ref(proj_path))
            } else {
                GameDataRegistry::load_from_dir(proj_path)
            }
        } else if let Some(data_dir) = self.data_dir.as_ref() {
            if self.pack_dirs.is_empty() {
                GameDataRegistry::load_from_dir(Path::new(data_dir))
            } else {
                GameDataRegistry::load_with_packs(Path::new(data_dir), &self.pack_dirs)
            }
        } else {
            return Err("World not initialized".to_string());
        }
        .map_err(|e| e.to_string())?;

        let arc_reg = Arc::new(reg);
        if let Some(srv) = self.server.as_mut() {
            srv.reload_registry(Arc::clone(&arc_reg));
        }
        if let Some(cli) = self.client.as_mut() {
            cli.reload_registry(arc_reg);
        }
        Ok(self.get_texture_layers())
    }

    pub(crate) fn set_chunk_material(&mut self, material: Gd<ShaderMaterial>) {
        self.renderer.set_material(Some(&material));
        self.chunk_material = Some(material);
    }

    pub(crate) fn set_upload_budget(&mut self, max_chunks: i32) {
        self.upload_budget = max_chunks.clamp(1, 16) as usize;
    }

    pub(crate) fn get_texture_layers(&self) -> PackedStringArray {
        let mut arr = PackedStringArray::new();
        if let Some(cli) = self.client.as_ref() {
            for name in &cli.registry.texture_layers {
                arr.push(&GString::from(name.as_str()));
            }
        }
        arr
    }

    pub(crate) fn move_player_aabb(
        &self,
        foot_pos: Vector3,
        width: f32,
        height: f32,
        delta: Vector3,
    ) -> VarDictionary {
        let mut dict = VarDictionary::new();
        if let Some(cli) = self.client.as_ref() {
            let res = cli.sweep_player_aabb(
                [foot_pos.x, foot_pos.y, foot_pos.z],
                width,
                height,
                [delta.x, delta.y, delta.z],
            );
            let new_foot = Vector3::new(
                res.min[0] + width * 0.5,
                res.min[1],
                res.min[2] + width * 0.5,
            );
            let applied = Vector3::new(
                res.delta_applied[0],
                res.delta_applied[1],
                res.delta_applied[2],
            );
            let _ = dict.insert("pos", new_foot);
            let _ = dict.insert("delta", applied);
            let _ = dict.insert("collided_x", res.collided_x);
            let _ = dict.insert("collided_y", res.collided_y);
            let _ = dict.insert("collided_z", res.collided_z);
            let _ = dict.insert("on_ground", res.on_ground);
        } else {
            let _ = dict.insert("pos", foot_pos);
            let _ = dict.insert("delta", Vector3::ZERO);
            let _ = dict.insert("collided_x", false);
            let _ = dict.insert("collided_y", false);
            let _ = dict.insert("collided_z", false);
            let _ = dict.insert("on_ground", false);
        }
        dict
    }

    pub(crate) fn apply_brush_box(&mut self, min: Vector3i, max: Vector3i, block_key: &str) -> i32 {
        let Some(srv) = self.server.as_mut() else {
            return 0;
        };
        let Some(block_id) = srv.registry.block_id(block_key) else {
            return 0;
        };
        let ops = plan_brush_box([min.x, min.y, min.z], [max.x, max.y, max.z], block_id);
        let applied = srv.apply_voxel_edits(&ops);
        let count = applied.len() as i32;
        if !applied.is_empty() {
            self.edit_history.push(EditBatch {
                label: format!("box:{block_key}"),
                ops: applied,
            });
        }
        count
    }

    pub(crate) fn apply_brush_sphere(
        &mut self,
        center: Vector3i,
        radius: f32,
        block_key: &str,
    ) -> i32 {
        let Some(srv) = self.server.as_mut() else {
            return 0;
        };
        let Some(block_id) = srv.registry.block_id(block_key) else {
            return 0;
        };
        let ops = plan_brush_sphere([center.x, center.y, center.z], radius, block_id);
        let applied = srv.apply_voxel_edits(&ops);
        let count = applied.len() as i32;
        if !applied.is_empty() {
            self.edit_history.push(EditBatch {
                label: format!("sphere:{block_key}"),
                ops: applied,
            });
        }
        count
    }

    pub(crate) fn apply_brush_replace(
        &mut self,
        min: Vector3i,
        max: Vector3i,
        from_key: &str,
        to_key: &str,
    ) -> i32 {
        let Some(srv) = self.server.as_mut() else {
            return 0;
        };
        let Some(from_id) = srv.registry.block_id(from_key) else {
            return 0;
        };
        let Some(to_id) = srv.registry.block_id(to_key) else {
            return 0;
        };
        let ops = plan_brush_replace(
            [min.x, min.y, min.z],
            [max.x, max.y, max.z],
            from_id,
            to_id,
            |pos| srv.read_block_at(pos),
        );
        let applied = srv.apply_voxel_edits(&ops);
        let count = applied.len() as i32;
        if !applied.is_empty() {
            self.edit_history.push(EditBatch {
                label: format!("replace:{from_key}->{to_key}"),
                ops: applied,
            });
        }
        count
    }

    pub(crate) fn undo_edit(&mut self) -> bool {
        let Some(srv) = self.server.as_mut() else {
            return false;
        };
        let Some(batch) = self.edit_history.pop_undo() else {
            return false;
        };
        let inverse: Vec<_> = batch.ops.iter().map(|op| (op.pos, op.old_block)).collect();
        srv.apply_voxel_edits(&inverse);
        true
    }

    pub(crate) fn redo_edit(&mut self) -> bool {
        let Some(srv) = self.server.as_mut() else {
            return false;
        };
        let Some(batch) = self.edit_history.pop_redo() else {
            return false;
        };
        let forward: Vec<_> = batch.ops.iter().map(|op| (op.pos, op.new_block)).collect();
        srv.apply_voxel_edits(&forward);
        true
    }

    pub(crate) fn export_selection_structure_json(
        &self,
        key: &str,
        name: &str,
        min: Vector3i,
        max: Vector3i,
    ) -> Result<String, String> {
        let Some(srv) = self.server.as_ref() else {
            return Err("World not initialized".to_string());
        };
        let structure = export_region_to_structure(
            key,
            name,
            [min.x, min.y, min.z],
            [max.x, max.y, max.z],
            |pos| srv.read_block_at(pos),
            &srv.registry,
        )?;
        serde_json::to_string_pretty(&structure).map_err(|e| e.to_string())
    }
}

fn scenario_from_node<T: godot::obj::WithBaseField<Base = Node3D>>(
    base: &godot::obj::BaseRef<'_, T>,
) -> Option<Rid> {
    if !base.is_inside_tree() {
        return None;
    }
    base.get_world_3d().map(|w| w.get_scenario())
}

fn emit_signals<T: godot::obj::WithBaseField<Base = Node3D>>(
    base: &mut godot::obj::BaseMut<'_, T>,
    signals: Vec<(&'static str, Vec<Variant>)>,
) {
    for (name, args) in signals {
        base.emit_signal(name, &args);
    }
}

macro_rules! define_world_bridge_class {
    ($name:ident) => {
        #[derive(GodotClass)]
        #[class(base=Node3D)]
        pub struct $name {
            base: Base<Node3D>,
            core: WorldBridgeCore,
        }

        #[godot_api]
        impl INode3D for $name {
            fn init(base: Base<Node3D>) -> Self {
                Self {
                    base,
                    core: WorldBridgeCore::default(),
                }
            }

            fn process(&mut self, delta: f64) {
                let scenario = scenario_from_node(&self.base());
                let signals = self.core.process(delta, scenario);
                emit_signals(&mut self.base_mut(), signals);
            }

            fn exit_tree(&mut self) {
                self.core.clear_renderer();
            }
        }

        #[godot_api]
        impl $name {
            #[signal]
            fn snapshot_updated(snapshot_json: GString);

            #[signal]
            fn sim_error(message: GString);

            #[signal]
            fn command_output(ok: bool, message: GString);

            #[signal]
            fn project_reloaded(texture_layers: PackedStringArray);

            #[func]
            pub fn init_world(&mut self, data_dir: GString, seed: i64) -> bool {
                match self
                    .core
                    .init_internal(&data_dir.to_string(), &[], seed as u64, None, None)
                {
                    Ok(()) => true,
                    Err(e) => {
                        self.base_mut()
                            .emit_signal("sim_error", &[GString::from(e.as_str()).to_variant()]);
                        false
                    }
                }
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
                match self.core.init_project(
                    &base_pack_dir.to_string(),
                    &project_dir.to_string(),
                    &save_dir.to_string(),
                ) {
                    Ok(()) => true,
                    Err(e) => {
                        godot_error!("{e}");
                        self.base_mut()
                            .emit_signal("sim_error", &[GString::from(e.as_str()).to_variant()]);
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
                match self.core.init_internal(
                    &data_dir.to_string(),
                    &[],
                    seed as u64,
                    Some(PathBuf::from(save_dir.to_string())),
                    None,
                ) {
                    Ok(()) => true,
                    Err(e) => {
                        self.base_mut()
                            .emit_signal("sim_error", &[GString::from(e.as_str()).to_variant()]);
                        false
                    }
                }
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
                match self.core.init_internal(
                    &data_dir.to_string(),
                    &overlays,
                    seed as u64,
                    save_opt,
                    None,
                ) {
                    Ok(()) => true,
                    Err(e) => {
                        self.base_mut()
                            .emit_signal("sim_error", &[GString::from(e.as_str()).to_variant()]);
                        false
                    }
                }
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
                match self.core.init_internal(
                    &data_dir.to_string(),
                    &[],
                    42,
                    save_opt,
                    preset_opt,
                ) {
                    Ok(()) => true,
                    Err(e) => {
                        self.base_mut()
                            .emit_signal("sim_error", &[GString::from(e.as_str()).to_variant()]);
                        false
                    }
                }
            }

            #[func]
            pub fn execute_command(&mut self, line: GString) -> GString {
                let Some(srv) = self.core.server.as_mut() else {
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
                let scenario = scenario_from_node(&self.base());
                let signals = self.core.poll_and_collect_signals(scenario);
                emit_signals(&mut self.base_mut(), signals);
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
                if let Some(srv) = self.core.server.as_mut() {
                    srv.set_unload_grace_ticks(ticks.max(0) as u32);
                }
            }

            #[func]
            pub fn get_server_loaded_chunk_count(&self) -> i32 {
                self.core
                    .server
                    .as_ref()
                    .map(|s| s.loaded_chunk_count() as i32)
                    .unwrap_or(0)
            }

            #[func]
            pub fn set_chunk_material(&mut self, material: Gd<ShaderMaterial>) {
                self.core.set_chunk_material(material);
            }

            #[func]
            pub fn step(&mut self, dt: f64) {
                let scenario = scenario_from_node(&self.base());
                let signals = self.core.step(dt, scenario);
                emit_signals(&mut self.base_mut(), signals);
            }

            #[func]
            pub fn send_command_json(&mut self, cmd_json: GString) -> bool {
                let Some(cli) = self.core.client.as_ref() else {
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
                if let Some(cli) = self.core.client.as_ref() {
                    if let Some(snap) = cli.latest_snapshot() {
                        let json = serde_json::to_string(snap).unwrap_or_else(|_| "{}".to_string());
                        return GString::from(json.as_str());
                    }
                }
                if let Some(srv) = self.core.server.as_ref() {
                    let snap = srv.snapshot();
                    let json = serde_json::to_string(&snap).unwrap_or_else(|_| "{}".to_string());
                    return GString::from(json.as_str());
                }
                GString::from("{}")
            }

            #[func]
            pub fn get_chunk_count(&self) -> i32 {
                self.core.renderer.chunk_count()
            }

            #[func]
            pub fn get_chunk_node_count(&self) -> i32 {
                0
            }

            #[func]
            pub fn get_total_vertices(&self) -> i32 {
                self.core.renderer.total_vertices()
            }

            #[func]
            pub fn set_upload_budget(&mut self, max_chunks: i32) {
                self.core.set_upload_budget(max_chunks);
            }

            #[func]
            pub fn get_surface_height(&mut self, wx: i32, wz: i32) -> i32 {
                if let Some(srv) = self.core.server.as_mut() {
                    let h = srv.surface_height_at(wx, wz);
                    if let Some(cli) = self.core.client.as_mut() {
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
                if let Some(cli) = self.core.client.as_ref() {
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
            pub fn move_player_aabb(
                &self,
                foot_pos: Vector3,
                width: f32,
                height: f32,
                delta: Vector3,
            ) -> VarDictionary {
                self.core.move_player_aabb(foot_pos, width, height, delta)
            }

            #[func]
            pub fn save_all_dirty(&mut self) -> bool {
                if let Some(srv) = self.core.server.as_mut() {
                    srv.flush_all_dirty_to_storage();
                    true
                } else {
                    false
                }
            }

            #[func]
            pub fn get_texture_layers(&self) -> PackedStringArray {
                self.core.get_texture_layers()
            }

            #[func]
            pub fn reload_project_hot(&mut self) -> bool {
                match self.core.reload_project_hot() {
                    Ok(layers) => {
                        self.base_mut()
                            .emit_signal("project_reloaded", &[layers.to_variant()]);
                        true
                    }
                    Err(e) => {
                        self.base_mut()
                            .emit_signal("sim_error", &[GString::from(e.as_str()).to_variant()]);
                        false
                    }
                }
            }

            #[func]
            pub fn apply_brush_box(
                &mut self,
                min: Vector3i,
                max: Vector3i,
                block_key: GString,
            ) -> i32 {
                self.core.apply_brush_box(min, max, &block_key.to_string())
            }

            #[func]
            pub fn apply_brush_sphere(
                &mut self,
                center: Vector3i,
                radius: f32,
                block_key: GString,
            ) -> i32 {
                self.core
                    .apply_brush_sphere(center, radius, &block_key.to_string())
            }

            #[func]
            pub fn apply_brush_replace(
                &mut self,
                min: Vector3i,
                max: Vector3i,
                from_key: GString,
                to_key: GString,
            ) -> i32 {
                self.core.apply_brush_replace(
                    min,
                    max,
                    &from_key.to_string(),
                    &to_key.to_string(),
                )
            }

            #[func]
            pub fn undo_edit(&mut self) -> bool {
                self.core.undo_edit()
            }

            #[func]
            pub fn redo_edit(&mut self) -> bool {
                self.core.redo_edit()
            }

            #[func]
            pub fn can_undo(&self) -> bool {
                self.core.edit_history.can_undo()
            }

            #[func]
            pub fn can_redo(&self) -> bool {
                self.core.edit_history.can_redo()
            }

            #[func]
            pub fn export_selection_structure_json(
                &mut self,
                key: GString,
                name: GString,
                min: Vector3i,
                max: Vector3i,
            ) -> GString {
                match self.core.export_selection_structure_json(
                    &key.to_string(),
                    &name.to_string(),
                    min,
                    max,
                ) {
                    Ok(json) => GString::from(json.as_str()),
                    Err(e) => {
                        self.base_mut()
                            .emit_signal("sim_error", &[GString::from(e.as_str()).to_variant()]);
                        GString::from("{}")
                    }
                }
            }
        }
    };
}

define_world_bridge_class!(OurWorld);
define_world_bridge_class!(VoxelWorldBridge);
