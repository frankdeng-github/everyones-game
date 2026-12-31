use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::Arc;

use voxel_core::{
    aabb_intersects_voxel, depenetrate_aabb, raycast_voxel, step_player_kinematics, sweep_aabb_ex,
    world_to_chunk_and_local, Aabb, ChunkData, ChunkPos, DimChunkPos, DimensionId,
    PlayerKinematicsInput, PlayerKinematicsOutput, RaycastHit, SweepResult, WorldVoxelPos,
    CHUNK_SIZE_I32, MC_DEFAULT_SLIPPERINESS,
};
use voxel_core::{ClientPacket, ClientTransport, ServerPacket, SimCommand, WorldSnapshot};
use voxel_schema::GameDataRegistry;

use crate::mesh_pool::{mesh_priority, MeshPool, MeshTask, OwnedNeighbors};
use crate::meshing::ChunkMeshData;

pub struct ClientWorld {
    pub registry: Arc<GameDataRegistry>,
    transport: Box<dyn ClientTransport>,
    active_dimension: DimensionId,
    chunks: HashMap<DimChunkPos, Arc<ChunkData>>,
    dirty_chunks: HashSet<DimChunkPos>,
    pending_mesh: HashSet<DimChunkPos>,
    ready_meshes: VecDeque<(DimChunkPos, ChunkMeshData)>,
    unloaded_chunks: VecDeque<DimChunkPos>,
    mesh_pool: MeshPool,
    latest_snapshot: Option<WorldSnapshot>,
    snapshot_dirty: bool,
    command_outputs: VecDeque<(bool, String)>,
    errors: VecDeque<String>,
}

impl ClientWorld {
    pub fn new(registry: Arc<GameDataRegistry>, transport: Box<dyn ClientTransport>) -> Self {
        let workers = std::thread::available_parallelism()
            .map(|n| n.get().clamp(2, 4))
            .unwrap_or(2);
        let mesh_pool = MeshPool::new(Arc::clone(&registry), workers);
        Self {
            registry,
            transport,
            active_dimension: DimensionId::overworld(),
            chunks: HashMap::new(),
            dirty_chunks: HashSet::new(),
            pending_mesh: HashSet::new(),
            ready_meshes: VecDeque::new(),
            unloaded_chunks: VecDeque::new(),
            mesh_pool,
            latest_snapshot: None,
            snapshot_dirty: false,
            command_outputs: VecDeque::new(),
            errors: VecDeque::new(),
        }
    }

    pub fn send_packet(&self, pkt: ClientPacket) -> bool {
        self.transport.send(pkt)
    }

    pub fn send_command(&self, cmd: SimCommand) -> bool {
        self.transport.send(ClientPacket::Command(cmd))
    }

    pub fn active_dimension(&self) -> &DimensionId {
        &self.active_dimension
    }

    pub fn cached_chunk_count(&self) -> usize {
        self.chunks.len()
    }

    pub fn sweep_player_aabb(
        &self,
        foot_pos: [f32; 3],
        width: f32,
        height: f32,
        delta: [f32; 3],
    ) -> SweepResult {
        self.sweep_player_aabb_ex(foot_pos, width, height, delta, false)
    }

    pub fn sweep_player_aabb_ex(
        &self,
        foot_pos: [f32; 3],
        width: f32,
        height: f32,
        delta: [f32; 3],
        prevent_ledge_fall: bool,
    ) -> SweepResult {
        let aabb = Aabb::from_foot_center(foot_pos[0], foot_pos[1], foot_pos[2], width, height);
        let foot_voxel = WorldVoxelPos::new(
            foot_pos[0].floor() as i32,
            foot_pos[1].floor() as i32,
            foot_pos[2].floor() as i32,
        );
        let (foot_chunk, _) = world_to_chunk_and_local(foot_voxel);
        let foot_dpos = DimChunkPos::new(self.active_dimension.clone(), foot_chunk);
        if !self.chunks.contains_key(&foot_dpos) {
            return SweepResult {
                min: aabb.min,
                delta_applied: [0.0, 0.0, 0.0],
                collided_x: false,
                collided_y: true,
                collided_z: false,
                on_ground: true,
            };
        }

        let is_solid = |wx: i32, wy: i32, wz: i32| {
            let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(wx, wy, wz));
            let dpos = DimChunkPos::new(self.active_dimension.clone(), cpos);
            let Some(chunk) = self.chunks.get(&dpos) else {
                return false;
            };
            let id = chunk.get(local.x as usize, local.y as usize, local.z as usize);
            self.registry.block(id).is_some_and(|b| b.solid)
        };

