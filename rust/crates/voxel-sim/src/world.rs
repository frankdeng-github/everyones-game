use std::collections::{HashMap, HashSet, VecDeque};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Instant;

use voxel_core::{
    world_to_chunk_and_local, ChunkData, ChunkMeshData, ChunkPos, TerrainGenerator, WorldVoxelPos,
    CHUNK_SIZE_I32, CHUNK_VOLUME,
};
use voxel_data::GameDataRegistry;

use crate::companion::{CompanionBrain, DeterministicGatherBrain, WorldAccess};
use crate::protocol::{
    CompanionState, HotbarSlotSnapshot, InventorySlot, PerfStatsSnapshot, SimCommand, SimEvent,
    WorldSnapshot,
};
use crate::storage_io::{StorageIo, StorageResult};
use crate::worker::{chunk_priority, OwnedNeighbors, WorkerPool, WorkerTask};

const HOTBAR_SIZE: usize = 9;
const MAX_COMPANIONS: usize = 2;

pub struct SimRuntime {
    pub seed: u64,
    pub registry: Arc<GameDataRegistry>,
    pub player_pos: [f32; 3],
    pub selected_hotbar: usize,
    pub hotbar: Vec<HotbarSlotSnapshot>,
    pub inventory: Vec<InventorySlot>,
    pub camp_stockpile: Vec<InventorySlot>,
    chunks: HashMap<ChunkPos, Arc<ChunkData>>,
    dirty_chunks: HashSet<ChunkPos>,
    pending_gen: HashSet<ChunkPos>,
    pending_mesh: HashSet<ChunkPos>,
    ready_meshes: VecDeque<(ChunkPos, ChunkMeshData)>,
    worker_pool: WorkerPool,
    storage_io: Option<StorageIo>,
    companions: Vec<Box<dyn CompanionBrain>>,
    queue: VecDeque<SimCommand>,
    last_tick_ms: f32,
}

impl SimRuntime {
    pub fn new(seed: u64, registry: Arc<GameDataRegistry>) -> Self {
        Self::create(seed, registry, None)
    }

    pub fn new_with_storage(seed: u64, registry: Arc<GameDataRegistry>, save_dir: PathBuf) -> Self {
        Self::create(seed, registry, Some(StorageIo::new(save_dir)))
    }

    fn create(seed: u64, registry: Arc<GameDataRegistry>, storage_io: Option<StorageIo>) -> Self {
        let workers = std::thread::available_parallelism()
            .map(|n| n.get().clamp(2, 4))
            .unwrap_or(2);
        let worker_pool = WorkerPool::new(Arc::clone(&registry), workers);

        let mut rt = Self {
            seed,
            registry,
            player_pos: [0.0, 20.0, 0.0],
            selected_hotbar: 0,
            hotbar: (0..HOTBAR_SIZE)
                .map(|slot| HotbarSlotSnapshot {
                    slot,
                    item_key: None,
                    count: 0,
                })
                .collect(),
            inventory: Vec::new(),
            camp_stockpile: Vec::new(),
            chunks: HashMap::new(),
            dirty_chunks: HashSet::new(),
            pending_gen: HashSet::new(),
            pending_mesh: HashSet::new(),
            ready_meshes: VecDeque::new(),
            worker_pool,
            storage_io,
            companions: Vec::new(),
            queue: VecDeque::new(),
            last_tick_ms: 0.0,
        };

        // Starter kit so player can test immediately
        rt.add_item("camp_beacon", 1);
        rt.add_item("planks", 16);
        rt.add_item("cobblestone", 16);
        rt.ensure_chunks_around_player(3);
        rt
    }

