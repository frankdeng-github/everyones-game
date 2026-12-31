use std::collections::HashMap;
use std::path::{Path, PathBuf};
use std::sync::Arc;

use godot::classes::ShaderMaterial;
use godot::prelude::*;
use voxel_core::editor::{
    export_region_to_structure, plan_brush_box, plan_brush_replace, plan_brush_sphere, EditBatch,
    EditHistory,
};
use voxel_core::{
    IntegratedServer, LocalTransport, PlayerKinematicsInput, SimCommand, WorldVoxelPos,
    MC_DEFAULT_SLIPPERINESS,
};
use voxel_mesher::ClientWorld;
use voxel_schema::{
    BlockComponent, ContainerLayoutDef, GameDataRegistry, ItemStack, TriggerGraphDef,
};
use voxel_scripting::{ExecutionContext, ScriptingRuntime, TriggerEvent, WorldAction};

use crate::rid_renderer::RidChunkRenderer;

const FIXED_DT: f64 = 1.0 / 20.0;
const DEFAULT_UPLOAD_BUDGET: usize = 4;

pub(crate) struct WorldBridgeCore {
    pub(crate) server: Option<IntegratedServer>,
    pub(crate) client: Option<ClientWorld>,
    pub(crate) accumulator: f64,
    pub(crate) upload_budget: usize,
    pub(crate) chunk_material: Option<Gd<ShaderMaterial>>,
    pub(crate) water_material: Option<Gd<ShaderMaterial>>,
    pub(crate) renderer: RidChunkRenderer,
    pub(crate) edit_history: EditHistory,
    pub(crate) data_dir: Option<String>,
    pub(crate) pack_dirs: Vec<PathBuf>,
    pub(crate) base_pack_dir: Option<PathBuf>,
    pub(crate) project_dir: Option<PathBuf>,
    pub(crate) scripting: ScriptingRuntime,
    pub(crate) containers_defs: HashMap<String, ContainerLayoutDef>,
    pub(crate) registry: Option<Arc<GameDataRegistry>>,
}