        let start = depenetrate_aabb(aabb, is_solid);
        let mut res = sweep_aabb_ex(start, delta, prevent_ledge_fall, is_solid);
        res.delta_applied[0] += start.min[0] - aabb.min[0];
        res.delta_applied[1] += start.min[1] - aabb.min[1];
        res.delta_applied[2] += start.min[2] - aabb.min[2];
        res
    }

    pub fn step_player_kinematics(
        &self,
        mut input: PlayerKinematicsInput,
    ) -> PlayerKinematicsOutput {
        let foot_voxel = WorldVoxelPos::new(
            input.foot_pos[0].floor() as i32,
            input.foot_pos[1].floor() as i32,
            input.foot_pos[2].floor() as i32,
        );
        let (foot_chunk, _) = world_to_chunk_and_local(foot_voxel);
        let foot_dpos = DimChunkPos::new(self.active_dimension.clone(), foot_chunk);
        if !self.chunks.contains_key(&foot_dpos) {
            return PlayerKinematicsOutput {
                foot_pos: input.foot_pos,
                velocity: [0.0, 0.0, 0.0],
                on_ground: true,
                collided_x: false,
                collided_y: true,
                collided_z: false,
                stepped_up: false,
            };
        }

        // Sample slipperiness of the block beneath the player's feet.
        let below_voxel = WorldVoxelPos::new(
            input.foot_pos[0].floor() as i32,
            (input.foot_pos[1] - 0.1).floor() as i32,
            input.foot_pos[2].floor() as i32,
        );
        let (bcpos, blocal) = world_to_chunk_and_local(below_voxel);
        let bdpos = DimChunkPos::new(self.active_dimension.clone(), bcpos);
        if let Some(chunk) = self.chunks.get(&bdpos) {
            let id = chunk.get(blocal.x as usize, blocal.y as usize, blocal.z as usize);
            if let Some(bdef) = self.registry.block(id) {
                if bdef.solid {
                    input.ground_slipperiness = bdef.slipperiness;
                } else {
                    input.ground_slipperiness = MC_DEFAULT_SLIPPERINESS;
                }
            }
        }

        step_player_kinematics(input, |wx, wy, wz| {
            let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(wx, wy, wz));
            let dpos = DimChunkPos::new(self.active_dimension.clone(), cpos);
            let Some(chunk) = self.chunks.get(&dpos) else {
                return false;
            };
            let id = chunk.get(local.x as usize, local.y as usize, local.z as usize);
            self.registry.block(id).is_some_and(|b| b.solid)
        })
    }

    pub fn can_place_item_at(
        &self,
        foot_pos: [f32; 3],
        width: f32,
        height: f32,
        target: [i32; 3],
        item_key: &str,
    ) -> bool {
        if !item_key.is_empty() {
            let Some(item_def) = self.registry.item_by_id(item_key) else {
                return false;
            };
            let Some(block_key) = item_def.place_block.as_deref() else {
                return false;
            };
            let Some(block_id) = self.registry.block_id(block_key) else {
                return false;
            };
            if !self.registry.block(block_id).is_some_and(|b| b.solid) {
                return true;
            }
        }

        let [tx, ty, tz] = target;
        let player_aabb =
            Aabb::from_foot_center(foot_pos[0], foot_pos[1], foot_pos[2], width, height);
        if aabb_intersects_voxel(player_aabb, tx, ty, tz) {
            return false;
        }
        if let Some(snap) = self.latest_snapshot.as_ref() {
            for comp in &snap.companions {
                let comp_aabb = Aabb::from_foot_center(comp.x, comp.y, comp.z, 0.5, 1.2);
                if aabb_intersects_voxel(comp_aabb, tx, ty, tz) {
                    return false;
                }
            }
            for ent in &snap.entities {
                if ent.hp <= 0.0 {
                    continue;
                }
                let ent_aabb = Aabb::from_foot_center(
                    ent.x,
                    ent.y,
                    ent.z,
                    ent.width.max(0.2),
                    ent.height.max(0.2),
                );
                if aabb_intersects_voxel(ent_aabb, tx, ty, tz) {
                    return false;
                }
            }
        }
        true
    }

    pub fn reload_registry(&mut self, new_registry: Arc<GameDataRegistry>) {
        self.registry = Arc::clone(&new_registry);
        let workers = std::thread::available_parallelism()
            .map(|n| n.get().clamp(2, 4))
            .unwrap_or(2);
        self.mesh_pool = MeshPool::new(new_registry, workers);
        self.pending_mesh.clear();
        self.ready_meshes.clear();
        for pos in self.chunks.keys() {
            if pos.dim == self.active_dimension {
                self.dirty_chunks.insert(pos.clone());
            }
        }
    }

    fn handle_server_packet(&mut self, pkt: ServerPacket) {
        match pkt {
            ServerPacket::HandshakeAck {
                default_dimension, ..
            } => {
                self.active_dimension = default_dimension;
            }
            ServerPacket::ChunkLoaded { pos, chunk } => {
                // Already-loaded face neighbours were meshed against "missing" (air) here;
                // rebuild them so boundary faces (e.g. water walls) are culled.
                let cp = pos.pos;
                for (dx, dy, dz) in [
                    (1, 0, 0),
                    (-1, 0, 0),
                    (0, 1, 0),
                    (0, -1, 0),
                    (0, 0, 1),
                    (0, 0, -1),
                ] {
                    let npos = DimChunkPos::new(
                        pos.dim.clone(),
                        ChunkPos::new(cp.x + dx, cp.y + dy, cp.z + dz),
                    );
                    if self.chunks.contains_key(&npos) {
                        self.dirty_chunks.insert(npos);
                    }
                }
                self.chunks.insert(pos.clone(), chunk);
                self.dirty_chunks.insert(pos);
            }
            ServerPacket::ChunkUnloaded { pos } => {
                self.chunks.remove(&pos);
                self.dirty_chunks.remove(&pos);
                self.pending_mesh.remove(&pos);
                self.ready_meshes.retain(|(p, _)| p != &pos);
                self.unloaded_chunks.push_back(pos);
            }
            ServerPacket::BlockDelta {
                pos,
                local,
                block_id,
            } => {
                if let Some(arc_chunk) = self.chunks.get_mut(&pos) {
                    let chunk_mut = Arc::make_mut(arc_chunk);
                    chunk_mut.set(
                        local.x as usize,
                        local.y as usize,
                        local.z as usize,
                        block_id,
                    );
                    if block_id == 0 {
                        let idx = ChunkData::voxel_index(
                            local.x as usize,
                            local.y as usize,
                            local.z as usize,
                        ) as u16;
                        chunk_mut.clear_state_meta(idx);
                    }
                    self.mark_dirty_with_neighbors(
                        &pos,
                        local.x as usize,
                        local.y as usize,
                        local.z as usize,
                    );
                }
            }
            ServerPacket::BlockMetaUpdated { pos, local, meta } => {
                if let Some(arc_chunk) = self.chunks.get_mut(&pos) {
                    let chunk_mut = Arc::make_mut(arc_chunk);
                    let idx = ChunkData::voxel_index(
                        local.x as usize,
                        local.y as usize,
                        local.z as usize,
                    ) as u16;
                    match meta {
                        Some(v) => chunk_mut.set_state_meta(idx, v),
                        None => chunk_mut.clear_state_meta(idx),
                    }
                }
            }
            ServerPacket::ChunkLightUpdated { pos, light } => {
                if let Some(arc_chunk) = self.chunks.get_mut(&pos) {
                    Arc::make_mut(arc_chunk).set_light((*light).clone());
                    self.dirty_chunks.insert(pos.clone());
                    let cp = pos.pos;
                    for (dx, dy, dz) in [
                        (1, 0, 0),
                        (-1, 0, 0),
                        (0, 1, 0),
                        (0, -1, 0),
                        (0, 0, 1),
                        (0, 0, -1),
                    ] {
                        let npos = DimChunkPos::new(
                            pos.dim.clone(),
                            ChunkPos::new(cp.x + dx, cp.y + dy, cp.z + dz),
                        );
                        if self.chunks.contains_key(&npos) {
                            self.dirty_chunks.insert(npos);
                        }
                    }
                }
            }
            ServerPacket::WorldSnapshot(mut snap) => {
                if let Ok(dim) = DimensionId::parse(&snap.dimension) {
                    self.active_dimension = dim;
                }
                snap.perf.pending_meshes = self.pending_mesh.len();
                snap.perf.ready_meshes = self.ready_meshes.len();
                self.latest_snapshot = Some(snap);
                self.snapshot_dirty = true;
            }
            ServerPacket::CommandOutput { ok, message } => {
                self.command_outputs.push_back((ok, message));
            }
            ServerPacket::Error { message } => {
                self.errors.push_back(message);
            }
        }
    }

    fn drain_completed_meshes(&mut self) {
        while let Some(res) = self.mesh_pool.try_recv() {
            self.pending_mesh.remove(&res.pos);
            if self.chunks.contains_key(&res.pos) {
                self.ready_meshes.push_back((res.pos, res.mesh));
            }
        }
    }

    fn collect_owned_neighbors(&self, pos: &DimChunkPos) -> Box<OwnedNeighbors> {
        let dim = &pos.dim;
        let cp = pos.pos;
        let get = |dx: i32, dy: i32, dz: i32| {
            self.chunks
                .get(&DimChunkPos::new(
                    dim.clone(),
                    ChunkPos::new(cp.x + dx, cp.y + dy, cp.z + dz),
                ))
                .cloned()
        };
        Box::new(OwnedNeighbors {
            pos_x: get(1, 0, 0),
            neg_x: get(-1, 0, 0),
            pos_y: get(0, 1, 0),
            neg_y: get(0, -1, 0),
            pos_z: get(0, 0, 1),
            neg_z: get(0, 0, -1),
        })
    }

    fn schedule_dirty_meshes(&mut self) {
        let pchunk = self
            .latest_snapshot
            .as_ref()
            .map(|s| {
                let (c, _) = world_to_chunk_and_local(WorldVoxelPos::new(
                    s.player_pos[0].floor() as i32,
                    s.player_pos[1].floor() as i32,
                    s.player_pos[2].floor() as i32,
                ));
                c
            })
            .unwrap_or_else(|| ChunkPos::new(0, 0, 0));

        let dirty: Vec<DimChunkPos> = self.dirty_chunks.drain().collect();
        for pos in dirty {
            if pos.dim != self.active_dimension {
                self.dirty_chunks.insert(pos);
                continue;
            }
            if let Some(chunk) = self.chunks.get(&pos).cloned() {
                if !self.pending_mesh.insert(pos.clone()) {
                    self.dirty_chunks.insert(pos);
                    continue;
                }
                let neighbors = self.collect_owned_neighbors(&pos);
                let cp = pos.pos;
                self.mesh_pool.submit(MeshTask {
                    pos,
                    chunk,
                    neighbors,
                    priority: mesh_priority(pchunk, cp),
                });
            }
        }
    }

    pub fn poll(&mut self) {
        while let Some(pkt) = self.transport.try_recv() {
            self.handle_server_packet(pkt);
        }
        self.drain_completed_meshes();
        self.schedule_dirty_meshes();
    }

    pub fn block_key_at(&self, wx: i32, wy: i32, wz: i32) -> Option<&str> {
        let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(wx, wy, wz));
        let key = DimChunkPos::new(self.active_dimension.clone(), cpos);
        let chunk = self.chunks.get(&key)?;
        let id = chunk.get(local.x as usize, local.y as usize, local.z as usize);
        self.registry.block(id).map(|b| b.key.as_str())
    }

    /// Read-only scan of currently loaded client chunks for top-exposed surface cells
    /// matching `block_key` (exact key or `:<block_key>` suffix) with air directly above.
    /// Returns `[wx, wy_above, wz]` coordinates without generating unloaded chunks or polling.
    pub fn loaded_surface_spots_for_block(
        &self,
        center_x: i32,
        center_z: i32,
        radius: i32,
        block_key: &str,
    ) -> Vec<[i32; 3]> {
        let r = radius.clamp(1, 48);
        let r2 = r * r;
        let suffix = format!(":{block_key}");
        let target_ids: Vec<u16> = self
            .registry
            .blocks
            .iter()
            .enumerate()
            .filter_map(|(idx, def)| {
                if def.key == block_key || def.key.ends_with(&suffix) {
                    Some(idx as u16)
                } else {
                    None
                }
            })
            .collect();
        if target_ids.is_empty() {
            return Vec::new();
        }
        let air_id = self.registry.block_id("air").unwrap_or(0);

        let min_cx = (center_x - r).div_euclid(CHUNK_SIZE_I32);
        let max_cx = (center_x + r).div_euclid(CHUNK_SIZE_I32);
        let min_cz = (center_z - r).div_euclid(CHUNK_SIZE_I32);
        let max_cz = (center_z + r).div_euclid(CHUNK_SIZE_I32);

        type ColumnChunks<'a> = Vec<(i32, &'a ChunkData)>;
        let mut columns: HashMap<(i32, i32), ColumnChunks<'_>> = HashMap::new();
        for (dpos, chunk) in &self.chunks {
            if dpos.dim != self.active_dimension {
                continue;
            }
            let cp = dpos.pos;
            if cp.x < min_cx || cp.x > max_cx || cp.z < min_cz || cp.z > max_cz {
                continue;
            }
            columns
                .entry((cp.x, cp.z))
                .or_default()
                .push((cp.y, chunk.as_ref()));
        }

        let mut spots = Vec::new();
        for ((cx, cz), mut col_chunks) in columns {
            col_chunks.sort_by_key(|&(cy, _)| std::cmp::Reverse(cy));
            let base_x = cx * CHUNK_SIZE_I32;
            let base_z = cz * CHUNK_SIZE_I32;
            for lz in 0..CHUNK_SIZE_I32 {
                let wz = base_z + lz;
                let dz = wz - center_z;
                let dz2 = dz * dz;
                if dz2 > r2 {
                    continue;
                }
                for lx in 0..CHUNK_SIZE_I32 {
                    let wx = base_x + lx;
                    let dx = wx - center_x;
                    if dx * dx + dz2 > r2 {
                        continue;
                    }
                    let u_lx = lx as usize;
                    let u_lz = lz as usize;
                    'column_scan: for &(cy, chunk) in &col_chunks {
                        let base_y = cy * CHUNK_SIZE_I32;
                        for ly in (0..16usize).rev() {
                            let id = chunk.get(u_lx, ly, u_lz);
                            if id == air_id {
                                continue;
                            }
                            if target_ids.contains(&id) {
                                spots.push([wx, base_y + ly as i32 + 1, wz]);
                            }
                            break 'column_scan;
                        }
                    }
                }
            }
        }
        spots
    }

    /// Read-only highest solid/liquid Y coordinate in currently loaded client chunks at `(wx, wz)`.
    /// Returns `None` if no loaded non-air block exists in that column.
    pub fn loaded_column_top_y(&self, wx: i32, wz: i32) -> Option<i32> {
        let cx = wx.div_euclid(CHUNK_SIZE_I32);
        let cz = wz.div_euclid(CHUNK_SIZE_I32);
        let lx = wx.rem_euclid(CHUNK_SIZE_I32) as usize;
        let lz = wz.rem_euclid(CHUNK_SIZE_I32) as usize;
        let air_id = self.registry.block_id("air").unwrap_or(0);
        let mut best_y: Option<i32> = None;
        for (dpos, chunk) in &self.chunks {
            if dpos.dim != self.active_dimension || dpos.pos.x != cx || dpos.pos.z != cz {
                continue;
            }
            let base_y = dpos.pos.y * CHUNK_SIZE_I32;
            if let Some(cur_best) = best_y {
                if base_y + CHUNK_SIZE_I32 - 1 <= cur_best {
                    continue;
                }
            }
            for ly in (0..16usize).rev() {
                let id = chunk.get(lx, ly, lz);
                if id != air_id {
                    let wy = base_y + ly as i32;
                    best_y = Some(best_y.map_or(wy, |b| b.max(wy)));
                    break;
                }
            }
        }
        best_y
    }

    pub fn water_flow_at(&self, pos: [f32; 3]) -> [f32; 3] {
        let Some(water_id) = self.registry.block_id("water") else {
            return [0.0, 0.0, 0.0];
        };
        voxel_core::sample_water_flow_dir_with(pos, |wp| {
            let (cpos, lpos) = world_to_chunk_and_local(wp);
            let dpos = DimChunkPos::new(self.active_dimension.clone(), cpos);
            let chunk = self.chunks.get(&dpos)?;
            if chunk.get(lpos.x as usize, lpos.y as usize, lpos.z as usize) != water_id {
                return None;
            }
            let idx =
                ChunkData::voxel_index(lpos.x as usize, lpos.y as usize, lpos.z as usize) as u16;
            Some(chunk.state_meta(idx).unwrap_or(0) & 0x0F)
        })
    }

    pub fn raycast_voxel(
        &self,
        origin: [f32; 3],
        dir: [f32; 3],
        max_dist: f32,
    ) -> Option<RaycastHit> {
        let air_id = self.registry.block_id("air").unwrap_or(0);
        raycast_voxel(origin, dir, max_dist, |wpos| {
            let (cpos, local) = world_to_chunk_and_local(wpos);
            let key = DimChunkPos::new(self.active_dimension.clone(), cpos);
            let Some(chunk) = self.chunks.get(&key) else {
                return air_id;
            };
            let id = chunk.get(local.x as usize, local.y as usize, local.z as usize);
            if self.registry.block(id).is_some_and(|b| b.solid) {
                id
            } else {
                air_id
            }
        })
    }

    pub fn drain_ready_meshes(&mut self, max_count: usize) -> Vec<(DimChunkPos, ChunkMeshData)> {
        let n = max_count.min(self.ready_meshes.len());
        self.ready_meshes.drain(..n).collect()
    }

    pub fn drain_unloaded_chunks(&mut self) -> Vec<DimChunkPos> {
        self.unloaded_chunks.drain(..).collect()
    }

    pub fn take_snapshot_if_dirty(&mut self) -> Option<WorldSnapshot> {
        if self.snapshot_dirty {
            self.snapshot_dirty = false;
            self.latest_snapshot.clone()
        } else {
            None
        }
    }

    pub fn latest_snapshot(&self) -> Option<&WorldSnapshot> {
        self.latest_snapshot.as_ref()
    }

    pub fn drain_command_outputs(&mut self) -> Vec<(bool, String)> {
        self.command_outputs.drain(..).collect()
    }

    pub fn drain_errors(&mut self) -> Vec<String> {
        self.errors.drain(..).collect()
    }

    fn mark_dirty_with_neighbors(&mut self, dpos: &DimChunkPos, lx: usize, ly: usize, lz: usize) {
        self.dirty_chunks.insert(dpos.clone());
        let dim = &dpos.dim;
        let cp = dpos.pos;
        if lx == 0 {
            self.dirty_chunks.insert(DimChunkPos::new(
                dim.clone(),
                ChunkPos::new(cp.x - 1, cp.y, cp.z),
            ));
        } else if lx == 15 {
            self.dirty_chunks.insert(DimChunkPos::new(
                dim.clone(),
                ChunkPos::new(cp.x + 1, cp.y, cp.z),
            ));
        }
        if ly == 0 {
            self.dirty_chunks.insert(DimChunkPos::new(
                dim.clone(),
                ChunkPos::new(cp.x, cp.y - 1, cp.z),
            ));
        } else if ly == 15 {
            self.dirty_chunks.insert(DimChunkPos::new(
                dim.clone(),
                ChunkPos::new(cp.x, cp.y + 1, cp.z),
            ));
        }
        if lz == 0 {
            self.dirty_chunks.insert(DimChunkPos::new(
                dim.clone(),
                ChunkPos::new(cp.x, cp.y, cp.z - 1),
            ));
        } else if lz == 15 {
            self.dirty_chunks.insert(DimChunkPos::new(
                dim.clone(),
                ChunkPos::new(cp.x, cp.y, cp.z + 1),
            ));
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::Path;

    struct NullClientTransport;
    impl ClientTransport for NullClientTransport {
        fn send(&self, _packet: ClientPacket) -> bool {
            true
        }
        fn try_recv(&self) -> Option<ServerPacket> {
            None
        }
    }

    #[test]
    fn loaded_surface_spots_for_block_reads_exposed_grass_only() {
        let data_dir = Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data");
        let registry =
            Arc::new(GameDataRegistry::load_from_dir(&data_dir).expect("load data registry"));
        let grass_id = registry.block_id("grass").expect("grass block");
        let stone_id = registry.block_id("stone").expect("stone block");
        let leaves_id = registry.block_id("oak_leaves").expect("oak_leaves block");

        let mut world = ClientWorld::new(Arc::clone(&registry), Box::new(NullClientTransport));
        let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
        // Exposed grass at (2, 5, 3) -> spot at (2, 6, 3).
        chunk.set(2, 5, 3, grass_id);
        // Covered grass under oak_leaves at (4, 5, 3) -> excluded.
        chunk.set(4, 5, 3, grass_id);
        chunk.set(4, 8, 3, leaves_id);
        // Exposed stone at (6, 5, 3) -> excluded.
        chunk.set(6, 5, 3, stone_id);

        world.chunks.insert(
            DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0)),
            Arc::new(chunk),
        );

        let spots = world.loaded_surface_spots_for_block(3, 3, 6, "grass");
        assert_eq!(spots, vec![[2, 6, 3]]);
        assert_eq!(world.chunks.len(), 1);
    }
}