    pub fn raycast_voxel(
        &self,
        origin: [f32; 3],
        dir: [f32; 3],
        max_dist: f32,
    ) -> Option<voxel_core::RaycastHit> {
        let air_id = self.registry.block_id("air").unwrap_or(0);
        voxel_core::raycast_voxel(origin, dir, max_dist, |wpos| {
            let (cpos, local) = world_to_chunk_and_local(wpos);
            let Some(chunk) = self.chunks.get(&cpos) else {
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

    pub fn flush_all_dirty_to_storage(&self) {
        let Some(storage) = &self.storage_io else {
            return;
        };
        for (pos, chunk) in &self.chunks {
            storage.request_save(*pos, chunk.to_dense());
        }
    }

    pub fn enqueue(&mut self, cmd: SimCommand) {
        self.queue.push_back(cmd);
    }

    pub fn player_chunk(&self) -> ChunkPos {
        let (cpos, _) = world_to_chunk_and_local(WorldVoxelPos::new(
            self.player_pos[0].floor() as i32,
            self.player_pos[1].floor() as i32,
            self.player_pos[2].floor() as i32,
        ));
        cpos
    }

    pub fn ensure_chunks_around_player(&mut self, radius: i32) {
        let center = self.player_chunk();
        let mut targets = Vec::new();
        for dy in -1..=1 {
            for dz in -radius..=radius {
                for dx in -radius..=radius {
                    let pos = ChunkPos::new(center.x + dx, center.y + dy, center.z + dz);
                    if !self.chunks.contains_key(&pos) && !self.pending_gen.contains(&pos) {
                        targets.push((chunk_priority(center, pos), pos));
                    }
                }
            }
        }
        targets.sort_by_key(|(prio, _)| *prio);

        for (prio, pos) in targets {
            self.pending_gen.insert(pos);
            if let Some(storage) = &self.storage_io {
                storage.request_load(pos);
            } else {
                self.worker_pool.submit(WorkerTask::GenChunk {
                    pos,
                    seed: self.seed,
                    priority: prio,
                });
            }
        }
    }

    pub fn surface_height_at(&mut self, wx: i32, wz: i32) -> i32 {
        let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(wx, 0, wz));
        // Ensure column chunks y = -1..=2 are available synchronously if not loaded
        for cy in (-1..=2).rev() {
            let pos = ChunkPos::new(cpos.x, cy, cpos.z);
            let chunk = self.chunks.entry(pos).or_insert_with(|| {
                Arc::new(TerrainGenerator::generate_chunk(
                    self.seed,
                    pos,
                    &self.registry,
                ))
            });
            for ly in (0..CHUNK_SIZE_I32).rev() {
                let id = chunk.get(local.x as usize, ly as usize, local.z as usize);
                if self.registry.block(id).is_some_and(|b| b.solid) {
                    return cy * CHUNK_SIZE_I32 + ly + 1;
                }
            }
        }
        20
    }

    pub fn get_chunk(&self, pos: ChunkPos) -> Option<&ChunkData> {
        self.chunks.get(&pos).map(|c| c.as_ref())
    }

    pub fn insert_chunk_for_test(&mut self, chunk: ChunkData) {
        let pos = chunk.pos;
        self.pending_gen.remove(&pos);
        self.chunks.insert(pos, Arc::new(chunk));
        self.dirty_chunks.insert(pos);
    }

    pub fn drain_ready_meshes(&mut self, max_count: usize) -> Vec<(ChunkPos, ChunkMeshData)> {
        let n = max_count.min(self.ready_meshes.len());
        self.ready_meshes.drain(..n).collect()
    }

    pub fn tick(&mut self, dt: f32) -> Vec<SimEvent> {
        let start = Instant::now();
        let mut events = Vec::new();
        let clamped_dt = dt.clamp(0.0, 0.1);

        // 1. Process queued commands
        while let Some(cmd) = self.queue.pop_front() {
            self.handle_command(cmd, &mut events);
        }

        // 2. Drain storage I/O results
        if let Some(storage) = &self.storage_io {
            let mut loaded = Vec::new();
            while let Some(res) = storage.try_recv() {
                loaded.push(res);
            }
            for res in loaded {
                match res {
                    StorageResult::Loaded {
                        pos,
                        voxels: Some(voxels),
                    } => {
                        self.pending_gen.remove(&pos);
                        let mut chunk = ChunkData::new(pos);
                        if voxels.len() == CHUNK_VOLUME {
                            for (i, &v) in voxels.iter().enumerate() {
                                let x = i % 16;
                                let z = (i / 16) % 16;
                                let y = i / 256;
                                chunk.set(x, y, z, v);
                            }
                        }
                        self.chunks.insert(pos, Arc::new(chunk));
                        self.dirty_chunks.insert(pos);
                        events.push(SimEvent::ChunkDirty { pos });
                    }
                    StorageResult::Loaded { pos, voxels: None } => {
                        let prio = chunk_priority(self.player_chunk(), pos);
                        self.worker_pool.submit(WorkerTask::GenChunk {
                            pos,
                            seed: self.seed,
                            priority: prio,
                        });
                    }
                    StorageResult::Saved { .. } => {}
                    StorageResult::Error { pos, message } => {
                        self.pending_gen.remove(&pos);
                        events.push(SimEvent::Error { message });
                    }
                }
            }
        }

        // 3. Drain worker pool results
        while let Some(res) = self.worker_pool.try_recv() {
            match res {
                crate::worker::WorkerResult::ChunkGenerated { pos, chunk } => {
                    self.pending_gen.remove(&pos);
                    if let std::collections::hash_map::Entry::Vacant(e) = self.chunks.entry(pos) {
                        e.insert(Arc::new(chunk));
                        self.dirty_chunks.insert(pos);
                        events.push(SimEvent::ChunkDirty { pos });
                    }
                }
                crate::worker::WorkerResult::ChunkMeshed { pos, mesh } => {
                    self.pending_mesh.remove(&pos);
                    self.ready_meshes.push_back((pos, mesh));
                    events.push(SimEvent::MeshReady { pos });
                }
            }
        }

        // 4. Tick companions
        let mut comp_events = Vec::new();
        let mut comp_world = SimWorldAccess {
            registry: &self.registry,
            chunks: &mut self.chunks,
            dirty_chunks: &mut self.dirty_chunks,
            storage_io: self.storage_io.as_ref(),
            camp_stockpile: &mut self.camp_stockpile,
            events: &mut comp_events,
        };
        for comp in &mut self.companions {
            let snap = comp.tick(&mut comp_world, clamped_dt);
            comp_world.events.push(SimEvent::CompanionUpdated {
                x: snap.x,
                y: snap.y,
                z: snap.z,
                mode: snap.state,
            });
        }
        events.extend(comp_events);

        // 5. Dispatch dirty chunks to mesher
        let dirty: Vec<ChunkPos> = self.dirty_chunks.drain().collect();
        let pchunk = self.player_chunk();
        for pos in dirty {
            if let Some(chunk) = self.chunks.get(&pos).cloned() {
                if self.pending_mesh.insert(pos) {
                    let neighbors = Box::new(OwnedNeighbors {
                        pos_x: self
                            .chunks
                            .get(&ChunkPos::new(pos.x + 1, pos.y, pos.z))
                            .cloned(),
                        neg_x: self
                            .chunks
                            .get(&ChunkPos::new(pos.x - 1, pos.y, pos.z))
                            .cloned(),
                        pos_y: self
                            .chunks
                            .get(&ChunkPos::new(pos.x, pos.y + 1, pos.z))
                            .cloned(),
                        neg_y: self
                            .chunks
                            .get(&ChunkPos::new(pos.x, pos.y - 1, pos.z))
                            .cloned(),
                        pos_z: self
                            .chunks
                            .get(&ChunkPos::new(pos.x, pos.y, pos.z + 1))
                            .cloned(),
                        neg_z: self
                            .chunks
                            .get(&ChunkPos::new(pos.x, pos.y, pos.z - 1))
                            .cloned(),
                    });
                    self.worker_pool.submit(WorkerTask::MeshChunk {
                        pos,
                        chunk,
                        neighbors,
                        priority: chunk_priority(pchunk, pos),
                    });
                }
            }
        }

        self.last_tick_ms = start.elapsed().as_secs_f32() * 1000.0;
        events
    }

    pub fn snapshot(&self) -> WorldSnapshot {
        let first_comp = self
            .companions
            .first()
            .map(|c| {
                let s = c.snapshot();
                CompanionState {
                    x: s.x,
                    y: s.y,
                    z: s.z,
                    mode: s.state,
                }
            })
            .unwrap_or(CompanionState {
                x: self.player_pos[0] + 2.0,
                y: self.player_pos[1],
                z: self.player_pos[2] + 2.0,
                mode: "none".to_string(),
            });

        WorldSnapshot {
            player_pos: self.player_pos,
            selected_hotbar: self.selected_hotbar,
            hotbar: self.hotbar.clone(),
            inventory: self.inventory.clone(),
            companion: first_comp,
            companions: self.companions.iter().map(|c| c.snapshot()).collect(),
            camp_stockpile: self.camp_stockpile.clone(),
            perf: PerfStatsSnapshot {
                tick_ms: self.last_tick_ms,
                loaded_chunks: self.chunks.len(),
                pending_meshes: self.pending_mesh.len(),
                ready_meshes: self.ready_meshes.len(),
                active_companions: self.companions.len(),
            },
        }
    }

    fn handle_command(&mut self, cmd: SimCommand, events: &mut Vec<SimEvent>) {
        match cmd {
            SimCommand::MovePlayer { dx, dy, dz } => {
                let prev_chunk = self.player_chunk();
                self.player_pos[0] += dx;
                self.player_pos[1] += dy;
                self.player_pos[2] += dz;
                if self.player_chunk() != prev_chunk {
                    self.ensure_chunks_around_player(3);
                }
            }
            SimCommand::SetPlayerPos { x, y, z } => {
                let prev_chunk = self.player_chunk();
                self.player_pos = [x, y, z];
                if self.player_chunk() != prev_chunk {
                    self.ensure_chunks_around_player(3);
                }
            }
            SimCommand::SelectHotbar { slot } => {
                if slot < HOTBAR_SIZE {
                    self.selected_hotbar = slot;
                }
            }
            SimCommand::BreakBlock { x, y, z } => {
                if let Some(drop_item) = break_voxel(
                    &self.registry,
                    &mut self.chunks,
                    &mut self.dirty_chunks,
                    self.storage_io.as_ref(),
                    x,
                    y,
                    z,
                    events,
                ) {
                    self.add_item(&drop_item, 1);
                    events.push(SimEvent::InventoryChanged);
                }
            }
            SimCommand::PlaceBlock { x, y, z, item_key } => {
                let Some(item_def) = self
                    .registry
                    .items
                    .iter()
                    .find(|i| i.key == item_key)
                    .cloned()
                else {
                    events.push(SimEvent::Error {
                        message: format!("Unknown item: {item_key}"),
                    });
                    return;
                };
                let Some(block_key) = item_def.place_block else {
                    events.push(SimEvent::Error {
                        message: format!("Item {item_key} is not placeable"),
                    });
                    return;
                };
                let Some(block_id) = self.registry.block_id(&block_key) else {
                    events.push(SimEvent::Error {
                        message: format!("Unknown block: {block_key}"),
                    });
                    return;
                };
                if !self.consume_item(&item_key, 1) {
                    events.push(SimEvent::Error {
                        message: format!("Insufficient {item_key}"),
                    });
                    return;
                }
                set_voxel(
                    &mut self.chunks,
                    &mut self.dirty_chunks,
                    self.storage_io.as_ref(),
                    x,
                    y,
                    z,
                    block_id,
                    events,
                );
                events.push(SimEvent::InventoryChanged);

                if block_key == "camp_beacon" {
                    self.spawn_companions_at([x, y, z]);
                }
            }
            SimCommand::Craft { recipe_key } => {
                let Some(recipe) = self
                    .registry
                    .recipes
                    .iter()
                    .find(|r| r.key == recipe_key)
                    .cloned()
                else {
                    events.push(SimEvent::Error {
                        message: format!("Unknown recipe: {recipe_key}"),
                    });
                    return;
                };
                for ing in &recipe.inputs {
                    if self.item_count(&ing.item) < ing.count {
                        events.push(SimEvent::Error {
                            message: format!("Missing ingredient: {}", ing.item),
                        });
                        return;
                    }
                }
                for ing in &recipe.inputs {
                    self.consume_item(&ing.item, ing.count);
                }
                self.add_item(&recipe.output.item, recipe.output.count);
                events.push(SimEvent::Crafted { recipe_key });
                events.push(SimEvent::InventoryChanged);
            }
            SimCommand::SetCompanionMode { mode } => {
                for comp in &mut self.companions {
                    comp.set_mode(&mode);
                }
            }
        }
    }

    fn spawn_companions_at(&mut self, beacon_pos: [i32; 3]) {
        while self.companions.len() < MAX_COMPANIONS {
            let id = (self.companions.len() + 1) as u32;
            let offset_x = if id == 1 { 1.5 } else { -1.5 };
            let brain = DeterministicGatherBrain::new(
                id,
                beacon_pos[0] as f32 + offset_x,
                beacon_pos[1] as f32 + 1.0,
                beacon_pos[2] as f32 + 0.5,
                beacon_pos,
            );
            self.companions.push(Box::new(brain));
        }
    }

    fn item_count(&self, item_key: &str) -> u16 {
        self.inventory
            .iter()
            .filter(|s| s.item_key == item_key)
            .map(|s| s.count)
            .sum()
    }

    fn add_item(&mut self, item_key: &str, count: u16) {
        if count == 0 {
            return;
        }
        if let Some(slot) = self.inventory.iter_mut().find(|s| s.item_key == item_key) {
            slot.count = slot.count.saturating_add(count);
        } else {
            self.inventory.push(InventorySlot {
                item_key: item_key.to_string(),
                count,
            });
        }
        self.sync_hotbar();
    }

    fn consume_item(&mut self, item_key: &str, count: u16) -> bool {
        if self.item_count(item_key) < count {
            return false;
        }
        if let Some(pos) = self.inventory.iter().position(|s| s.item_key == item_key) {
            self.inventory[pos].count -= count;
            if self.inventory[pos].count == 0 {
                self.inventory.remove(pos);
            }
        }
        self.sync_hotbar();
        true
    }

    fn sync_hotbar(&mut self) {
        for (i, slot) in self.hotbar.iter_mut().enumerate() {
            if let Some(inv) = self.inventory.get(i) {
                slot.item_key = Some(inv.item_key.clone());
                slot.count = inv.count;
            } else {
                slot.item_key = None;
                slot.count = 0;
            }
        }
    }
}

fn mark_dirty_with_neighbors(
    cpos: ChunkPos,
    lx: usize,
    ly: usize,
    lz: usize,
    dirty_chunks: &mut HashSet<ChunkPos>,
    events: &mut Vec<SimEvent>,
) {
    let mut mark = |p: ChunkPos| {
        if dirty_chunks.insert(p) {
            events.push(SimEvent::ChunkDirty { pos: p });
        }
    };
    mark(cpos);
    if lx == 0 {
        mark(ChunkPos::new(cpos.x - 1, cpos.y, cpos.z));
    } else if lx == 15 {
        mark(ChunkPos::new(cpos.x + 1, cpos.y, cpos.z));
    }
    if ly == 0 {
        mark(ChunkPos::new(cpos.x, cpos.y - 1, cpos.z));
    } else if ly == 15 {
        mark(ChunkPos::new(cpos.x, cpos.y + 1, cpos.z));
    }
    if lz == 0 {
        mark(ChunkPos::new(cpos.x, cpos.y, cpos.z - 1));
    } else if lz == 15 {
        mark(ChunkPos::new(cpos.x, cpos.y, cpos.z + 1));
    }
}

#[allow(clippy::too_many_arguments)]
fn set_voxel(
    chunks: &mut HashMap<ChunkPos, Arc<ChunkData>>,
    dirty_chunks: &mut HashSet<ChunkPos>,
    storage_io: Option<&StorageIo>,
    x: i32,
    y: i32,
    z: i32,
    block_id: u16,
    events: &mut Vec<SimEvent>,
) {
    let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
    let arc_chunk = chunks
        .entry(cpos)
        .or_insert_with(|| Arc::new(ChunkData::new(cpos)));
    let chunk_mut = Arc::make_mut(arc_chunk);
    chunk_mut.set(
        local.x as usize,
        local.y as usize,
        local.z as usize,
        block_id,
    );
    if let Some(storage) = storage_io {
        storage.request_save(cpos, chunk_mut.to_dense());
    }
    mark_dirty_with_neighbors(
        cpos,
        local.x as usize,
        local.y as usize,
        local.z as usize,
        dirty_chunks,
        events,
    );
}

#[allow(clippy::too_many_arguments)]
fn break_voxel(
    registry: &GameDataRegistry,
    chunks: &mut HashMap<ChunkPos, Arc<ChunkData>>,
    dirty_chunks: &mut HashSet<ChunkPos>,
    storage_io: Option<&StorageIo>,
    x: i32,
    y: i32,
    z: i32,
    events: &mut Vec<SimEvent>,
) -> Option<String> {
    let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
    let arc_chunk = chunks.get_mut(&cpos)?;
    let old_id = arc_chunk.get(local.x as usize, local.y as usize, local.z as usize);
    let air_id = registry.block_id("air").unwrap_or(0);
    if old_id == air_id {
        return None;
    }
    let drop_item = registry.block(old_id).and_then(|b| b.drop_item.clone());
    let chunk_mut = Arc::make_mut(arc_chunk);
    chunk_mut.set(local.x as usize, local.y as usize, local.z as usize, air_id);
    if let Some(storage) = storage_io {
        storage.request_save(cpos, chunk_mut.to_dense());
    }
    mark_dirty_with_neighbors(
        cpos,
        local.x as usize,
        local.y as usize,
        local.z as usize,
        dirty_chunks,
        events,
    );
    drop_item
}

struct SimWorldAccess<'a> {
    registry: &'a GameDataRegistry,
    chunks: &'a mut HashMap<ChunkPos, Arc<ChunkData>>,
    dirty_chunks: &'a mut HashSet<ChunkPos>,
    storage_io: Option<&'a StorageIo>,
    camp_stockpile: &'a mut Vec<InventorySlot>,
    events: &'a mut Vec<SimEvent>,
}

impl<'a> WorldAccess for SimWorldAccess<'a> {
    fn is_solid(&self, x: i32, y: i32, z: i32) -> bool {
        let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
        let Some(chunk) = self.chunks.get(&cpos) else {
            return false;
        };
        let id = chunk.get(local.x as usize, local.y as usize, local.z as usize);
        self.registry.block(id).is_some_and(|b| b.solid)
    }

    fn block_key(&self, x: i32, y: i32, z: i32) -> Option<&str> {
        let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
        let chunk = self.chunks.get(&cpos)?;
        let id = chunk.get(local.x as usize, local.y as usize, local.z as usize);
        self.registry.block(id).map(|b| b.key.as_str())
    }

    fn break_block_for_companion(&mut self, x: i32, y: i32, z: i32) -> Option<String> {
        break_voxel(
            self.registry,
            self.chunks,
            self.dirty_chunks,
            self.storage_io,
            x,
            y,
            z,
            self.events,
        )
    }

    fn deposit_to_camp(&mut self, item_key: String, count: u16) {
        if let Some(slot) = self
            .camp_stockpile
            .iter_mut()
            .find(|s| s.item_key == item_key)
        {
            slot.count = slot.count.saturating_add(count);
        } else {
            self.camp_stockpile.push(InventorySlot { item_key, count });
        }
    }
}