impl Default for WorldBridgeCore {
    fn default() -> Self {
        Self {
            server: None,
            client: None,
            accumulator: 0.0,
            upload_budget: DEFAULT_UPLOAD_BUDGET,
            chunk_material: None,
            water_material: None,
            renderer: RidChunkRenderer::new(),
            edit_history: EditHistory::default(),
            data_dir: None,
            pack_dirs: Vec::new(),
            base_pack_dir: None,
            project_dir: None,
            scripting: ScriptingRuntime::new(),
            containers_defs: HashMap::new(),
            registry: None,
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
            signals.extend(self.process_due_block_ticks());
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
        let mut signals = self.process_due_block_ticks();
        signals.extend(self.poll_and_collect_signals(scenario));
        signals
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
        let reg = if pack_dirs.is_empty() {
            GameDataRegistry::load_from_dir(Path::new(data_dir))
        } else {
            GameDataRegistry::load_with_packs(Path::new(data_dir), pack_dirs)
        }
        .map_err(|e| e.to_string())?;
        self.init_with_registry(
            Arc::new(reg),
            data_dir,
            pack_dirs,
            seed,
            save_dir,
            preset_key,
        )
    }

    fn init_with_registry(
        &mut self,
        arc_reg: Arc<GameDataRegistry>,
        data_dir: &str,
        pack_dirs: &[PathBuf],
        seed: u64,
        save_dir: Option<PathBuf>,
        preset_key: Option<String>,
    ) -> Result<(), String> {
        self.renderer.clear();
        self.edit_history.clear();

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
        preset_key: Option<String>,
    ) -> Result<(), String> {
        let base_opt = if base_pack_dir.is_empty() {
            None
        } else {
            Some(PathBuf::from(base_pack_dir))
        };
        let proj_path = PathBuf::from(project_dir);
        let loaded = voxel_schema::ProjectLoader::load(base_opt.as_deref(), &proj_path)
            .map_err(|e| format!("init_project failed: {e}"))?;

        let graphs: Vec<TriggerGraphDef> = loaded.graphs.values().cloned().collect();
        let scripts: Vec<(String, String)> = loaded
            .scripts
            .iter()
            .map(|(k, v)| (k.clone(), v.clone()))
            .collect();
        let mut runtime = ScriptingRuntime::new();
        runtime
            .load_project_assets(&graphs, &scripts)
            .map_err(|e| format!("init_project scripting load failed: {e}"))?;
        self.scripting = runtime;
        self.containers_defs = loaded.containers;

        let effective_preset = preset_key.filter(|s| !s.trim().is_empty()).or_else(|| {
            let m = loaded.manifest.active_map.trim();
            if m.is_empty() {
                None
            } else {
                Some(m.to_string())
            }
        });

        let arc_reg = Arc::new(loaded.registry);
        self.registry = Some(Arc::clone(&arc_reg));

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
        self.init_with_registry(
            arc_reg,
            &data_dir,
            &[proj_path],
            42,
            save_opt,
            effective_preset,
        )
    }

    pub(crate) fn reload_project_hot(&mut self) -> Result<PackedStringArray, String> {
        let reg = if let Some(proj_path) = self.project_dir.as_ref() {
            let loaded =
                voxel_schema::ProjectLoader::load(self.base_pack_dir.as_deref(), proj_path)
                    .map_err(|e| format!("reload_project_hot failed: {e}"))?;
            let graphs: Vec<TriggerGraphDef> = loaded.graphs.values().cloned().collect();
            let scripts: Vec<(String, String)> = loaded
                .scripts
                .iter()
                .map(|(k, v)| (k.clone(), v.clone()))
                .collect();
            let mut runtime = ScriptingRuntime::new();
            runtime
                .load_project_assets(&graphs, &scripts)
                .map_err(|e| format!("reload_project_hot scripting load failed: {e}"))?;
            self.scripting = runtime;
            self.containers_defs = loaded.containers;
            loaded.registry
        } else if let Some(data_dir) = self.data_dir.as_ref() {
            if self.pack_dirs.is_empty() {
                GameDataRegistry::load_from_dir(Path::new(data_dir))
            } else {
                GameDataRegistry::load_with_packs(Path::new(data_dir), &self.pack_dirs)
            }
            .map_err(|e| e.to_string())?
        } else {
            return Err("World not initialized".to_string());
        };

        let arc_reg = Arc::new(reg);
        self.registry = Some(Arc::clone(&arc_reg));
        if let Some(srv) = self.server.as_mut() {
            srv.reload_registry(Arc::clone(&arc_reg));
        }
        if let Some(cli) = self.client.as_mut() {
            cli.reload_registry(arc_reg);
        }
        Ok(self.get_texture_layers())
    }

    pub(crate) fn process_due_block_ticks(&mut self) -> Vec<(&'static str, Vec<Variant>)> {
        let due_ticks = match self.server.as_mut() {
            Some(srv) => srv.drain_due_block_ticks(),
            None => return Vec::new(),
        };
        let mut all_signals = Vec::new();
        for due in due_ticks {
            let pos = [due.pos.x, due.pos.y, due.pos.z];
            let ctx = ExecutionContext {
                origin_pos: pos,
                ..Default::default()
            };
            let res = if let Some(graph_id) = due.trigger_graph.as_deref() {
                self.scripting.dispatch_event(
                    graph_id,
                    &TriggerEvent::BlockTick {
                        pos,
                        block_key: due.block_key.clone(),
                        tick: 0,
                    },
                    &ctx,
                )
            } else if let Some(script_name) = due.script.as_deref() {
                self.scripting.run_script(script_name, &ctx)
            } else {
                continue;
            };
            match res {
                Ok(actions) => {
                    let (_summary, signals) = self.apply_world_actions(actions);
                    all_signals.extend(signals);
                }
                Err(e) => {
                    all_signals.push((
                        "sim_error",
                        vec![GString::from(format!("block tick error: {e}").as_str()).to_variant()],
                    ));
                }
            }
        }
        all_signals
    }

    fn apply_single_world_action(
        &mut self,
        action: WorldAction,
        signals: &mut Vec<(&'static str, Vec<Variant>)>,
    ) -> serde_json::Value {
        match action {
            WorldAction::OpenContainer { pos, layout_id } => {
                let snapshot = if let Some(srv) = self.server.as_mut() {
                    srv.open_container_at(WorldVoxelPos::new(pos[0], pos[1], pos[2]), &layout_id)
                        .unwrap_or_else(|_| serde_json::json!({}))
                } else {
                    serde_json::json!({})
                };
                let event = serde_json::json!({
                    "type": "open_container",
                    "pos": pos,
                    "layout_id": layout_id,
                    "snapshot": snapshot,
                });
                signals.push((
                    "ui_event",
                    vec![GString::from(event.to_string().as_str()).to_variant()],
                ));
                event
            }
            WorldAction::EmitToast { message } => {
                let event = serde_json::json!({
                    "type": "toast",
                    "message": message,
                });
                signals.push((
                    "ui_event",
                    vec![GString::from(event.to_string().as_str()).to_variant()],
                ));
                event
            }
            WorldAction::SetBlock { pos, block_key } => {
                if let Some(cli) = self.client.as_mut() {
                    cli.send_command(SimCommand::PlaceBlock {
                        x: pos[0],
                        y: pos[1],
                        z: pos[2],
                        item_key: block_key.clone(),
                    });
                }
                serde_json::json!({
                    "type": "set_block",
                    "pos": pos,
                    "block_key": block_key,
                })
            }
            WorldAction::GiveItem { item_key, count } => serde_json::json!({
                "type": "give_item",
                "item_key": item_key,
                "count": count,
            }),
            WorldAction::SpawnEntity { entity_key, pos } => serde_json::json!({
                "type": "spawn_entity",
                "entity_key": entity_key,
                "pos": pos,
            }),
            WorldAction::SetMeta { key, value } => serde_json::json!({
                "type": "set_meta",
                "key": key,
                "value": value,
            }),
        }
    }

    fn apply_world_actions(
        &mut self,
        actions: Vec<WorldAction>,
    ) -> (Vec<serde_json::Value>, Vec<(&'static str, Vec<Variant>)>) {
        let mut summary = Vec::new();
        let mut signals = Vec::new();
        for action in actions {
            summary.push(self.apply_single_world_action(action, &mut signals));
        }
        (summary, signals)
    }

    pub(crate) fn validate_rhai_script(&self, source: &str) -> String {
        match self.scripting.validate_script(source) {
            Ok(()) => serde_json::json!({"ok": true}).to_string(),
            Err(e) => serde_json::json!({"ok": false, "error": e.to_string()}).to_string(),
        }
    }

    pub(crate) fn validate_trigger_graph_json(&self, graph_json: &str) -> String {
        let graph: TriggerGraphDef = match serde_json::from_str(graph_json) {
            Ok(g) => g,
            Err(e) => {
                return serde_json::json!({"ok": false, "error": format!("invalid json: {e}")})
                    .to_string()
            }
        };
        match self.scripting.validate_graph(&graph) {
            Ok(()) => serde_json::json!({"ok": true}).to_string(),
            Err(e) => serde_json::json!({"ok": false, "error": e.to_string()}).to_string(),
        }
    }

    pub(crate) fn trigger_block_interact(
        &mut self,
        pos: [i32; 3],
    ) -> (String, Vec<(&'static str, Vec<Variant>)>) {
        let (block_key, interactable, container_layout) = {
            let Some(srv) = self.server.as_ref() else {
                return (
                    serde_json::json!({"ok": false, "error": "world not initialized", "actions": []})
                        .to_string(),
                    Vec::new(),
                );
            };
            let Some(reg) = self.registry.as_ref() else {
                return (
                    serde_json::json!({"ok": false, "error": "registry not loaded", "actions": []})
                        .to_string(),
                    Vec::new(),
                );
            };
            let block_id = srv.read_block_at(WorldVoxelPos::new(pos[0], pos[1], pos[2]));
            let Some(block_def) = reg.blocks.get(block_id as usize) else {
                return (
                    serde_json::json!({"ok": false, "error": "unknown block id", "actions": []})
                        .to_string(),
                    Vec::new(),
                );
            };
            let mut interact = None;
            let mut container = None;
            for comp in &block_def.components {
                match comp {
                    BlockComponent::Interactable {
                        trigger_graph,
                        script,
                    } => {
                        interact = Some((trigger_graph.clone(), script.clone()));
                    }
                    BlockComponent::Container { layout_id, .. } => {
                        container = Some(layout_id.clone());
                    }
                    _ => {}
                }
            }
            (block_def.key.clone(), interact, container)
        };

        let mut actions = Vec::new();
        if let Some((graph_opt, script_opt)) = interactable {
            let ctx = ExecutionContext {
                origin_pos: pos,
                ..Default::default()
            };
            let res = if let Some(graph_id) = graph_opt.as_deref() {
                self.scripting.dispatch_event(
                    graph_id,
                    &TriggerEvent::BlockInteract {
                        pos,
                        block_key: block_key.clone(),
                    },
                    &ctx,
                )
            } else if let Some(script_name) = script_opt.as_deref() {
                self.scripting.run_script(script_name, &ctx)
            } else {
                Ok(Vec::new())
            };
            match res {
                Ok(a) => actions.extend(a),
                Err(e) => {
                    return (
                        serde_json::json!({"ok": false, "error": e.to_string(), "actions": []})
                            .to_string(),
                        Vec::new(),
                    );
                }
            }
        } else if let Some(layout_id) = container_layout {
            actions.push(WorldAction::OpenContainer { pos, layout_id });
        }

        let (summary, signals) = self.apply_world_actions(actions);
        (
            serde_json::json!({"ok": true, "actions": summary}).to_string(),
            signals,
        )
    }

    pub(crate) fn get_container_snapshot_json(&self, pos: [i32; 3]) -> String {
        let Some(srv) = self.server.as_ref() else {
            return "{}".to_string();
        };
        srv.container_snapshot_json(WorldVoxelPos::new(pos[0], pos[1], pos[2]))
            .map(|v| v.to_string())
            .unwrap_or_else(|| "{}".to_string())
    }

    fn resolve_container_layout(&self, layout_id: &str) -> ContainerLayoutDef {
        if let Some(def) = self.containers_defs.get(layout_id) {
            return def.clone();
        }
        ContainerLayoutDef {
            id: layout_id.to_string(),
            title: layout_id.to_string(),
            rows: 3,
            cols: 9,
            slots: Vec::new(),
        }
    }

    pub(crate) fn container_put_item(
        &mut self,
        pos: [i32; 3],
        slot: i32,
        item_key: &str,
        count: i32,
    ) -> String {
        if slot < 0 || count <= 0 {
            return serde_json::json!({"ok": false, "error": "invalid slot or count"}).to_string();
        }
        let wpos = WorldVoxelPos::new(pos[0], pos[1], pos[2]);
        let layout_id = self
            .server
            .as_ref()
            .and_then(|s| s.container_snapshot_json(wpos))
            .and_then(|v| {
                v.get("layout_id")
                    .and_then(|x| x.as_str())
                    .map(str::to_string)
            })
            .unwrap_or_else(|| "default".to_string());
        let layout = self.resolve_container_layout(&layout_id);
        let Some(srv) = self.server.as_mut() else {
            return serde_json::json!({"ok": false, "error": "world not initialized"}).to_string();
        };
        let item_id = match voxel_schema::ResourceId::parse(item_key) {
            Ok(id) => id,
            Err(e) => return serde_json::json!({"ok": false, "error": e.to_string()}).to_string(),
        };
        let stack = ItemStack {
            item: item_id,
            count: count as u16,
            components: Default::default(),
        };
        match srv.container_put_item(wpos, slot as usize, stack, &layout) {
            Ok(_) => {
                let snapshot = srv
                    .container_snapshot_json(wpos)
                    .unwrap_or_else(|| serde_json::json!({}));
                serde_json::json!({"ok": true, "snapshot": snapshot}).to_string()
            }
            Err(e) => serde_json::json!({"ok": false, "error": e.to_string()}).to_string(),
        }
    }

    pub(crate) fn container_move_slot(
        &mut self,
        pos: [i32; 3],
        from_slot: i32,
        to_slot: i32,
        count: i32,
    ) -> String {
        if from_slot < 0 || to_slot < 0 || count <= 0 {
            return serde_json::json!({"ok": false, "error": "invalid slot or count"}).to_string();
        }
        let wpos = WorldVoxelPos::new(pos[0], pos[1], pos[2]);
        let layout_id = self
            .server
            .as_ref()
            .and_then(|s| s.container_snapshot_json(wpos))
            .and_then(|v| {
                v.get("layout_id")
                    .and_then(|x| x.as_str())
                    .map(str::to_string)
            })
            .unwrap_or_else(|| "default".to_string());
        let layout = self.resolve_container_layout(&layout_id);
        let Some(srv) = self.server.as_mut() else {
            return serde_json::json!({"ok": false, "error": "world not initialized"}).to_string();
        };
        match srv.container_move_slot(
            wpos,
            from_slot as usize,
            to_slot as usize,
            count as u16,
            &layout,
        ) {
            Ok(()) => {
                let snapshot = srv
                    .container_snapshot_json(wpos)
                    .unwrap_or_else(|| serde_json::json!({}));
                serde_json::json!({"ok": true, "snapshot": snapshot}).to_string()
            }
            Err(e) => serde_json::json!({"ok": false, "error": e.to_string()}).to_string(),
        }
    }

    pub(crate) fn set_chunk_material(&mut self, material: Gd<ShaderMaterial>) {
        self.renderer.set_material(Some(&material));
        self.chunk_material = Some(material);
    }

    pub(crate) fn set_water_material(&mut self, material: Gd<ShaderMaterial>) {
        self.renderer.set_water_material(Some(&material));
        self.water_material = Some(material);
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

    pub(crate) fn get_visual_profile_json(&self) -> GString {
        if let Some(cli) = self.client.as_ref() {
            return GString::from(
                &serde_json::to_string(&cli.registry.visual_profile)
                    .unwrap_or_else(|_| "{}".to_string()),
            );
        }
        if let Some(reg) = self.registry.as_ref() {
            return GString::from(
                &serde_json::to_string(&reg.visual_profile).unwrap_or_else(|_| "{}".to_string()),
            );
        }
        GString::from(
            &serde_json::to_string(&voxel_schema::VisualProfileDef::default())
                .unwrap_or_else(|_| "{}".to_string()),
        )
    }

    pub(crate) fn move_player_aabb(
        &self,
        foot_pos: Vector3,
        width: f32,
        height: f32,
        delta: Vector3,
        prevent_ledge_fall: bool,
    ) -> VarDictionary {
        let mut dict = VarDictionary::new();
        if let Some(cli) = self.client.as_ref() {
            let res = cli.sweep_player_aabb_ex(
                [foot_pos.x, foot_pos.y, foot_pos.z],
                width,
                height,
                [delta.x, delta.y, delta.z],
                prevent_ledge_fall,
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

    #[allow(clippy::too_many_arguments)]
    pub(crate) fn step_player_kinematics(
        &self,
        foot_pos: Vector3,
        velocity: Vector3,
        wish_dir: Vector3,
        width: f32,
        height: f32,
        dt: f32,
        base_speed: f32,
        on_ground: bool,
        is_sprinting: bool,
        is_sneaking: bool,
        is_shallow_water: bool,
        jump_triggered: bool,
    ) -> VarDictionary {
        let mut dict = VarDictionary::new();
        if let Some(cli) = self.client.as_ref() {
            let res = cli.step_player_kinematics(PlayerKinematicsInput {
                foot_pos: [foot_pos.x, foot_pos.y, foot_pos.z],
                velocity: [velocity.x, velocity.y, velocity.z],
                wish_dir_xz: [wish_dir.x, wish_dir.z],
                width,
                height,
                dt,
                base_speed,
                on_ground,
                is_sprinting,
                is_sneaking,
                is_shallow_water,
                jump_triggered,
                ground_slipperiness: MC_DEFAULT_SLIPPERINESS,
            });
            let _ = dict.insert(
                "pos",
                Vector3::new(res.foot_pos[0], res.foot_pos[1], res.foot_pos[2]),
            );
            let _ = dict.insert(
                "vel",
                Vector3::new(res.velocity[0], res.velocity[1], res.velocity[2]),
            );
            let _ = dict.insert("on_ground", res.on_ground);
            let _ = dict.insert("collided_x", res.collided_x);
            let _ = dict.insert("collided_y", res.collided_y);
            let _ = dict.insert("collided_z", res.collided_z);
            let _ = dict.insert("stepped_up", res.stepped_up);
        } else {
            let _ = dict.insert("pos", foot_pos);
            let _ = dict.insert("vel", velocity);
            let _ = dict.insert("on_ground", on_ground);
            let _ = dict.insert("collided_x", false);
            let _ = dict.insert("collided_y", false);
            let _ = dict.insert("collided_z", false);
            let _ = dict.insert("stepped_up", false);
        }
        dict
    }

    pub(crate) fn can_place_item_at(
        &self,
        foot_pos: Vector3,
        width: f32,
        height: f32,
        target: Vector3i,
        item_key: &str,
    ) -> bool {
        let Some(cli) = self.client.as_ref() else {
            return false;
        };
        cli.can_place_item_at(
            [foot_pos.x, foot_pos.y, foot_pos.z],
            width,
            height,
            [target.x, target.y, target.z],
            item_key,
        )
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

            #[signal]
            fn ui_event(event_json: GString);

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
                    None,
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
            pub fn init_project_with_preset(
                &mut self,
                base_pack_dir: GString,
                project_dir: GString,
                preset_key: GString,
                save_dir: GString,
            ) -> bool {
                match self.core.init_project(
                    &base_pack_dir.to_string(),
                    &project_dir.to_string(),
                    &save_dir.to_string(),
                    Some(preset_key.to_string()),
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

            /// Translucent liquid (water) surfaces; falls back to the chunk material if unset.
            #[func]
            pub fn set_water_material(&mut self, material: Gd<ShaderMaterial>) {
                self.core.set_water_material(material);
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

            /// Number of uploaded chunks that carry a separate translucent (water) surface.
            #[func]
            pub fn get_translucent_chunk_count(&self) -> i32 {
                self.core.renderer.translucent_chunk_count()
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
                        let block_key = cli
                            .registry
                            .block(hit.block_id)
                            .map(|b| b.key.as_str())
                            .unwrap_or("air");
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
                        let _ = dict.insert("block_key", block_key);
                        return dict;
                    }
                }
                let _ = dict.insert("hit", false);
                dict
            }

            #[func]
            pub fn get_block_key_at(&self, x: i32, y: i32, z: i32) -> GString {
                if let Some(cli) = self.core.client.as_ref() {
                    if let Some(k) = cli.block_key_at(x, y, z) {
                        return GString::from(k);
                    }
                }
                GString::from("air")
            }

            #[func]
            pub fn get_loaded_surface_spots(
                &self,
                center_x: i32,
                center_z: i32,
                radius: i32,
                block_key: GString,
            ) -> PackedVector3Array {
                let mut out = PackedVector3Array::new();
                let Some(cli) = self.core.client.as_ref() else {
                    return out;
                };
                let key_str = block_key.to_string();
                let spots = cli.loaded_surface_spots_for_block(
                    center_x,
                    center_z,
                    radius,
                    key_str.as_str(),
                );
                out.resize(spots.len());
                if let Some(slice) = out.as_mut_slice().get_mut(..spots.len()) {
                    for (dst, s) in slice.iter_mut().zip(spots.iter()) {
                        *dst = Vector3::new(s[0] as f32, s[1] as f32, s[2] as f32);
                    }
                }
                out
            }

            #[func]
            pub fn get_loaded_column_top_y(&self, wx: i32, wz: i32) -> i32 {
                self.core
                    .client
                    .as_ref()
                    .and_then(|cli| cli.loaded_column_top_y(wx, wz))
                    .unwrap_or(-9999)
            }

            #[func]
            pub fn get_water_flow_at(&self, pos: Vector3) -> Vector3 {
                if let Some(cli) = self.core.client.as_ref() {
                    let f = cli.water_flow_at([pos.x, pos.y, pos.z]);
                    return Vector3::new(f[0], f[1], f[2]);
                }
                Vector3::ZERO
            }

            #[func]
            pub fn move_player_aabb(
                &self,
                foot_pos: Vector3,
                width: f32,
                height: f32,
                delta: Vector3,
            ) -> VarDictionary {
                self.core
                    .move_player_aabb(foot_pos, width, height, delta, false)
            }

            #[func]
            pub fn move_player_aabb_ex(
                &self,
                foot_pos: Vector3,
                width: f32,
                height: f32,
                delta: Vector3,
                prevent_ledge_fall: bool,
            ) -> VarDictionary {
                self.core
                    .move_player_aabb(foot_pos, width, height, delta, prevent_ledge_fall)
            }

            #[func]
            #[allow(clippy::too_many_arguments)]
            pub fn step_player_kinematics(
                &self,
                foot_pos: Vector3,
                velocity: Vector3,
                wish_dir: Vector3,
                width: f32,
                height: f32,
                dt: f32,
                base_speed: f32,
                on_ground: bool,
                is_sprinting: bool,
                is_sneaking: bool,
                is_shallow_water: bool,
                jump_triggered: bool,
            ) -> VarDictionary {
                self.core.step_player_kinematics(
                    foot_pos,
                    velocity,
                    wish_dir,
                    width,
                    height,
                    dt,
                    base_speed,
                    on_ground,
                    is_sprinting,
                    is_sneaking,
                    is_shallow_water,
                    jump_triggered,
                )
            }

            #[func]
            pub fn can_place_item_at(
                &self,
                foot_pos: Vector3,
                width: f32,
                height: f32,
                target: Vector3i,
                item_key: GString,
            ) -> bool {
                self.core
                    .can_place_item_at(foot_pos, width, height, target, &item_key.to_string())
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
            pub fn get_visual_profile_json(&self) -> GString {
                self.core.get_visual_profile_json()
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
            pub fn validate_rhai_script(&self, source: GString) -> GString {
                GString::from(&self.core.validate_rhai_script(&source.to_string()))
            }

            #[func]
            pub fn validate_trigger_graph_json(&self, graph_json: GString) -> GString {
                GString::from(&self.core.validate_trigger_graph_json(&graph_json.to_string()))
            }

            #[func]
            pub fn trigger_block_interact(&mut self, pos: Vector3i) -> GString {
                let (json, signals) = self.core.trigger_block_interact([pos.x, pos.y, pos.z]);
                emit_signals(&mut self.base_mut(), signals);
                GString::from(&json)
            }

            #[func]
            pub fn get_container_snapshot_json(&self, pos: Vector3i) -> GString {
                GString::from(&self.core.get_container_snapshot_json([pos.x, pos.y, pos.z]))
            }

            #[func]
            pub fn container_put_item(
                &mut self,
                pos: Vector3i,
                slot: i32,
                item_key: GString,
                count: i32,
            ) -> GString {
                GString::from(&self.core.container_put_item(
                    [pos.x, pos.y, pos.z],
                    slot,
                    &item_key.to_string(),
                    count,
                ))
            }

            #[func]
            pub fn container_move_slot(
                &mut self,
                pos: Vector3i,
                from_slot: i32,
                to_slot: i32,
                count: i32,
            ) -> GString {
                GString::from(&self.core.container_move_slot(
                    [pos.x, pos.y, pos.z],
                    from_slot,
                    to_slot,
                    count,
                ))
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
