use std::collections::{HashMap, HashSet};
use std::path::PathBuf;
use std::sync::Arc;
use std::time::Instant;

use crate::container::{
    BlockEntityTicker, ContainerId, ContainerManager, ContainerTransferError, DueBlockTick,
};
use crate::{
    aabb_intersects_voxel, chunk_needs_cross_light, compute_chunk_light_local,
    daylight_factor_for_time, effective_light_at, encode_face_normal_meta,
    extract_structure_from_voxels, is_leaf_block, is_log_block, preview::sample_column, read_voxel,
    recompute_world_lighting, run_random_ticks, sample_water_flow_dir, world_to_chunk_and_local,
    Aabb, ChunkData, ChunkPos, DimChunkPos, DimensionId, FallingBlockManager, FluidScheduler,
    GradientNoise, LeafDecayScheduler, TerrainGenerator, WorldVoxelPos, CHUNK_SIZE_I32,
    DAY_LENGTH_TICKS, DEFAULT_DAY_TIME_TICKS, FLUID_TICK_INTERVAL, LEAF_PERSISTENT_BIT,
    PLAYER_COLLIDER_HEIGHT, PLAYER_COLLIDER_WIDTH, RANDOM_TICK_SPEED,
};
use crate::{
    BeaconPosSnapshot, BlockBreakEvent, ClientPacket, CombatEvent, CompanionState,
    DialogueSnapshot, FallingBlockSnapshot, HotbarSlotSnapshot, InventorySlot, MiningSnapshot,
    PerfStatsSnapshot, ServerPacket, ServerTransport, SimCommand, WorldSnapshot, PROTOCOL_VERSION,
};
use voxel_schema::{
    BeaconSaveState, CompanionSaveState, DataFixer, GameDataRegistry, ItemStack, PlayerSaveState,
    ResourceId, StructureDef, WeatherKind, WorldMetaSave, WorldPresetDef,
    CURRENT_SAVE_SCHEMA_VERSION,
};

use crate::commands::{CommandDispatcher, CommandResult, ParsedCommand};
use crate::companion::{CompanionBrain, DeterministicGatherBrain, WorldAccess};
use crate::entities::{EntityManager, SplitMix64, WorldPhysicsView};
use crate::gen_pool::{GenPool, GenTask};
use crate::items::{DroppedItemManager, ITEM_PICKUP_DELAY_BREAK};
use crate::mining::{damage_item_stack, item_stack_damage, MiningState, MiningTickOutcome};
use crate::storage_io::{StorageIo, StorageResult};
use crate::survival::{
    SurvivalState, EXHAUSTION_ATTACK, EXHAUSTION_MINE_BLOCK, MAX_AIR_TICKS, MAX_HUNGER,
    MAX_SATURATION,
};
use crate::tickets::{chunk_priority, ChunkTicketManager, TicketKind};

const HOTBAR_SIZE: usize = 9;
const MAX_COMPANIONS: usize = 2;
const DEFAULT_PLAYER_RADIUS_XZ: i32 = 3;
const DEFAULT_PLAYER_RADIUS_Y: i32 = 2;
const DEFAULT_UNLOAD_GRACE_TICKS: u32 = 40;

fn player_ticket_chunk_pos(player_pos: [f32; 3]) -> ChunkPos {
    let mut c = voxel_to_chunk_pos(player_pos);
    // Keep surface ticket centered at cy >= 1 when near sea/ground level so radius_y = 2
    // spans cy = -1..=3 (y = -16..63), keeping full mountain peaks and water basins loaded.
    if c.y == 0 {
        c.y = 1;
    }
    c
}

#[derive(Default)]
struct DimensionWorld {
    chunks: HashMap<ChunkPos, Arc<ChunkData>>,
    dirty_storage: HashSet<ChunkPos>,
    dirty_light_urgent: HashSet<ChunkPos>,
    dirty_light_bg: HashSet<ChunkPos>,
    fluid_scheduler: FluidScheduler,
    leaf_decay: LeafDecayScheduler,
    beacons: HashMap<[i32; 3], u64>,
}

pub struct IntegratedServer {
    pub seed: u64,
    pub registry: Arc<GameDataRegistry>,
    data_dir: Option<PathBuf>,
    active_preset: Option<Arc<WorldPresetDef>>,
    runtime_structures: HashMap<String, StructureDef>,
    transport: Box<dyn ServerTransport>,
    active_dimension: DimensionId,
    dimensions: HashMap<DimensionId, DimensionWorld>,
    tickets: ChunkTicketManager,
    player_ticket_id: u64,
    pending_gen: HashSet<DimChunkPos>,
    gen_pool: GenPool,
    storage_io: Option<StorageIo>,
    meta_load_error: Option<String>,
    pub player_pos: [f32; 3],
    pub spawn_pos: [f32; 3],
    pub player_hp: f32,
    pub player_max_hp: f32,
    pub selected_hotbar: usize,
    inventory: Vec<ItemStack>,
    camp_stockpile: Vec<ItemStack>,
    companions: Vec<Box<dyn CompanionBrain>>,
    pub entities: EntityManager,
    pub dropped_items: DroppedItemManager,
    pub falling_blocks: FallingBlockManager,
    pub mining: MiningState,
    pub survival: SurvivalState,
    pub keep_inventory: bool,
    pub day_time_ticks: u64,
    pub day_count: u64,
    pub weather: WeatherKind,
    pub weather_remaining_ticks: u64,
    pub do_weather_cycle: bool,
    pub rain_strength: f32,
    pub thunder_strength: f32,
    lightning_cooldown_ticks: u32,
    pub lightning_flash: f32,
    pub lightning_pos: Option<[f32; 3]>,
    random_tick_rng: SplitMix64,
    pub containers: ContainerManager,
    pub block_ticker: BlockEntityTicker,
    recent_combat_events: Vec<CombatEvent>,
    recent_break_events: Vec<BlockBreakEvent>,
    recent_pickup_count: u16,
    pending_player_knockback: Option<[f32; 3]>,
    active_dialogue: Option<DialogueSnapshot>,
    tick_count: u64,
    last_tick_ms: f32,
    snapshot_dirty: bool,
}

impl IntegratedServer {
    pub fn new(
        seed: u64,
        registry: Arc<GameDataRegistry>,
        transport: Box<dyn ServerTransport>,
    ) -> Self {
        Self::create(seed, registry, None, None, None, transport)
    }

    pub fn new_with_storage(
        seed: u64,
        registry: Arc<GameDataRegistry>,
        save_dir: PathBuf,
        transport: Box<dyn ServerTransport>,
    ) -> Self {
        Self::create(seed, registry, None, None, Some(save_dir), transport)
    }

    pub fn new_with_preset(
        seed: u64,
        registry: Arc<GameDataRegistry>,
        data_dir: Option<PathBuf>,
        preset_key: Option<String>,
        save_dir: Option<PathBuf>,
        transport: Box<dyn ServerTransport>,
    ) -> Self {
        Self::create(seed, registry, data_dir, preset_key, save_dir, transport)
    }

    fn create(
        seed: u64,
        registry: Arc<GameDataRegistry>,
        data_dir: Option<PathBuf>,
        preset_key: Option<String>,
        save_dir: Option<PathBuf>,
        transport: Box<dyn ServerTransport>,
    ) -> Self {
        let workers = std::thread::available_parallelism()
            .map(|n| n.get().clamp(2, 4))
            .unwrap_or(2);
        let mut meta_load_error = None;
        let loaded_meta = match save_dir.as_ref() {
            Some(dir) => match DataFixer::load_world_meta(dir) {
                Ok(meta) => meta,
                Err(e) => {
                    let msg = format!("Failed to load world_meta.json: {e}");
                    transport.send(ServerPacket::Error {
                        message: msg.clone(),
                    });
                    meta_load_error = Some(msg);
                    None
                }
            },
            None => None,
        };
        let effective_preset_key = match &loaded_meta {
            Some(meta) => preset_key.or_else(|| meta.map_preset.clone()),
            None => preset_key,
        };
        let active_preset = effective_preset_key
            .as_deref()
            .and_then(|k| registry.map_by_id(k))
            .map(|p| Arc::new(p.clone()));
        let effective_seed = match (&loaded_meta, &active_preset) {
            (Some(meta), _) => meta.seed,
            (None, Some(preset)) => preset.seed,
            (None, None) => seed,
        };

        let gen_pool =
            GenPool::new_with_preset(Arc::clone(&registry), active_preset.clone(), workers);
        let storage_io = save_dir.map(|dir| StorageIo::new(dir, Arc::clone(&registry)));

        let mut active_dimension = DimensionId::overworld();
        let mut player_pos = if let Some(ref preset) = active_preset {
            let height_noise = GradientNoise::new(effective_seed);
            let biome_noise =
                GradientNoise::new(effective_seed.wrapping_add(crate::BIOME_NOISE_SEED_OFFSET));
            let col = sample_column(
                preset.spawn[0],
                preset.spawn[2],
                &registry,
                Some(preset.as_ref()),
                &height_noise,
                &biome_noise,
            );
            [
                preset.spawn[0] as f32 + 0.5,
                col.height as f32 + 1.0,
                preset.spawn[2] as f32 + 0.5,
            ]
        } else {
            [0.0f32, 20.0, 0.0]
        };
        let mut selected_hotbar = 0usize;
        let mut inventory = Vec::new();
        let mut camp_stockpile = Vec::new();
        let mut tickets = ChunkTicketManager::new(DEFAULT_UNLOAD_GRACE_TICKS);
        let mut tick_count = 0u64;
        let mut companions: Vec<Box<dyn CompanionBrain>> = Vec::new();
        let mut dimensions: HashMap<DimensionId, DimensionWorld> = HashMap::new();

        let player_max_hp = registry
            .entity_by_id("player")
            .map(|d| d.max_hp)
            .filter(|&hp| hp > 0.0)
            .unwrap_or(20.0);
        let mut player_hp = player_max_hp;
        let mut entities = EntityManager::new(effective_seed);
        let mut dropped_items = DroppedItemManager::new(effective_seed);
        let mut survival = SurvivalState::new(player_pos);
        let mut keep_inventory = false;
        let mut day_time_ticks = DEFAULT_DAY_TIME_TICKS;
        let wcfg = &registry.visual_profile.weather;
        let mut weather = if wcfg.enabled {
            wcfg.default_weather
        } else {
            WeatherKind::Clear
        };
        let mut do_weather_cycle = wcfg.enabled && wcfg.auto_cycle_enabled;
        let mut weather_remaining_ticks = match weather {
            WeatherKind::Clear => u64::from(wcfg.clear_duration_sec.max(10)) * 20,
            WeatherKind::Rain | WeatherKind::Thunder => {
                u64::from(wcfg.rain_duration_sec.max(10)) * 20
            }
        };
        let spawn_pos = player_pos;

        if let Some(meta) = loaded_meta {
            if let Some(hp) = meta.player.hp {
                if hp > player_max_hp && hp <= 100.0 && player_max_hp <= 25.0 {
                    // Legacy 100-HP save migration onto native 20-HP scale.
                    player_hp = ((hp / 100.0) * player_max_hp).clamp(1.0, player_max_hp);
                } else {
                    player_hp = hp.clamp(1.0, player_max_hp);
                }
            }
            survival.hunger = meta.player.hunger.min(MAX_HUNGER);
            survival.saturation = meta.player.saturation.clamp(0.0, survival.hunger as f32);
            survival.exhaustion = meta.player.exhaustion.clamp(0.0, 40.0);
            survival.air_ticks = meta.player.air_ticks.clamp(0, MAX_AIR_TICKS);
            survival.set_game_mode(meta.player.game_mode);
            entities.load_from_save(&registry, &meta.entities);
            dropped_items.load_from_save(&meta.dropped_items);
            keep_inventory = meta.keep_inventory;
            day_time_ticks = meta.day_time_ticks % DAY_LENGTH_TICKS;
            if let Some(parsed_w) = WeatherKind::parse_loose(&meta.weather) {
                weather = parsed_w;
            }
            if meta.weather_remaining_ticks > 0 {
                weather_remaining_ticks = meta.weather_remaining_ticks;
            }
            do_weather_cycle = meta.do_weather_cycle;
            active_dimension = DimensionId(meta.player.dimension.clone());
            player_pos = meta.player.position;
            survival.reset_motion_anchor(player_pos);
            selected_hotbar = meta.player.selected_hotbar.min(HOTBAR_SIZE - 1);
            inventory = meta.player.inventory;
            camp_stockpile = meta.camp_stockpile;
            tick_count = meta.tick_count;
            for b in meta.beacons {
                let bdim = DimensionId(b.dimension);
                let (cpos, _) =
                    world_to_chunk_and_local(WorldVoxelPos::new(b.pos[0], b.pos[1], b.pos[2]));
                let ticket_id = tickets.add_ticket(
                    TicketKind::CampBeacon,
                    DimChunkPos::new(bdim.clone(), cpos),
                    1,
                    1,
                );
                dimensions
                    .entry(bdim)
                    .or_default()
                    .beacons
                    .insert(b.pos, ticket_id);
            }
            for c in meta.companions {
                let mut brain = DeterministicGatherBrain::new(
                    c.id,
                    c.position[0],
                    c.position[1],
                    c.position[2],
                    c.home_beacon,
                );
                brain.set_mode(&c.mode);
                if let Some(st) = c.carried {
                    brain.carried_item = Some(st.item.short_key().to_string());
                    brain.carried_count = st.count;
                }
                companions.push(Box::new(brain));
            }
        } else {
            add_item_stack(&mut inventory, "camp_beacon", 1);
            add_item_stack(&mut inventory, "planks", 16);
            add_item_stack(&mut inventory, "cobblestone", 16);
            add_item_stack(&mut inventory, "apple", 4);
        }

        dimensions.entry(active_dimension.clone()).or_default();

        let pchunk = player_ticket_chunk_pos(player_pos);
        let player_ticket_id = tickets.add_ticket(
            TicketKind::Player,
            DimChunkPos::new(active_dimension.clone(), pchunk),
            DEFAULT_PLAYER_RADIUS_XZ,
            DEFAULT_PLAYER_RADIUS_Y,
        );

        let init_rain = if matches!(weather, WeatherKind::Rain | WeatherKind::Thunder) {
            1.0
        } else {
            0.0
        };
        let init_thunder = if matches!(weather, WeatherKind::Thunder) {
            1.0
        } else {
            0.0
        };

        let mut srv = Self {
            seed: effective_seed,
            registry,
            data_dir,
            active_preset,
            runtime_structures: HashMap::new(),
            transport,
            active_dimension,
            dimensions,
            tickets,
            player_ticket_id,
            pending_gen: HashSet::new(),
            gen_pool,
            storage_io,
            meta_load_error,
            player_pos,
            spawn_pos,
            player_hp,
            player_max_hp,
            selected_hotbar,
            inventory,
            camp_stockpile,
            companions,
            entities,
            dropped_items,
            falling_blocks: FallingBlockManager::default(),
            mining: MiningState::default(),
            survival,
            keep_inventory,
            day_time_ticks,
            day_count: tick_count / DAY_LENGTH_TICKS,
            weather,
            weather_remaining_ticks,
            do_weather_cycle,
            rain_strength: init_rain,
            thunder_strength: init_thunder,
            lightning_cooldown_ticks: 160,
            lightning_flash: 0.0,
            lightning_pos: None,
            random_tick_rng: SplitMix64::new(effective_seed ^ 0x94d0_49bb_1331_11eb),
            recent_combat_events: Vec::new(),
            recent_break_events: Vec::new(),
            recent_pickup_count: 0,
            pending_player_knockback: None,
            active_dialogue: None,
            tick_count,
            last_tick_ms: 0.0,
            snapshot_dirty: true,
            containers: ContainerManager::new(),
            block_ticker: BlockEntityTicker::new(),
        };

        srv.reconcile_tickets();
        srv
    }

    pub fn active_dimension(&self) -> &DimensionId {
        &self.active_dimension
    }

    pub fn drain_due_block_ticks(&mut self) -> Vec<DueBlockTick> {
        self.block_ticker.collect_due_ticks(self.tick_count)
    }

    fn default_container_layout(layout_id: &str) -> voxel_schema::ContainerLayoutDef {
        voxel_schema::ContainerLayoutDef {
            id: layout_id.to_string(),
            title: layout_id.to_string(),
            rows: 3,
            cols: 9,
            slots: Vec::new(),
        }
    }

    pub fn open_container_at(
        &mut self,
        pos: WorldVoxelPos,
        layout_id: &str,
    ) -> Result<serde_json::Value, String> {
        let id = ContainerId {
            dim: self.active_dimension.clone(),
            pos,
        };
        let layout = Self::default_container_layout(layout_id);
        self.containers.open_or_create(id.clone(), &layout);
        Ok(self.containers.snapshot_json(&id, &layout))
    }

    pub fn container_put_item(
        &mut self,
        pos: WorldVoxelPos,
        slot: usize,
        stack: ItemStack,
        layout: &voxel_schema::ContainerLayoutDef,
    ) -> Result<Option<ItemStack>, ContainerTransferError> {
        let id = ContainerId {
            dim: self.active_dimension.clone(),
            pos,
        };
        self.containers
            .put_item(&id, slot, stack, layout, &self.registry)
    }

    pub fn container_move_slot(
        &mut self,
        pos: WorldVoxelPos,
        from_slot: usize,
        to_slot: usize,
        count: u16,
        layout: &voxel_schema::ContainerLayoutDef,
    ) -> Result<(), ContainerTransferError> {
        let id = ContainerId {
            dim: self.active_dimension.clone(),
            pos,
        };
        self.containers
            .move_slot(&id, from_slot, to_slot, count, layout, &self.registry)
    }

    pub fn container_snapshot_json(&self, pos: WorldVoxelPos) -> Option<serde_json::Value> {
        let id = ContainerId {
            dim: self.active_dimension.clone(),
            pos,
        };
        let instance = self.containers.get(&id)?;
        let layout = Self::default_container_layout(&instance.layout_id);
        Some(self.containers.snapshot_json(&id, &layout))
    }

    pub fn set_unload_grace_ticks(&mut self, ticks: u32) {
        self.tickets.set_unload_grace_ticks(ticks);
    }

    pub fn loaded_chunk_count(&self) -> usize {
        self.dimensions.values().map(|d| d.chunks.len()).sum()
    }

    pub fn get_chunk(&self, pos: &DimChunkPos) -> Option<&ChunkData> {
        self.dimensions
            .get(&pos.dim)
            .and_then(|d| d.chunks.get(&pos.pos))
            .map(|c| c.as_ref())
    }

    pub fn read_block_at(&self, pos: WorldVoxelPos) -> u16 {
        let (cpos, local) = world_to_chunk_and_local(pos);
        self.dimensions
            .get(&self.active_dimension)
            .and_then(|dw| dw.chunks.get(&cpos))
            .map(|chunk| chunk.get(local.x as usize, local.y as usize, local.z as usize))
            .unwrap_or(0)
    }

    pub fn state_meta_at(&self, pos: WorldVoxelPos) -> Option<u16> {
        let (cpos, local) = world_to_chunk_and_local(pos);
        let idx =
            ChunkData::voxel_index(local.x as usize, local.y as usize, local.z as usize) as u16;
        self.dimensions
            .get(&self.active_dimension)
            .and_then(|dw| dw.chunks.get(&cpos))
            .and_then(|chunk| chunk.state_meta(idx))
    }

    pub fn effective_light_at(&self, pos: WorldVoxelPos) -> u8 {
        let daylight = daylight_factor_for_time(self.day_time_ticks);
        self.dimensions
            .get(&self.active_dimension)
            .map(|dw| effective_light_at(&dw.chunks, pos, daylight))
            .unwrap_or(((15.0 * daylight).round() as u8).min(15))
    }

    pub fn run_random_ticks_for_test(&mut self, ticks_per_chunk: usize) {
        let dim = self.active_dimension.clone();
        let pchunk = voxel_to_chunk_pos(self.player_pos);
        let daylight = daylight_factor_for_time(self.day_time_ticks);
        let res = {
            let dw = self.dimensions.entry(dim.clone()).or_default();
            run_random_ticks(
                &mut dw.chunks,
                &mut dw.dirty_storage,
                pchunk,
                daylight,
                &mut self.random_tick_rng,
                &self.registry,
                ticks_per_chunk,
            )
        };
        for (pos, bid) in res.changes {
            let (cpos, local) = world_to_chunk_and_local(pos);
            if let Some(dw) = self.dimensions.get_mut(&dim) {
                dw.dirty_light_urgent.insert(cpos);
                dw.fluid_scheduler.enqueue_around(pos);
            }
            self.transport.send(ServerPacket::BlockDelta {
                pos: DimChunkPos::new(dim.clone(), cpos),
                local,
                block_id: bid,
            });
            self.snapshot_dirty = true;
        }
        for (drop_pos, item_key) in res.drops {
            if let Ok(rid) = ResourceId::parse(&item_key) {
                self.dropped_items.spawn_drop(
                    dim.clone(),
                    drop_pos,
                    ItemStack::new(rid, 1),
                    ITEM_PICKUP_DELAY_BREAK,
                );
                self.snapshot_dirty = true;
            }
        }
        self.flush_dirty_lighting();
    }

    pub fn apply_voxel_edits(&mut self, ops: &[(WorldVoxelPos, u16)]) -> Vec<crate::VoxelEditOp> {
        let dim = self.active_dimension.clone();
        let mut applied = Vec::new();
        {
            let dw = self.dimensions.entry(dim.clone()).or_default();
            for &(pos, new_block) in ops {
                let (cpos, local) = world_to_chunk_and_local(pos);
                let arc_chunk = dw
                    .chunks
                    .entry(cpos)
                    .or_insert_with(|| Arc::new(ChunkData::new(cpos)));
                let old_block = arc_chunk.get(local.x as usize, local.y as usize, local.z as usize);
                if old_block == new_block {
                    continue;
                }
                let chunk_mut = Arc::make_mut(arc_chunk);
                let idx =
                    ChunkData::voxel_index(local.x as usize, local.y as usize, local.z as usize)
                        as u16;
                chunk_mut.set(
                    local.x as usize,
                    local.y as usize,
                    local.z as usize,
                    new_block,
                );
                chunk_mut.clear_state_meta(idx);
                dw.dirty_storage.insert(cpos);
                dw.dirty_light_urgent.insert(cpos);
                dw.fluid_scheduler.enqueue_around(pos);
                self.transport.send(ServerPacket::BlockDelta {
                    pos: DimChunkPos::new(dim.clone(), cpos),
                    local,
                    block_id: new_block,
                });
                applied.push(crate::VoxelEditOp {
                    pos,
                    old_block,
                    new_block,
                });
            }
        }
        applied
    }

    fn on_voxel_mutated(
        &mut self,
        dim: &DimensionId,
        pos: WorldVoxelPos,
        check_self_gravity: bool,
    ) {
        let (cpos, _) = world_to_chunk_and_local(pos);
        let mut removed_sand = Vec::new();
        if let Some(dw) = self.dimensions.get_mut(dim) {
            dw.dirty_light_urgent.insert(cpos);
            dw.fluid_scheduler.enqueue_around(pos);
            if !read_voxel(&dw.chunks, pos).is_some_and(|id| is_log_block(id, &self.registry)) {
                dw.leaf_decay.enqueue_around_broken_block(
                    pos,
                    &dw.chunks,
                    &self.registry,
                    &mut self.random_tick_rng,
                );
            }
            if check_self_gravity {
                removed_sand.extend(self.falling_blocks.trigger_column(
                    dim,
                    pos,
                    &mut dw.chunks,
                    &mut dw.dirty_storage,
                    &self.registry,
                ));
            }
            removed_sand.extend(self.falling_blocks.trigger_column(
                dim,
                WorldVoxelPos::new(pos.x, pos.y + 1, pos.z),
                &mut dw.chunks,
                &mut dw.dirty_storage,
                &self.registry,
            ));
            for &(spos, _) in &removed_sand {
                let (sc, _) = world_to_chunk_and_local(spos);
                dw.dirty_light_urgent.insert(sc);
                dw.fluid_scheduler.enqueue_around(spos);
            }
        }
        for (spos, bid) in removed_sand {
            let (sc, sl) = world_to_chunk_and_local(spos);
            self.transport.send(ServerPacket::BlockDelta {
                pos: DimChunkPos::new(dim.clone(), sc),
                local: sl,
                block_id: bid,
            });
            self.snapshot_dirty = true;
        }
    }

    fn flush_dirty_lighting(&mut self) {
        let dim = self.active_dimension.clone();
        let pchunk = voxel_to_chunk_pos(self.player_pos);
        let Some(dw) = self.dimensions.get_mut(&dim) else {
            return;
        };
        if dw.dirty_light_urgent.is_empty() && dw.dirty_light_bg.is_empty() {
            return;
        }
        let mut batch: Vec<ChunkPos> = dw.dirty_light_urgent.drain().collect();
        if batch.is_empty() && !dw.dirty_light_bg.is_empty() && self.tick_count.is_multiple_of(8) {
            if let Some(cp) = dw.dirty_light_bg.iter().copied().min_by_key(|cp| {
                let dx = cp.x - pchunk.x;
                let dy = cp.y - pchunk.y;
                let dz = cp.z - pchunk.z;
                dx * dx + dy * dy + dz * dz
            }) {
                dw.dirty_light_bg.remove(&cp);
                batch.push(cp);
            }
        }
        if batch.is_empty() {
            return;
        }
        let changed = recompute_world_lighting(&mut dw.chunks, &batch, &self.registry);
        for cp in changed {
            if let Some(light) = dw.chunks.get(&cp).and_then(|c| c.light()) {
                self.transport.send(ServerPacket::ChunkLightUpdated {
                    pos: DimChunkPos::new(dim.clone(), cp),
                    light: Arc::new(light.clone()),
                });
            }
        }
    }

    pub fn reload_registry(&mut self, new_registry: Arc<GameDataRegistry>) {
        self.registry = new_registry;
        self.snapshot_dirty = true;
    }

    pub fn build_world_meta_for_test(&self) -> WorldMetaSave {
        self.build_world_meta()
    }

    pub fn insert_chunk_for_test(&mut self, pos: DimChunkPos, mut chunk: ChunkData) {
        if chunk.light().is_none() {
            compute_chunk_light_local(&mut chunk, &self.registry);
        }
        let arc_chunk = Arc::new(chunk);
        self.pending_gen.remove(&pos);
        let dw = self.dimensions.entry(pos.dim.clone()).or_default();
        dw.chunks.insert(pos.pos, Arc::clone(&arc_chunk));
        dw.dirty_light_urgent.insert(pos.pos);
        self.transport.send(ServerPacket::ChunkLoaded {
            pos,
            chunk: arc_chunk,
        });
    }

    pub fn surface_height_at(&mut self, wx: i32, wz: i32) -> i32 {
        let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(wx, 0, wz));
        let dim = self.active_dimension.clone();
        let dim_world = self.dimensions.entry(dim.clone()).or_default();

        for cy in (-1..=3).rev() {
            let pos = ChunkPos::new(cpos.x, cy, cpos.z);
            let mut newly_created = false;
            let chunk = dim_world
                .chunks
                .entry(pos)
                .or_insert_with(|| {
                    newly_created = true;
                    let mut c = TerrainGenerator::generate_chunk_with_preset(
                        self.seed,
                        pos,
                        &self.registry,
                        self.active_preset.as_deref(),
                    );
                    compute_chunk_light_local(&mut c, &self.registry);
                    Arc::new(c)
                })
                .clone();
            if newly_created {
                if chunk_needs_cross_light(&dim_world.chunks, pos) {
                    dim_world.dirty_light_bg.insert(pos);
                }
                self.transport.send(ServerPacket::ChunkLoaded {
                    pos: DimChunkPos::new(dim.clone(), pos),
                    chunk: Arc::clone(&chunk),
                });
            }
            for ly in (0..CHUNK_SIZE_I32).rev() {
                let id = chunk.get(local.x as usize, ly as usize, local.z as usize);
                if self.registry.block(id).is_some_and(|b| b.solid) {
                    return cy * CHUNK_SIZE_I32 + ly + 1;
                }
            }
        }
        20
    }

    pub fn flush_all_dirty_to_storage(&mut self) {
        let Some(storage) = &self.storage_io else {
            return;
        };
        for (dim, dw) in &mut self.dimensions {
            let mut batch = Vec::new();
            for &cpos in &dw.dirty_storage {
                if let Some(chunk) = dw.chunks.get(&cpos) {
                    batch.push((cpos, chunk.to_dense()));
                }
            }
            dw.dirty_storage.clear();
            if !batch.is_empty() {
                storage.request_save_batch(dim.clone(), batch);
            }
        }
        if self.meta_load_error.is_none() {
            storage.request_save_meta(self.build_world_meta());
        }
    }

    pub fn execute_command_direct(&mut self, line: &str) -> CommandResult {
        match CommandDispatcher::parse(line, &self.registry) {
            Ok(parsed) => self.apply_parsed_command(parsed),
            Err(msg) => CommandResult::err(msg),
        }
    }

    pub fn tick(&mut self, dt: f32) {
        let start = Instant::now();
        let clamped_dt = dt.clamp(0.0, 0.1);
        self.tick_count = self.tick_count.wrapping_add(1);
        let next_day_ticks = self.day_time_ticks + 1;
        if next_day_ticks >= DAY_LENGTH_TICKS {
            self.day_count = self.day_count.wrapping_add(1);
        }
        self.day_time_ticks = next_day_ticks % DAY_LENGTH_TICKS;
        self.tick_weather();
        if self.tick_count.is_multiple_of(20) {
            self.snapshot_dirty = true;
        }
        self.recent_combat_events.clear();
        self.recent_break_events.clear();
        self.recent_pickup_count = 0;
        self.pending_player_knockback = None;

        // 1. Drain inbound client packets
        let mut inbound = Vec::new();
        while let Some(pkt) = self.transport.try_recv() {
            inbound.push(pkt);
        }
        for pkt in inbound {
            match pkt {
                ClientPacket::Handshake { .. } => {
                    self.transport.send(ServerPacket::HandshakeAck {
                        protocol_version: PROTOCOL_VERSION,
                        default_dimension: self.active_dimension.clone(),
                    });
                    self.snapshot_dirty = true;
                }
                ClientPacket::RequestSave => {
                    self.flush_all_dirty_to_storage();
                }
                ClientPacket::Command(cmd) => {
                    self.handle_sim_command(cmd);
                }
            }
        }

        // 2. Drain async Region storage results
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
                        let mut chunk = ChunkData::from_dense(pos.pos, &voxels);
                        compute_chunk_light_local(&mut chunk, &self.registry);
                        let arc_chunk = Arc::new(chunk);
                        let dw = self.dimensions.entry(pos.dim.clone()).or_default();
                        dw.chunks.insert(pos.pos, Arc::clone(&arc_chunk));
                        if chunk_needs_cross_light(&dw.chunks, pos.pos) {
                            dw.dirty_light_bg.insert(pos.pos);
                        }
                        self.transport.send(ServerPacket::ChunkLoaded {
                            pos,
                            chunk: arc_chunk,
                        });
                        self.snapshot_dirty = true;
                    }
                    StorageResult::Loaded { pos, voxels: None } => {
                        let prio = chunk_priority(voxel_to_chunk_pos(self.player_pos), pos.pos);
                        self.gen_pool.submit(GenTask {
                            pos,
                            seed: self.seed,
                            priority: prio,
                        });
                    }
                    StorageResult::Saved { .. } | StorageResult::MetaSaved => {}
                    StorageResult::Error { pos, message } => {
                        if let Some(p) = pos {
                            self.pending_gen.remove(&p);
                        }
                        self.transport.send(ServerPacket::Error { message });
                    }
                }
            }
        }

        // 3. Drain terrain generation worker results
        while let Some(res) = self.gen_pool.try_recv() {
            self.pending_gen.remove(&res.pos);
            let dw = self.dimensions.entry(res.pos.dim.clone()).or_default();
            if let std::collections::hash_map::Entry::Vacant(e) = dw.chunks.entry(res.pos.pos) {
                let arc_chunk = Arc::new(res.chunk);
                e.insert(Arc::clone(&arc_chunk));
                if chunk_needs_cross_light(&dw.chunks, res.pos.pos) {
                    dw.dirty_light_bg.insert(res.pos.pos);
                }
                self.transport.send(ServerPacket::ChunkLoaded {
                    pos: res.pos,
                    chunk: arc_chunk,
                });
                self.snapshot_dirty = true;
            }
        }

        // 4. Reconcile ChunkTicketManager (load missing, unload expired)
        self.reconcile_tickets();

        // 5. Tick companions in active dimension
        if !self.companions.is_empty() {
            let dim = self.active_dimension.clone();
            let dw = self.dimensions.entry(dim.clone()).or_default();
            let mut deltas = Vec::new();
            let mut access = ServerWorldAccess {
                registry: &self.registry,
                dim: &dim,
                dw,
                camp_stockpile: &mut self.camp_stockpile,
                deltas: &mut deltas,
            };
            for comp in &mut self.companions {
                comp.tick(&mut access, clamped_dt);
            }
            for pkt in deltas {
                self.transport.send(pkt);
            }
            self.snapshot_dirty = true;
        }

        // 5b. Tick authoritative hold-to-mine progress
        {
            if self.survival.is_creative() && self.mining.active {
                let dim = self.mining.dimension.clone();
                let [tx, ty, tz] = self.mining.target;
                self.break_block_in_dim(dim, tx, ty, tz, false);
                self.mining.stop();
                self.snapshot_dirty = true;
            } else {
                let target_block = if self.mining.active {
                    let [tx, ty, tz] = self.mining.target;
                    self.dimensions
                        .get(&self.mining.dimension)
                        .and_then(|dw| {
                            let (cpos, lpos) =
                                world_to_chunk_and_local(WorldVoxelPos::new(tx, ty, tz));
                            dw.chunks
                                .get(&cpos)
                                .map(|c| c.get(lpos.x as usize, lpos.y as usize, lpos.z as usize))
                        })
                        .and_then(|bid| self.registry.block(bid))
                        .cloned()
                } else {
                    None
                };
                let held_item = self
                    .inventory
                    .get(self.selected_hotbar)
                    .and_then(|st| self.registry.item_by_id(st.item.as_str()))
                    .cloned();
                match self.mining.tick(target_block.as_ref(), held_item.as_ref()) {
                    MiningTickOutcome::Idle => {}
                    MiningTickOutcome::Changed => {
                        self.snapshot_dirty = true;
                    }
                    MiningTickOutcome::Completed {
                        dimension,
                        target: [tx, ty, tz],
                        can_harvest,
                        durability_cost,
                    } => {
                        self.break_block_in_dim(dimension, tx, ty, tz, can_harvest);
                        self.survival.add_exhaustion(EXHAUSTION_MINE_BLOCK);
                        if durability_cost > 0 {
                            self.damage_selected_tool(durability_cost);
                        }
                        self.snapshot_dirty = true;
                    }
                }
            }
        }

        // 5c. Tick flowing water (every 5 ticks), falling sand, and random ticks
        {
            let dim = self.active_dimension.clone();
            if self.tick_count.is_multiple_of(FLUID_TICK_INTERVAL) {
                let fluid_changes = {
                    let dw = self.dimensions.entry(dim.clone()).or_default();
                    dw.fluid_scheduler
                        .tick(&mut dw.chunks, &mut dw.dirty_storage, &self.registry)
                };
                for ch in fluid_changes {
                    let (cpos, local) = world_to_chunk_and_local(ch.pos);
                    if ch.block_changed {
                        if let Some(dw) = self.dimensions.get_mut(&dim) {
                            dw.dirty_light_urgent.insert(cpos);
                        }
                        self.transport.send(ServerPacket::BlockDelta {
                            pos: DimChunkPos::new(dim.clone(), cpos),
                            local,
                            block_id: ch.block_id,
                        });
                    }
                    self.transport.send(ServerPacket::BlockMetaUpdated {
                        pos: DimChunkPos::new(dim.clone(), cpos),
                        local,
                        meta: ch.meta,
                    });
                    self.snapshot_dirty = true;
                }
            }

            let fall_res = {
                let dw = self.dimensions.entry(dim.clone()).or_default();
                self.falling_blocks.tick(
                    clamped_dt,
                    &dim,
                    &mut dw.chunks,
                    &mut dw.dirty_storage,
                    &self.registry,
                )
            };
            if fall_res.changed {
                self.snapshot_dirty = true;
            }
            for (pos, bid) in fall_res.placed {
                let (cpos, local) = world_to_chunk_and_local(pos);
                if let Some(dw) = self.dimensions.get_mut(&dim) {
                    dw.dirty_light_urgent.insert(cpos);
                    dw.fluid_scheduler.enqueue_around(pos);
                }
                self.transport.send(ServerPacket::BlockDelta {
                    pos: DimChunkPos::new(dim.clone(), cpos),
                    local,
                    block_id: bid,
                });
                self.snapshot_dirty = true;
            }
            for (drop_pos, item_key) in fall_res.dropped {
                if let Ok(rid) = ResourceId::parse(&item_key) {
                    self.dropped_items.spawn_drop(
                        dim.clone(),
                        drop_pos,
                        ItemStack::new(rid, 1),
                        ITEM_PICKUP_DELAY_BREAK,
                    );
                    self.snapshot_dirty = true;
                }
            }

            let leaf_res = {
                let dw = self.dimensions.entry(dim.clone()).or_default();
                dw.leaf_decay.tick(
                    &mut dw.chunks,
                    &mut dw.dirty_storage,
                    &mut self.random_tick_rng,
                    &self.registry,
                )
            };
            for (pos, bid) in leaf_res.changes {
                let (cpos, local) = world_to_chunk_and_local(pos);
                if let Some(dw) = self.dimensions.get_mut(&dim) {
                    dw.dirty_light_urgent.insert(cpos);
                    dw.fluid_scheduler.enqueue_around(pos);
                }
                self.transport.send(ServerPacket::BlockDelta {
                    pos: DimChunkPos::new(dim.clone(), cpos),
                    local,
                    block_id: bid,
                });
                self.snapshot_dirty = true;
            }
            for (drop_pos, item_key) in leaf_res.drops {
                if let Ok(rid) = ResourceId::parse(&item_key) {
                    self.dropped_items.spawn_drop(
                        dim.clone(),
                        drop_pos,
                        ItemStack::new(rid, 1),
                        ITEM_PICKUP_DELAY_BREAK,
                    );
                    self.snapshot_dirty = true;
                }
            }

            let pchunk = voxel_to_chunk_pos(self.player_pos);
            let daylight = daylight_factor_for_time(self.day_time_ticks);
            let rt_res = {
                let dw = self.dimensions.entry(dim.clone()).or_default();
                run_random_ticks(
                    &mut dw.chunks,
                    &mut dw.dirty_storage,
                    pchunk,
                    daylight,
                    &mut self.random_tick_rng,
                    &self.registry,
                    RANDOM_TICK_SPEED,
                )
            };
            for (pos, bid) in rt_res.changes {
                let (cpos, local) = world_to_chunk_and_local(pos);
                if let Some(dw) = self.dimensions.get_mut(&dim) {
                    dw.dirty_light_urgent.insert(cpos);
                    dw.fluid_scheduler.enqueue_around(pos);
                }
                self.transport.send(ServerPacket::BlockDelta {
                    pos: DimChunkPos::new(dim.clone(), cpos),
                    local,
                    block_id: bid,
                });
                self.snapshot_dirty = true;
            }
            for (drop_pos, item_key) in rt_res.drops {
                if let Ok(rid) = ResourceId::parse(&item_key) {
                    self.dropped_items.spawn_drop(
                        dim.clone(),
                        drop_pos,
                        ItemStack::new(rid, 1),
                        ITEM_PICKUP_DELAY_BREAK,
                    );
                    self.snapshot_dirty = true;
                }
            }
        }

        // 5d. Flush cross-chunk 0..15 sky & block lighting updates
        self.flush_dirty_lighting();

        // 6. Tick EntityManager (AI, physics, dual-track spawning, combat)
        {
            let dim = self.active_dimension.clone();
            let dw_opt = self.dimensions.get(&dim);
            let registry = &self.registry;
            let seed = self.seed;
            let daylight = daylight_factor_for_time(self.day_time_ticks);
            let is_solid = |x: i32, y: i32, z: i32| -> bool {
                let Some(dw) = dw_opt else {
                    return false;
                };
                let (cpos, lpos) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
                let Some(chunk) = dw.chunks.get(&cpos) else {
                    return false;
                };
                let bid = chunk.get(lpos.x as usize, lpos.y as usize, lpos.z as usize);
                registry.block(bid).is_some_and(|b| b.solid)
            };
            let is_chunk_loaded = |cx: i32, cz: i32| -> bool {
                let Some(dw) = dw_opt else {
                    return false;
                };
                (-1..=3).any(|cy| dw.chunks.contains_key(&ChunkPos::new(cx, cy, cz)))
            };
            let ground_y_at = |x: i32, z: i32| -> Option<f32> {
                let dw = dw_opt?;
                let cx = x.div_euclid(CHUNK_SIZE_I32);
                let cz = z.div_euclid(CHUNK_SIZE_I32);
                let lx = x.rem_euclid(CHUNK_SIZE_I32) as usize;
                let lz = z.rem_euclid(CHUNK_SIZE_I32) as usize;
                for cy in (-1..=3).rev() {
                    let Some(chunk) = dw.chunks.get(&ChunkPos::new(cx, cy, cz)) else {
                        continue;
                    };
                    for ly in (0..CHUNK_SIZE_I32).rev() {
                        let bid = chunk.get(lx, ly as usize, lz);
                        if registry.block(bid).is_some_and(|b| b.solid) {
                            return Some((cy * CHUNK_SIZE_I32 + ly + 1) as f32);
                        }
                    }
                }
                None
            };
            let height_noise = GradientNoise::new(seed);
            let biome_noise = GradientNoise::new(seed.wrapping_add(crate::BIOME_NOISE_SEED_OFFSET));
            let preset_ref = self.active_preset.as_deref();
            let biome_at = |x: i32, z: i32| -> Option<String> {
                let col = sample_column(x, z, registry, preset_ref, &height_noise, &biome_noise);
                registry.biomes.get(col.biome_index).map(|b| b.key.clone())
            };
            let light_at = |x: i32, y: i32, z: i32| -> u8 {
                let Some(dw) = dw_opt else {
                    return ((15.0 * daylight).round() as u8).min(15);
                };
                effective_light_at(&dw.chunks, WorldVoxelPos::new(x, y, z), daylight)
            };
            let view = WorldPhysicsView {
                is_solid: &is_solid,
                is_chunk_loaded: &is_chunk_loaded,
                ground_y_at: &ground_y_at,
                biome_at: &biome_at,
                light_at: &light_at,
            };
            let mut ent_res = self.entities.tick(
                clamped_dt,
                self.tick_count,
                dim,
                self.player_pos,
                self.survival.is_creative(),
                registry,
                self.active_preset.as_deref(),
                &view,
            );
            if ent_res.player_damage > 0.0 {
                let dealt =
                    self.survival
                        .apply_damage(&mut self.player_hp, ent_res.player_damage, false);
                if dealt > 0.0 {
                    for ev in &mut ent_res.combat_events {
                        if ev.kind == "entity_hit_player" {
                            ev.damage = dealt;
                        }
                    }
                    if ent_res.player_knockback.is_some() {
                        self.pending_player_knockback = ent_res.player_knockback;
                    }
                    self.snapshot_dirty = true;
                } else {
                    ent_res
                        .combat_events
                        .retain(|ev| ev.kind != "entity_hit_player");
                }
            }
            if !ent_res.combat_events.is_empty() {
                self.recent_combat_events.extend(ent_res.combat_events);
                self.snapshot_dirty = true;
            }
            if ent_res.changed {
                self.snapshot_dirty = true;
            }
            self.check_player_death();
        }

        // 6c. Tick dropped item entities (physics, buoyancy, water current, merging, magnetic pickup)
        {
            let dim = self.active_dimension.clone();
            let dw_opt = self.dimensions.get(&dim);
            let registry = &self.registry;
            let is_solid = |x: i32, y: i32, z: i32| -> bool {
                let Some(dw) = dw_opt else {
                    return false;
                };
                let (cpos, lpos) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
                let Some(chunk) = dw.chunks.get(&cpos) else {
                    return false;
                };
                let bid = chunk.get(lpos.x as usize, lpos.y as usize, lpos.z as usize);
                registry.block(bid).is_some_and(|b| b.solid)
            };
            let is_water = |x: i32, y: i32, z: i32| -> bool {
                let Some(dw) = dw_opt else {
                    return false;
                };
                let (cpos, lpos) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
                let Some(chunk) = dw.chunks.get(&cpos) else {
                    return false;
                };
                let bid = chunk.get(lpos.x as usize, lpos.y as usize, lpos.z as usize);
                registry
                    .block(bid)
                    .is_some_and(|b| !b.solid && b.transparent && b.replaceable && b.id != 0)
            };
            let water_flow = |x: f32, y: f32, z: f32| -> [f32; 3] {
                let Some(dw) = dw_opt else {
                    return [0.0, 0.0, 0.0];
                };
                sample_water_flow_dir(&dw.chunks, [x, y, z], registry)
            };
            let item_res = self.dropped_items.tick(
                clamped_dt,
                self.tick_count,
                &dim,
                self.player_pos,
                registry,
                is_solid,
                is_water,
                water_flow,
            );
            for stack in item_res.picked_up {
                self.recent_pickup_count = self.recent_pickup_count.saturating_add(stack.count);
                add_item_stack_exact(&mut self.inventory, &self.registry, stack);
                self.snapshot_dirty = true;
            }
            if item_res.changed {
                self.snapshot_dirty = true;
            }
        }

        // 6d. Tick survival vitals (drowning, suffocation, hunger regen/starve, eating, attack charge)
        {
            let eye_voxel = WorldVoxelPos::new(
                self.player_pos[0].floor() as i32,
                (self.player_pos[1] + 1.50).floor() as i32,
                self.player_pos[2].floor() as i32,
            );
            let head_block_id = self.read_block_at(eye_voxel);
            let head_def = self.registry.block(head_block_id);
            let eyes_underwater = head_def.is_some_and(|b| {
                !b.solid && b.transparent && b.id != 0 && b.key.ends_with("water")
            });
            let head_suffocating = head_def.is_some_and(|b| b.solid && !b.transparent);
            let held_food = if self.survival.eating_active {
                self.inventory
                    .get(self.survival.eating_slot)
                    .and_then(|st| self.registry.item_by_id(st.item.as_str()))
                    .filter(|d| d.food_hunger > 0 || d.food_saturation > 0.0)
                    .map(|d| (d.food_hunger, d.food_saturation))
            } else {
                None
            };
            let surv_res = self.survival.tick(
                &mut self.player_hp,
                self.player_max_hp,
                eyes_underwater,
                head_suffocating,
                held_food,
            );
            if surv_res.drown_damage > 0.0 {
                self.recent_combat_events.push(CombatEvent {
                    kind: "drown_damage".to_string(),
                    attacker_id: None,
                    target_id: Some(0),
                    damage: surv_res.drown_damage,
                    target_pos: self.player_pos,
                    message: format!("Drowned for {:.1} damage", surv_res.drown_damage),
                });
            }
            if surv_res.suffocate_damage > 0.0 {
                self.recent_combat_events.push(CombatEvent {
                    kind: "suffocate_damage".to_string(),
                    attacker_id: None,
                    target_id: Some(0),
                    damage: surv_res.suffocate_damage,
                    target_pos: self.player_pos,
                    message: format!("Suffocated for {:.1} damage", surv_res.suffocate_damage),
                });
            }
            if surv_res.starve_damage > 0.0 {
                self.recent_combat_events.push(CombatEvent {
                    kind: "starve_damage".to_string(),
                    attacker_id: None,
                    target_id: Some(0),
                    damage: surv_res.starve_damage,
                    target_pos: self.player_pos,
                    message: format!("Starved for {:.1} damage", surv_res.starve_damage),
                });
            }
            if let Some(ate_slot) = surv_res.ate_slot {
                if ate_slot < self.inventory.len() {
                    let food_key = self.inventory[ate_slot].item.short_key().to_string();
                    if self.inventory[ate_slot].count <= 1 {
                        self.inventory.remove(ate_slot);
                    } else {
                        self.inventory[ate_slot].count -= 1;
                    }
                    self.recent_combat_events.push(CombatEvent {
                        kind: "food_eaten".to_string(),
                        attacker_id: None,
                        target_id: Some(0),
                        damage: 0.0,
                        target_pos: self.player_pos,
                        message: format!("Ate {food_key}"),
                    });
                }
            }
            if surv_res.changed {
                self.snapshot_dirty = true;
            }
            self.check_player_death();
        }

        // 7. Clear active_dialogue if player moved > 8 blocks away or entity is gone
        if let Some(dlg) = &self.active_dialogue {
            let keep = self.entities.get(dlg.entity_id).is_some_and(|e| {
                let dx = e.pos[0] - self.player_pos[0];
                let dy = e.pos[1] - self.player_pos[1];
                let dz = e.pos[2] - self.player_pos[2];
                (dx * dx + dy * dy + dz * dz) <= 64.0
            });
            if !keep {
                self.active_dialogue = None;
                self.snapshot_dirty = true;
            }
        }

        self.last_tick_ms = start.elapsed().as_secs_f32() * 1000.0;

        if self.snapshot_dirty {
            let snap = self.snapshot();
            self.transport.send(ServerPacket::WorldSnapshot(snap));
            self.snapshot_dirty = false;
        }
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

        let hotbar = (0..HOTBAR_SIZE)
            .map(|slot| {
                if let Some(st) = self.inventory.get(slot) {
                    let max_dur = self
                        .registry
                        .item_by_id(st.item.as_str())
                        .map(|d| d.max_durability)
                        .filter(|&m| m > 0);
                    let cur_dur = max_dur.map(|m| m.saturating_sub(item_stack_damage(st)));
                    HotbarSlotSnapshot {
                        slot,
                        item_key: Some(st.item.short_key().to_string()),
                        count: st.count,
                        durability: cur_dur,
                        max_durability: max_dur,
                    }
                } else {
                    HotbarSlotSnapshot {
                        slot,
                        item_key: None,
                        count: 0,
                        durability: None,
                        max_durability: None,
                    }
                }
            })
            .collect();

        let inventory = self
            .inventory
            .iter()
            .map(|st| InventorySlot {
                item_key: st.item.short_key().to_string(),
                count: st.count,
            })
            .collect();

        let camp_stockpile = self
            .camp_stockpile
            .iter()
            .map(|st| InventorySlot {
                item_key: st.item.short_key().to_string(),
                count: st.count,
            })
            .collect();

        let beacons = self
            .dimensions
            .get(&self.active_dimension)
            .map(|dw| {
                dw.beacons
                    .keys()
                    .map(|&[x, y, z]| BeaconPosSnapshot { x, y, z })
                    .collect()
            })
            .unwrap_or_default();

        let player_def = self.registry.entity_by_id("player");
        let companion_def = self.registry.entity_by_id("pixel_companion");

        let held_attack_speed = self
            .inventory
            .get(self.selected_hotbar)
            .and_then(|st| self.registry.item_by_id(st.item.as_str()))
            .map(|d| d.attack_speed)
            .unwrap_or(4.0);

        WorldSnapshot {
            dimension: self.active_dimension.as_str().to_string(),
            active_map: self
                .active_preset
                .as_ref()
                .map(|p| p.key.clone())
                .unwrap_or_default(),
            player_pos: self.player_pos,
            player_hp: self.player_hp,
            player_max_hp: self.player_max_hp,
            player_dead: self.player_hp <= 0.0,
            player_hunger: self.survival.hunger,
            player_saturation: self.survival.saturation,
            player_air_ticks: self.survival.air_ticks,
            player_max_air_ticks: MAX_AIR_TICKS,
            game_mode: self.survival.game_mode.as_str().to_string(),
            attack_charge: self.survival.attack_charge(held_attack_speed),
            eating_progress: self.survival.eating_progress(),
            player_knockback: self.pending_player_knockback,
            player_sprite: player_def
                .map(|d| d.resolved_sprite().to_string())
                .unwrap_or_else(|| "hero".to_string()),
            player_visual_type: player_def
                .map(|d| d.visual_type.as_str().to_string())
                .unwrap_or_else(|| "sprite_2d".to_string()),
            player_model: player_def
                .map(|d| d.resolved_model().to_string())
                .unwrap_or_else(|| "hero".to_string()),
            companion_visual_type: companion_def
                .map(|d| d.visual_type.as_str().to_string())
                .unwrap_or_else(|| "sprite_2d".to_string()),
            companion_model: companion_def
                .map(|d| d.resolved_model().to_string())
                .unwrap_or_else(|| "companion".to_string()),
            selected_hotbar: self.selected_hotbar,
            hotbar,
            inventory,
            companion: first_comp,
            companions: self.companions.iter().map(|c| c.snapshot()).collect(),
            entities: self
                .entities
                .snapshots(&self.registry, self.active_dimension.clone()),
            recent_combat_events: self.recent_combat_events.clone(),
            active_dialogue: self.active_dialogue.clone(),
            beacons,
            camp_stockpile,
            mining: if self.mining.active && self.mining.progress > 0.0 {
                Some(MiningSnapshot {
                    active: true,
                    x: self.mining.target[0],
                    y: self.mining.target[1],
                    z: self.mining.target[2],
                    progress: self.mining.progress,
                    stage: self.mining.stage,
                })
            } else {
                None
            },
            dropped_items: self
                .dropped_items
                .snapshots(&self.registry, &self.active_dimension),
            recent_break_events: self.recent_break_events.clone(),
            recent_pickup_count: self.recent_pickup_count,
            keep_inventory: self.keep_inventory,
            day_time_ticks: self.day_time_ticks,
            daylight_factor: self.effective_daylight_factor(),
            weather: self.weather.as_str().to_string(),
            rain_strength: self.rain_strength,
            thunder_strength: self.thunder_strength,
            lightning_flash: self.lightning_flash,
            lightning_pos: self.lightning_pos,
            moon_phase: (self.day_count % 8) as u8,
            weather_remaining_ticks: self.weather_remaining_ticks,
            do_weather_cycle: self.do_weather_cycle,
            falling_blocks: self
                .falling_blocks
                .entities
                .iter()
                .filter(|e| e.dimension == self.active_dimension)
                .map(|e| FallingBlockSnapshot {
                    id: e.id,
                    block_key: e.block_key.clone(),
                    x: e.pos[0],
                    y: e.pos[1],
                    z: e.pos[2],
                })
                .collect(),
            perf: PerfStatsSnapshot {
                tick_ms: self.last_tick_ms,
                loaded_chunks: self.loaded_chunk_count(),
                pending_meshes: 0,
                ready_meshes: 0,
                active_companions: self.companions.len(),
                active_tickets: self.tickets.active_ticket_count(),
            },
        }
    }

    fn reconcile_tickets(&mut self) {
        let mut loaded = HashSet::new();
        for (dim, dw) in &self.dimensions {
            for &cpos in dw.chunks.keys() {
                loaded.insert(DimChunkPos::new(dim.clone(), cpos));
            }
        }

        let pchunk = voxel_to_chunk_pos(self.player_pos);
        let diff =
            self.tickets
                .reconcile(&loaded, &self.pending_gen, &self.active_dimension, pchunk);

        for pos in diff.to_load {
            self.pending_gen.insert(pos.clone());
            if let Some(storage) = &self.storage_io {
                storage.request_load(pos);
            } else {
                let prio = chunk_priority(pchunk, pos.pos);
                self.gen_pool.submit(GenTask {
                    pos,
                    seed: self.seed,
                    priority: prio,
                });
            }
        }

        for pos in diff.to_unload {
            if let Some(dw) = self.dimensions.get_mut(&pos.dim) {
                if let Some(chunk) = dw.chunks.remove(&pos.pos) {
                    if dw.dirty_storage.remove(&pos.pos) {
                        if let Some(storage) = &self.storage_io {
                            storage.request_save(pos.clone(), chunk.to_dense());
                        }
                    }
                    self.transport.send(ServerPacket::ChunkUnloaded { pos });
                    self.snapshot_dirty = true;
                }
            }
        }
    }

    fn damage_selected_tool(&mut self, amount: u16) {
        if amount == 0 {
            return;
        }
        let Some(stack) = self.inventory.get_mut(self.selected_hotbar) else {
            return;
        };
        let max_dur = self
            .registry
            .item_by_id(stack.item.as_str())
            .map(|d| d.max_durability)
            .unwrap_or(0);
        if max_dur == 0 {
            return;
        }
        if damage_item_stack(stack, max_dur, amount) {
            self.inventory.remove(self.selected_hotbar);
        }
    }

    fn check_player_death(&mut self) {
        if self.player_hp > 0.0 || self.survival.is_creative() {
            return;
        }
        let death_pos = self.player_pos;
        if !self.keep_inventory && !self.inventory.is_empty() {
            let dropped: Vec<ItemStack> = std::mem::take(&mut self.inventory);
            for stack in dropped {
                self.dropped_items.spawn_drop(
                    self.active_dimension.clone(),
                    [death_pos[0], death_pos[1] + 0.5, death_pos[2]],
                    stack,
                    ITEM_PICKUP_DELAY_BREAK,
                );
            }
        }
        self.mining.stop();
        self.player_hp = self.player_max_hp;
        self.set_player_pos_internal(self.spawn_pos);
        self.survival.reset_on_respawn(self.spawn_pos);
        self.pending_player_knockback = None;
        self.recent_combat_events.push(CombatEvent {
            kind: "player_respawned".to_string(),
            attacker_id: None,
            target_id: Some(0),
            damage: 0.0,
            target_pos: self.spawn_pos,
            message: "Player respawned at spawn".to_string(),
        });
        self.snapshot_dirty = true;
    }

    fn break_block_in_dim(&mut self, dim: DimensionId, x: i32, y: i32, z: i32, spawn_drop: bool) {
        let dw = self.dimensions.entry(dim.clone()).or_default();
        if let Some((block_key, drop_item, delta)) = break_voxel(&self.registry, &dim, dw, x, y, z)
        {
            self.transport.send(delta);
            let is_oak_leaves = block_key == "oak_leaves" || block_key.ends_with(":oak_leaves");
            self.recent_break_events
                .push(BlockBreakEvent { x, y, z, block_key });
            if spawn_drop {
                if let Some(item) = drop_item {
                    if let Ok(rid) = ResourceId::parse(&item) {
                        self.dropped_items.spawn_drop(
                            dim.clone(),
                            [x as f32 + 0.5, y as f32 + 0.35, z as f32 + 0.5],
                            ItemStack::new(rid, 1),
                            ITEM_PICKUP_DELAY_BREAK,
                        );
                    }
                } else if is_oak_leaves {
                    let h = (x as u64).wrapping_mul(73_856_093)
                        ^ (y as u64).wrapping_mul(19_349_663)
                        ^ (z as u64).wrapping_mul(83_492_791)
                        ^ self.tick_count;
                    if h.is_multiple_of(20) {
                        if let Ok(rid) = ResourceId::parse("apple") {
                            self.dropped_items.spawn_drop(
                                dim.clone(),
                                [x as f32 + 0.5, y as f32 + 0.35, z as f32 + 0.5],
                                ItemStack::new(rid, 1),
                                ITEM_PICKUP_DELAY_BREAK,
                            );
                        }
                    }
                }
            }
            if let Some(ticket_id) = dw.beacons.remove(&[x, y, z]) {
                self.tickets.remove_ticket(ticket_id);
            }
            self.block_ticker
                .unregister_block(WorldVoxelPos::new(x, y, z));
            self.on_voxel_mutated(&dim, WorldVoxelPos::new(x, y, z), false);
            self.snapshot_dirty = true;
        }
    }

    fn cmd_break_block(&mut self, x: i32, y: i32, z: i32) {
        let dim = self.active_dimension.clone();
        let spawn_drop = !self.survival.is_creative();
        self.break_block_in_dim(dim, x, y, z, spawn_drop);
    }

    fn cmd_drop_item(&mut self, slot: usize, whole_stack: bool, dir: Option<[f32; 3]>) {
        if slot >= self.inventory.len() {
            return;
        }
        let dropped_stack = if whole_stack || self.inventory[slot].count <= 1 {
            self.inventory.remove(slot)
        } else {
            self.inventory[slot].count -= 1;
            let mut single = self.inventory[slot].clone();
            single.count = 1;
            single
        };
        let toss_dir = dir.unwrap_or([0.0, 0.15, -1.0]);
        let origin = [
            self.player_pos[0],
            self.player_pos[1] + 1.25,
            self.player_pos[2],
        ];
        self.dropped_items.spawn_player_toss(
            self.active_dimension.clone(),
            origin,
            toss_dir,
            dropped_stack,
        );
        self.snapshot_dirty = true;
    }

    fn is_voxel_blocked_by_actor(&self, x: i32, y: i32, z: i32) -> bool {
        let player_aabb = Aabb::from_foot_center(
            self.player_pos[0],
            self.player_pos[1],
            self.player_pos[2],
            PLAYER_COLLIDER_WIDTH,
            PLAYER_COLLIDER_HEIGHT,
        );
        if aabb_intersects_voxel(player_aabb, x, y, z) {
            return true;
        }
        for comp in &self.companions {
            let cs = comp.snapshot();
            let comp_aabb = Aabb::from_foot_center(cs.x, cs.y, cs.z, 0.5, 1.2);
            if aabb_intersects_voxel(comp_aabb, x, y, z) {
                return true;
            }
        }
        for ent in &self.entities.entities {
            if ent.hp <= 0.0 || ent.dimension != self.active_dimension {
                continue;
            }
            let (w, h) = self
                .registry
                .entity_by_id(&ent.entity_key)
                .map(|d| (d.width.max(0.2), d.height.max(0.2)))
                .unwrap_or((0.6, 1.6));
            let ent_aabb = Aabb::from_foot_center(ent.pos[0], ent.pos[1], ent.pos[2], w, h);
            if aabb_intersects_voxel(ent_aabb, x, y, z) {
                return true;
            }
        }
        false
    }

    fn cmd_place_block(&mut self, x: i32, y: i32, z: i32, item_key: &str) {
        self.cmd_place_block_oriented(x, y, z, item_key, None);
    }

    fn cmd_place_block_oriented(
        &mut self,
        x: i32,
        y: i32,
        z: i32,
        item_key: &str,
        face_normal: Option<[i32; 3]>,
    ) {
        let Some(item_def) = self.registry.item_by_id(item_key).cloned() else {
            self.transport.send(ServerPacket::Error {
                message: format!("Unknown item: {item_key}"),
            });
            return;
        };
        let Some(block_key) = item_def.place_block else {
            self.transport.send(ServerPacket::Error {
                message: format!("Item {item_key} is not placeable"),
            });
            return;
        };
        let Some(block_id) = self.registry.block_id(&block_key) else {
            self.transport.send(ServerPacket::Error {
                message: format!("Unknown block: {block_key}"),
            });
            return;
        };
        if self.registry.block(block_id).is_some_and(|b| b.solid)
            && self.is_voxel_blocked_by_actor(x, y, z)
        {
            return;
        }
        let dim = self.active_dimension.clone();
        let (bchunk, blocal) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
        self.ensure_chunk_loaded(&dim, bchunk);
        if let Some(existing_id) = self
            .dimensions
            .get(&dim)
            .and_then(|dw| dw.chunks.get(&bchunk))
            .map(|c| c.get(blocal.x as usize, blocal.y as usize, blocal.z as usize))
        {
            if let Some(existing_def) = self.registry.block(existing_id) {
                if existing_def.id != 0 && !existing_def.replaceable && existing_def.solid {
                    return;
                }
            }
        }
        if !self.survival.is_creative()
            && !consume_item_stack(&mut self.inventory, &item_def.key, 1)
        {
            self.transport.send(ServerPacket::Error {
                message: format!("Insufficient {item_key}"),
            });
            return;
        }

        let short_key = ResourceId::parse(&block_key)
            .map(|r| r.short_key().to_string())
            .unwrap_or_else(|_| block_key.clone());

        let dw = self.dimensions.entry(dim.clone()).or_default();
        let delta = set_voxel(dw, &dim, x, y, z, block_id);
        self.transport.send(delta);

        if is_leaf_block(block_id, &self.registry) {
            if let Some(arc_chunk) = dw.chunks.get_mut(&bchunk) {
                let idx =
                    ChunkData::voxel_index(blocal.x as usize, blocal.y as usize, blocal.z as usize)
                        as u16;
                Arc::make_mut(arc_chunk).set_state_meta(idx, LEAF_PERSISTENT_BIT);
            }
            self.transport.send(ServerPacket::BlockMetaUpdated {
                pos: DimChunkPos::new(dim.clone(), bchunk),
                local: blocal,
                meta: Some(LEAF_PERSISTENT_BIT),
            });
        } else if let Some(normal) = face_normal {
            if matches!(short_key.as_str(), "oak_log" | "camp_beacon") {
                let meta = encode_face_normal_meta(normal);
                if let Some(arc_chunk) = dw.chunks.get_mut(&bchunk) {
                    let idx = ChunkData::voxel_index(
                        blocal.x as usize,
                        blocal.y as usize,
                        blocal.z as usize,
                    ) as u16;
                    Arc::make_mut(arc_chunk).set_state_meta(idx, meta);
                }
                self.transport.send(ServerPacket::BlockMetaUpdated {
                    pos: DimChunkPos::new(dim.clone(), bchunk),
                    local: blocal,
                    meta: Some(meta),
                });
            }
        }

        if let Some(block_def) = self.registry.blocks.get(block_id as usize) {
            self.block_ticker
                .register_block(WorldVoxelPos::new(x, y, z), block_def);
        }

        if short_key == "camp_beacon" {
            if let std::collections::hash_map::Entry::Vacant(e) = dw.beacons.entry([x, y, z]) {
                let ticket_id = self.tickets.add_ticket(
                    TicketKind::CampBeacon,
                    DimChunkPos::new(dim.clone(), bchunk),
                    1,
                    1,
                );
                e.insert(ticket_id);
                self.spawn_companions_at([x, y, z]);
            }
        }

        self.on_voxel_mutated(&dim, WorldVoxelPos::new(x, y, z), true);
        self.snapshot_dirty = true;
    }

    fn cmd_craft(&mut self, recipe_key: &str) {
        let Some(recipe) = self.registry.recipe_by_id(recipe_key).cloned() else {
            self.transport.send(ServerPacket::Error {
                message: format!("Unknown recipe: {recipe_key}"),
            });
            return;
        };
        for ing in &recipe.inputs {
            let have = count_matching(&self.inventory, &self.registry, ing);
            if have < ing.count {
                self.transport.send(ServerPacket::Error {
                    message: format!("Missing ingredient: {}", ing.item),
                });
                return;
            }
        }
        for ing in &recipe.inputs {
            consume_matching(&mut self.inventory, &self.registry, ing, ing.count);
        }
        add_item_stack(
            &mut self.inventory,
            &recipe.output.item,
            recipe.output.count,
        );
        self.snapshot_dirty = true;
    }

    fn cmd_player_attack(&mut self, origin: [f32; 3], dir: [f32; 3], max_dist: f32) {
        let base_dmg = self
            .registry
            .entity_by_id("player")
            .map(|d| d.attack_damage)
            .filter(|&d| d > 0.0)
            .unwrap_or(1.0);
        let held_def = self
            .inventory
            .get(self.selected_hotbar)
            .and_then(|stack| self.registry.item_by_id(stack.item.as_str()))
            .cloned();
        let weapon_dmg = held_def.as_ref().map(|i| i.attack_damage).unwrap_or(0.0);
        let attack_speed = held_def.as_ref().map(|i| i.attack_speed).unwrap_or(4.0);
        let raw_dmg = if weapon_dmg > 0.0 {
            weapon_dmg
        } else {
            base_dmg
        };
        let charge = self.survival.attack_charge(attack_speed);
        let dmg_mult = self.survival.attack_damage_multiplier(attack_speed);
        let is_crit = !self.survival.on_ground
            && self.survival.vel_y < -0.1
            && !self.survival.in_water
            && !self.survival.is_sprinting
            && !self.survival.is_flying
            && charge > 0.9;
        let total_dmg = raw_dmg * dmg_mult * if is_crit { 1.5 } else { 1.0 };
        let kb = if self.survival.is_sprinting {
            10.0
        } else {
            7.0
        };
        self.survival.reset_attack_charge();
        self.snapshot_dirty = true;

        if let Some(hit) = self.entities.handle_player_attack(
            self.active_dimension.clone(),
            origin,
            dir,
            max_dist,
            total_dmg,
            is_crit,
            kb,
            &self.registry,
            self.active_preset.as_deref(),
        ) {
            let drop_pos = hit
                .events
                .last()
                .map(|e| [e.target_pos[0], e.target_pos[1] + 0.4, e.target_pos[2]])
                .unwrap_or([
                    self.player_pos[0],
                    self.player_pos[1] + 0.5,
                    self.player_pos[2],
                ]);
            for (item_key, count) in hit.drops {
                if let Ok(rid) = ResourceId::parse(&item_key) {
                    self.dropped_items.spawn_drop(
                        self.active_dimension.clone(),
                        drop_pos,
                        ItemStack::new(rid, count),
                        ITEM_PICKUP_DELAY_BREAK,
                    );
                }
            }
            self.survival.add_exhaustion(EXHAUSTION_ATTACK);
            if !self.survival.is_creative() {
                self.damage_selected_tool(1);
            }
            self.recent_combat_events.extend(hit.events);
            self.snapshot_dirty = true;
        }
    }

    fn cmd_start_eating(&mut self, slot: usize) {
        let Some(stack) = self.inventory.get(slot) else {
            return;
        };
        let Some(def) = self.registry.item_by_id(stack.item.as_str()) else {
            return;
        };
        if def.food_hunger == 0 && def.food_saturation <= 0.0 {
            return;
        }
        if !self.survival.is_creative() && self.survival.hunger >= MAX_HUNGER {
            return;
        }
        if self.survival.start_eating(slot) {
            self.snapshot_dirty = true;
        }
    }

    fn cmd_consume_item(&mut self, slot: usize) {
        let Some(stack) = self.inventory.get(slot) else {
            return;
        };
        let Some(def) = self.registry.item_by_id(stack.item.as_str()).cloned() else {
            return;
        };
        if !self
            .survival
            .consume_food(def.food_hunger, def.food_saturation)
        {
            return;
        }
        if !self.survival.is_creative() {
            if self.inventory[slot].count <= 1 {
                self.inventory.remove(slot);
            } else {
                self.inventory[slot].count -= 1;
            }
        }
        self.survival.stop_eating();
        self.recent_combat_events.push(CombatEvent {
            kind: "food_eaten".to_string(),
            attacker_id: None,
            target_id: Some(0),
            damage: 0.0,
            target_pos: self.player_pos,
            message: format!("Ate {}", def.key),
        });
        self.snapshot_dirty = true;
    }

    fn handle_motion_update(
        &mut self,
        pos: [f32; 3],
        on_ground: bool,
        vel_y: f32,
        in_water: bool,
        is_sprinting: bool,
        is_flying: bool,
    ) {
        self.set_player_pos_internal(pos);
        let fall_dmg = self.survival.update_motion(
            pos,
            on_ground,
            vel_y,
            in_water,
            is_sprinting,
            is_flying,
            &mut self.player_hp,
        );
        if fall_dmg > 0.0 {
            self.recent_combat_events.push(CombatEvent {
                kind: "fall_damage".to_string(),
                attacker_id: None,
                target_id: Some(0),
                damage: fall_dmg,
                target_pos: pos,
                message: format!("Fell for {:.1} damage", fall_dmg),
            });
            self.snapshot_dirty = true;
            self.check_player_death();
        }
    }

    fn cmd_interact_entity(&mut self, entity_id: u32) {
        let Some(ent) = self.entities.get(entity_id) else {
            return;
        };
        let dx = ent.pos[0] - self.player_pos[0];
        let dy = ent.pos[1] - self.player_pos[1];
        let dz = ent.pos[2] - self.player_pos[2];
        if (dx * dx + dy * dy + dz * dz) <= 5.5 * 5.5 {
            if let Some(def) = self.registry.entity_by_id(&ent.entity_key) {
                self.active_dialogue = Some(DialogueSnapshot {
                    entity_id: ent.id,
                    speaker: def.name.clone(),
                    lines: def.dialogue.clone(),
                });
                self.snapshot_dirty = true;
            }
        }
    }

    fn cmd_respawn_player(&mut self) {
        self.player_hp = self.player_max_hp;
        if self.active_dimension != DimensionId::overworld() {
            self.active_dimension = DimensionId::overworld();
            self.dimensions
                .entry(self.active_dimension.clone())
                .or_default();
        }
        self.set_player_pos_internal(self.spawn_pos);
        self.survival.reset_on_respawn(self.spawn_pos);
        self.snapshot_dirty = true;
    }

    fn handle_sim_command(&mut self, cmd: SimCommand) {
        match cmd {
            SimCommand::MovePlayer { dx, dy, dz } => {
                if dx.is_finite() && dy.is_finite() && dz.is_finite() {
                    let next = [
                        self.player_pos[0] + dx,
                        self.player_pos[1] + dy,
                        self.player_pos[2] + dz,
                    ];
                    self.set_player_pos_internal(next);
                    self.survival.reset_motion_anchor(next);
                }
            }
            SimCommand::SetPlayerPos { x, y, z } => {
                if x.is_finite() && y.is_finite() && z.is_finite() {
                    let below = WorldVoxelPos::new(
                        x.floor() as i32,
                        (y - 0.12).floor() as i32,
                        z.floor() as i32,
                    );
                    let feet = WorldVoxelPos::new(
                        x.floor() as i32,
                        (y + 0.12).floor() as i32,
                        z.floor() as i32,
                    );
                    let on_ground = self
                        .registry
                        .block(self.read_block_at(below))
                        .is_some_and(|b| b.solid);
                    let in_water = self
                        .registry
                        .block(self.read_block_at(feet))
                        .is_some_and(|b| !b.solid && b.transparent && b.replaceable && b.id != 0);
                    let prev_y = self.player_pos[1];
                    let est_vy = (y - prev_y) * 20.0;
                    self.handle_motion_update([x, y, z], on_ground, est_vy, in_water, false, false);
                }
            }
            SimCommand::SyncPlayerMotion {
                x,
                y,
                z,
                on_ground,
                vel_y,
                in_water,
                is_sprinting,
                is_flying,
            } => {
                if x.is_finite() && y.is_finite() && z.is_finite() && vel_y.is_finite() {
                    self.handle_motion_update(
                        [x, y, z],
                        on_ground,
                        vel_y,
                        in_water,
                        is_sprinting,
                        is_flying,
                    );
                }
            }
            SimCommand::StartEating { slot } => self.cmd_start_eating(slot),
            SimCommand::StopEating => {
                if self.survival.stop_eating() {
                    self.snapshot_dirty = true;
                }
            }
            SimCommand::ConsumeItem { slot } => self.cmd_consume_item(slot),
            SimCommand::SelectHotbar { slot } => {
                if slot < HOTBAR_SIZE {
                    if self.selected_hotbar != slot {
                        self.selected_hotbar = slot;
                        self.survival.reset_attack_charge();
                        self.survival.stop_eating();
                    }
                    self.mining.on_slot_changed(slot);
                    self.snapshot_dirty = true;
                }
            }
            SimCommand::BreakBlock { x, y, z } => self.cmd_break_block(x, y, z),
            SimCommand::StartMining {
                x,
                y,
                z,
                on_ground,
                eyes_underwater,
            } => {
                if self.mining.start(
                    self.active_dimension.clone(),
                    [x, y, z],
                    self.selected_hotbar,
                    on_ground,
                    eyes_underwater,
                ) {
                    self.snapshot_dirty = true;
                }
            }
            SimCommand::UpdateMining {
                x,
                y,
                z,
                on_ground,
                eyes_underwater,
            } => {
                if self.mining.update(
                    self.active_dimension.clone(),
                    [x, y, z],
                    self.selected_hotbar,
                    on_ground,
                    eyes_underwater,
                ) {
                    self.snapshot_dirty = true;
                }
            }
            SimCommand::StopMining => {
                if self.mining.stop() {
                    self.snapshot_dirty = true;
                }
            }
            SimCommand::DropItem {
                slot,
                whole_stack,
                dir,
            } => self.cmd_drop_item(slot, whole_stack, dir),
            SimCommand::PlaceBlock { x, y, z, item_key } => {
                self.cmd_place_block(x, y, z, &item_key);
            }
            SimCommand::PlaceBlockOriented {
                x,
                y,
                z,
                item_key,
                face_normal,
            } => {
                self.cmd_place_block_oriented(x, y, z, &item_key, Some(face_normal));
            }
            SimCommand::Craft { recipe_key } => self.cmd_craft(&recipe_key),
            SimCommand::SetCompanionMode { mode } => {
                for comp in &mut self.companions {
                    comp.set_mode(&mode);
                }
                self.snapshot_dirty = true;
            }
            SimCommand::RunCommand { line } => {
                let res = self.execute_command_direct(&line);
                self.transport.send(ServerPacket::CommandOutput {
                    ok: res.ok,
                    message: res.message,
                });
            }
            SimCommand::SwitchDimension { dimension } => match DimensionId::parse(&dimension) {
                Ok(dim) => self.switch_dimension(dim),
                Err(e) => {
                    let _ = self.transport.send(ServerPacket::Error {
                        message: e.to_string(),
                    });
                }
            },
            SimCommand::PlaceStructure {
                structure_key,
                x,
                y,
                z,
            } => {
                let res = self.place_structure_at(&structure_key, x, y, z);
                self.transport.send(ServerPacket::CommandOutput {
                    ok: res.ok,
                    message: res.message,
                });
            }
            SimCommand::SaveStructure {
                key,
                name,
                x1,
                y1,
                z1,
                x2,
                y2,
                z2,
            } => {
                let res = self.save_structure_region(&key, name.as_deref(), x1, y1, z1, x2, y2, z2);
                self.transport.send(ServerPacket::CommandOutput {
                    ok: res.ok,
                    message: res.message,
                });
            }
            SimCommand::PlayerAttack {
                origin,
                dir,
                max_dist,
            } => self.cmd_player_attack(origin, dir, max_dist),
            SimCommand::InteractEntity { entity_id } => self.cmd_interact_entity(entity_id),
            SimCommand::RespawnPlayer => self.cmd_respawn_player(),
            SimCommand::SummonEntity {
                entity_key,
                x,
                y,
                z,
            } => {
                self.entities.spawn_entity(
                    &self.registry,
                    &entity_key,
                    self.active_dimension.clone(),
                    [x, y, z],
                    None,
                    None,
                );
                self.snapshot_dirty = true;
            }
        }
    }

    fn apply_parsed_command(&mut self, cmd: ParsedCommand) -> CommandResult {
        match cmd {
            ParsedCommand::Help => CommandResult::ok(CommandDispatcher::help_text()),
            ParsedCommand::Tp { x, y, z } => {
                self.set_player_pos_internal([x, y, z]);
                self.survival.reset_motion_anchor([x, y, z]);
                CommandResult::ok(format!("Teleported to ({x:.1}, {y:.1}, {z:.1})"))
            }
            ParsedCommand::Give { item, count } => {
                add_item_stack(&mut self.inventory, &item, count);
                self.snapshot_dirty = true;
                CommandResult::ok(format!("Gave {count} x {item}"))
            }
            ParsedCommand::SetBlock { x, y, z, block } => {
                let Some(block_id) = self.registry.block_id(&block) else {
                    return CommandResult::err(format!("Unknown block: {block}"));
                };
                let dim = self.active_dimension.clone();
                let (cpos, _) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
                self.ensure_chunk_loaded(&dim, cpos);
                let dw = self.dimensions.entry(dim.clone()).or_default();
                let delta = set_voxel(dw, &dim, x, y, z, block_id);
                self.transport.send(delta);
                if let Some(block_def) = self.registry.blocks.get(block_id as usize) {
                    self.block_ticker
                        .register_block(WorldVoxelPos::new(x, y, z), block_def);
                }
                self.on_voxel_mutated(&dim, WorldVoxelPos::new(x, y, z), true);
                self.snapshot_dirty = true;
                CommandResult::ok(format!("Set ({x}, {y}, {z}) to {block}"))
            }
            ParsedCommand::Save => {
                self.flush_all_dirty_to_storage();
                CommandResult::ok("Saved world chunks and metadata")
            }
            ParsedCommand::Companion { mode } => {
                for comp in &mut self.companions {
                    comp.set_mode(&mode);
                }
                self.snapshot_dirty = true;
                CommandResult::ok(format!("Companion mode set to {mode}"))
            }
            ParsedCommand::Dim { dimension } => {
                let msg = format!("Switched dimension to {}", dimension.as_str());
                self.switch_dimension(dimension);
                CommandResult::ok(msg)
            }
            ParsedCommand::PlaceStructure { key, pos } => {
                let [x, y, z] = pos.unwrap_or_else(|| {
                    [
                        self.player_pos[0].floor() as i32,
                        self.player_pos[1].floor() as i32,
                        self.player_pos[2].floor() as i32,
                    ]
                });
                self.place_structure_at(&key, x, y, z)
            }
            ParsedCommand::SaveStructure {
                key,
                x1,
                y1,
                z1,
                x2,
                y2,
                z2,
            } => self.save_structure_region(&key, None, x1, y1, z1, x2, y2, z2),
            ParsedCommand::Preset => {
                if let Some(ref p) = self.active_preset {
                    CommandResult::ok(format!(
                        "Active preset: {} ({}) seed={}",
                        p.key, p.name, self.seed
                    ))
                } else {
                    CommandResult::ok(format!("Active preset: default seed={}", self.seed))
                }
            }
            ParsedCommand::Summon { entity_key, pos } => {
                let spawn_p = pos.unwrap_or([
                    self.player_pos[0] + 2.0,
                    self.player_pos[1],
                    self.player_pos[2],
                ]);
                if let Some(id) = self.entities.spawn_entity(
                    &self.registry,
                    &entity_key,
                    self.active_dimension.clone(),
                    spawn_p,
                    None,
                    None,
                ) {
                    self.snapshot_dirty = true;
                    CommandResult::ok(format!("Summoned {entity_key} (id={id})"))
                } else {
                    CommandResult::err(format!("Unknown entity: {entity_key}"))
                }
            }
            ParsedCommand::Heal => {
                self.player_hp = self.player_max_hp;
                self.survival.hunger = MAX_HUNGER;
                self.survival.saturation = MAX_SATURATION;
                self.survival.air_ticks = MAX_AIR_TICKS;
                self.snapshot_dirty = true;
                CommandResult::ok(format!("Healed player to {:.1} HP", self.player_hp))
            }
            ParsedCommand::KillMobs => {
                let count = self.entities.kill_non_npc_mobs(&self.registry);
                self.snapshot_dirty = true;
                CommandResult::ok(format!("Killed {count} mobs"))
            }
            ParsedCommand::GameMode { mode } => {
                self.survival.set_game_mode(mode);
                self.mining.stop();
                self.snapshot_dirty = true;
                CommandResult::ok(format!("Game mode set to {}", mode.as_str()))
            }
            ParsedCommand::TimeSet { ticks } => {
                self.day_time_ticks = ticks % DAY_LENGTH_TICKS;
                self.snapshot_dirty = true;
                CommandResult::ok(format!("Time set to {} ticks", self.day_time_ticks))
            }
            ParsedCommand::TimeQuery => {
                let factor = self.effective_daylight_factor();
                CommandResult::ok(format!(
                    "Time is {} / {} ticks (daylight={:.2}, moon_phase={})",
                    self.day_time_ticks,
                    DAY_LENGTH_TICKS,
                    factor,
                    self.day_count % 8
                ))
            }
            ParsedCommand::WeatherSet {
                weather,
                duration_sec,
            } => {
                self.set_weather(weather, duration_sec);
                CommandResult::ok(format!(
                    "Weather set to {} ({}s)",
                    weather.as_str(),
                    self.weather_remaining_ticks / 20
                ))
            }
            ParsedCommand::WeatherQuery => CommandResult::ok(format!(
                "Weather is {} (rain={:.2}, thunder={:.2}, remaining={}s, cycle={})",
                self.weather.as_str(),
                self.rain_strength,
                self.thunder_strength,
                self.weather_remaining_ticks / 20,
                self.do_weather_cycle
            )),
            ParsedCommand::GameRule { rule, value } => {
                if rule.eq_ignore_ascii_case("keepinventory") {
                    if let Some(val) = value {
                        match val.to_ascii_lowercase().as_str() {
                            "true" | "1" | "on" => {
                                self.keep_inventory = true;
                                self.snapshot_dirty = true;
                                CommandResult::ok("Game rule keepInventory set to true")
                            }
                            "false" | "0" | "off" => {
                                self.keep_inventory = false;
                                self.snapshot_dirty = true;
                                CommandResult::ok("Game rule keepInventory set to false")
                            }
                            _ => CommandResult::err(format!(
                                "Invalid boolean '{val}' (use true or false)"
                            )),
                        }
                    } else {
                        CommandResult::ok(format!("keepInventory = {}", self.keep_inventory))
                    }
                } else if rule.eq_ignore_ascii_case("doweathercycle") {
                    if let Some(val) = value {
                        match val.to_ascii_lowercase().as_str() {
                            "true" | "1" | "on" => {
                                self.do_weather_cycle = true;
                                self.snapshot_dirty = true;
                                CommandResult::ok("Game rule doWeatherCycle set to true")
                            }
                            "false" | "0" | "off" => {
                                self.do_weather_cycle = false;
                                self.snapshot_dirty = true;
                                CommandResult::ok("Game rule doWeatherCycle set to false")
                            }
                            _ => CommandResult::err(format!(
                                "Invalid boolean '{val}' (use true or false)"
                            )),
                        }
                    } else {
                        CommandResult::ok(format!("doWeatherCycle = {}", self.do_weather_cycle))
                    }
                } else {
                    CommandResult::err(format!("Unknown gamerule: {rule}"))
                }
            }
        }
    }

    fn ensure_chunk_loaded(&mut self, dim: &DimensionId, cpos: ChunkPos) {
        let dim_world = self.dimensions.entry(dim.clone()).or_default();
        if dim_world.chunks.contains_key(&cpos) {
            return;
        }
        let mut raw = TerrainGenerator::generate_chunk_with_preset(
            self.seed,
            cpos,
            &self.registry,
            self.active_preset.as_deref(),
        );
        compute_chunk_light_local(&mut raw, &self.registry);
        let chunk = Arc::new(raw);
        dim_world.chunks.insert(cpos, Arc::clone(&chunk));
        if chunk_needs_cross_light(&dim_world.chunks, cpos) {
            dim_world.dirty_light_bg.insert(cpos);
        }
        self.transport.send(ServerPacket::ChunkLoaded {
            pos: DimChunkPos::new(dim.clone(), cpos),
            chunk,
        });
    }

    fn place_structure_at(&mut self, key: &str, x: i32, y: i32, z: i32) -> CommandResult {
        let structure = self
            .runtime_structures
            .get(key)
            .cloned()
            .or_else(|| self.registry.structure_by_id(key).cloned());
        let Some(structure) = structure else {
            return CommandResult::err(format!("Unknown structure: {key}"));
        };

        let dim = self.active_dimension.clone();
        let mut placed = 0usize;
        for (ly, layer) in structure.layers.iter().enumerate() {
            for (lz, row) in layer.iter().enumerate() {
                for (lx, ch) in row.chars().enumerate() {
                    if ch == ' ' || ch == '.' {
                        continue;
                    }
                    let ch_str = ch.to_string();
                    let Some(block_key) = structure.palette.get(&ch_str) else {
                        continue;
                    };
                    let Some(block_id) = self.registry.block_id(block_key) else {
                        continue;
                    };
                    let wx = x + lx as i32 - structure.anchor[0];
                    let wy = y + ly as i32 - structure.anchor[1];
                    let wz = z + lz as i32 - structure.anchor[2];
                    let (cpos, _) = world_to_chunk_and_local(WorldVoxelPos::new(wx, wy, wz));
                    self.ensure_chunk_loaded(&dim, cpos);
                    let dw = self.dimensions.entry(dim.clone()).or_default();
                    let delta = set_voxel(dw, &dim, wx, wy, wz, block_id);
                    self.transport.send(delta);
                    if let Some(block_def) = self.registry.blocks.get(block_id as usize) {
                        self.block_ticker
                            .register_block(WorldVoxelPos::new(wx, wy, wz), block_def);
                    }
                    placed += 1;
                }
            }
        }
        self.snapshot_dirty = true;
        CommandResult::ok(format!(
            "Placed structure '{key}' ({placed} blocks) at ({x}, {y}, {z})"
        ))
    }

    #[allow(clippy::too_many_arguments)]
    fn save_structure_region(
        &mut self,
        key: &str,
        name: Option<&str>,
        x1: i32,
        y1: i32,
        z1: i32,
        x2: i32,
        y2: i32,
        z2: i32,
    ) -> CommandResult {
        let min = [x1.min(x2), y1.min(y2), z1.min(z2)];
        let max = [x1.max(x2), y1.max(y2), z1.max(z2)];
        let dim = self.active_dimension.clone();
        let dw = self.dimensions.get(&dim);
        let extracted = extract_structure_from_voxels(
            key,
            name.unwrap_or(key),
            min,
            max,
            &self.registry,
            |wx, wy, wz| {
                let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(wx, wy, wz));
                dw.and_then(|d| d.chunks.get(&cpos))
                    .map(|c| c.get(local.x as usize, local.y as usize, local.z as usize))
                    .unwrap_or(0)
            },
        );
        let structure = match extracted {
            Ok(s) => s,
            Err(e) => return CommandResult::err(e),
        };

        self.runtime_structures
            .insert(key.to_string(), structure.clone());

        if let Some(ref data_dir) = self.data_dir {
            let dir = data_dir.join("structures");
            if let Err(e) = std::fs::create_dir_all(&dir) {
                return CommandResult::err(format!("Failed to create structures dir: {e}"));
            }
            let json = match serde_json::to_string_pretty(&structure) {
                Ok(j) => j,
                Err(e) => return CommandResult::err(format!("Failed to serialize structure: {e}")),
            };
            let target = dir.join(format!("{key}.json"));
            let tmp = dir.join(format!(".{key}.json.tmp"));
            if let Err(e) = std::fs::write(&tmp, json) {
                return CommandResult::err(format!("Failed to write temp structure file: {e}"));
            }
            if let Err(e) = std::fs::rename(&tmp, &target) {
                return CommandResult::err(format!("Failed to rename structure file: {e}"));
            }
        }

        CommandResult::ok(format!("Saved structure '{key}'"))
    }

    fn set_player_pos_internal(&mut self, pos: [f32; 3]) {
        self.player_pos = pos;
        let pchunk = player_ticket_chunk_pos(pos);
        self.tickets.update_ticket_center(
            self.player_ticket_id,
            DimChunkPos::new(self.active_dimension.clone(), pchunk),
        );
        self.snapshot_dirty = true;
    }

    fn switch_dimension(&mut self, dim: DimensionId) {
        self.active_dimension = dim.clone();
        self.dimensions.entry(dim.clone()).or_default();
        let pchunk = player_ticket_chunk_pos(self.player_pos);
        self.tickets
            .update_ticket_center(self.player_ticket_id, DimChunkPos::new(dim, pchunk));
        self.snapshot_dirty = true;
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

    fn build_world_meta(&self) -> WorldMetaSave {
        let companions = self
            .companions
            .iter()
            .map(|c| {
                let s = c.snapshot();
                CompanionSaveState {
                    id: s.id,
                    entity_id: ResourceId::parse("everyones_game:pixel_companion")
                        .expect("valid companion id"),
                    dimension: self.active_dimension.resource_id().clone(),
                    position: [s.x, s.y, s.z],
                    home_beacon: c.home_beacon(),
                    mode: s.state,
                    carried: s.carried_item.and_then(|k| {
                        ResourceId::parse(&k)
                            .ok()
                            .map(|rid| ItemStack::new(rid, s.carried_count))
                    }),
                }
            })
            .collect();

        let mut beacons = Vec::new();
        for (dim, dw) in &self.dimensions {
            for &pos in dw.beacons.keys() {
                beacons.push(BeaconSaveState {
                    dimension: dim.resource_id().clone(),
                    pos,
                });
            }
        }

        WorldMetaSave {
            schema_version: CURRENT_SAVE_SCHEMA_VERSION,
            seed: self.seed,
            tick_count: self.tick_count,
            default_dimension: self.active_dimension.resource_id().clone(),
            map_preset: self.active_preset.as_ref().map(|p| p.key.clone()),
            player: PlayerSaveState {
                dimension: self.active_dimension.resource_id().clone(),
                position: self.player_pos,
                selected_hotbar: self.selected_hotbar,
                inventory: self.inventory.clone(),
                hp: Some(self.player_hp),
                hunger: self.survival.hunger,
                saturation: self.survival.saturation,
                exhaustion: self.survival.exhaustion,
                air_ticks: self.survival.air_ticks,
                game_mode: self.survival.game_mode,
            },
            companions,
            entities: self.entities.to_save_states(),
            beacons,
            camp_stockpile: self.camp_stockpile.clone(),
            dropped_items: self.dropped_items.to_save_states(),
            keep_inventory: self.keep_inventory,
            day_time_ticks: self.day_time_ticks,
            weather: self.weather.as_str().to_string(),
            weather_remaining_ticks: self.weather_remaining_ticks,
            do_weather_cycle: self.do_weather_cycle,
        }
    }

    pub fn effective_daylight_factor(&self) -> f32 {
        let base = daylight_factor_for_time(self.day_time_ticks);
        let atten = 1.0 - self.rain_strength * 0.25 - self.thunder_strength * 0.20;
        (base * atten).clamp(0.14, 1.0)
    }

    pub fn set_weather(&mut self, weather: WeatherKind, duration_sec: Option<u32>) {
        self.weather = weather;
        let wcfg = &self.registry.visual_profile.weather;
        let secs = duration_sec.unwrap_or_else(|| match weather {
            WeatherKind::Clear => wcfg.clear_duration_sec.max(10),
            WeatherKind::Rain | WeatherKind::Thunder => wcfg.rain_duration_sec.max(10),
        });
        self.weather_remaining_ticks = u64::from(secs) * 20;
        if matches!(weather, WeatherKind::Thunder) {
            self.lightning_cooldown_ticks = self.lightning_cooldown_ticks.min(40);
        } else {
            self.lightning_flash = 0.0;
            self.lightning_pos = None;
        }
        self.snapshot_dirty = true;
    }

    fn tick_weather(&mut self) {
        let wcfg = self.registry.visual_profile.weather.clone();
        if !wcfg.enabled {
            if self.weather != WeatherKind::Clear
                || self.rain_strength > 0.0
                || self.thunder_strength > 0.0
            {
                self.weather = WeatherKind::Clear;
                self.rain_strength = 0.0;
                self.thunder_strength = 0.0;
                self.lightning_flash = 0.0;
                self.lightning_pos = None;
                self.snapshot_dirty = true;
            }
            return;
        }

        if self.do_weather_cycle {
            if self.weather_remaining_ticks > 0 {
                self.weather_remaining_ticks -= 1;
            }
            if self.weather_remaining_ticks == 0 {
                let next = match self.weather {
                    WeatherKind::Clear => {
                        let roll = (self.random_tick_rng.next_u64() % 1000) as f32 / 1000.0;
                        if roll < wcfg.thunder_chance {
                            WeatherKind::Thunder
                        } else {
                            WeatherKind::Rain
                        }
                    }
                    WeatherKind::Rain | WeatherKind::Thunder => WeatherKind::Clear,
                };
                let base_sec = match next {
                    WeatherKind::Clear => wcfg.clear_duration_sec.max(10),
                    WeatherKind::Rain | WeatherKind::Thunder => wcfg.rain_duration_sec.max(10),
                };
                // Randomize cycle length ±30% for organic Minecraft-like rhythm.
                let jitter_pct = 70 + (self.random_tick_rng.next_u64() % 61) as u32;
                let secs = ((u64::from(base_sec) * u64::from(jitter_pct)) / 100).max(10) as u32;
                self.set_weather(next, Some(secs));
            }
        }

        let target_rain = match self.weather {
            WeatherKind::Clear => 0.0,
            WeatherKind::Rain | WeatherKind::Thunder => 1.0,
        };
        let target_thunder = match self.weather {
            WeatherKind::Thunder => 1.0,
            WeatherKind::Clear | WeatherKind::Rain => 0.0,
        };
        let prev_rain = self.rain_strength;
        let prev_thunder = self.thunder_strength;
        let prev_flash = self.lightning_flash;

        self.rain_strength = step_toward(self.rain_strength, target_rain, 0.0125);
        self.thunder_strength = step_toward(self.thunder_strength, target_thunder, 0.015);

        if self.lightning_flash > 0.0 {
            self.lightning_flash = (self.lightning_flash - 0.18).max(0.0);
            if self.lightning_flash == 0.0 {
                self.lightning_pos = None;
            }
        }
        if self.thunder_strength > 0.5 && wcfg.lightning_enabled {
            if self.lightning_cooldown_ticks > 0 {
                self.lightning_cooldown_ticks -= 1;
            } else {
                let angle =
                    (self.random_tick_rng.next_u64() % 360) as f32 * std::f32::consts::TAU / 360.0;
                let dist = 24.0 + (self.random_tick_rng.next_u64() % 30) as f32;
                self.lightning_pos = Some([
                    self.player_pos[0] + angle.cos() * dist,
                    self.player_pos[1],
                    self.player_pos[2] + angle.sin() * dist,
                ]);
                self.lightning_flash = 1.0;
                self.lightning_cooldown_ticks =
                    140 + (self.random_tick_rng.next_u64() % 220) as u32;
            }
        }

        if (self.rain_strength - prev_rain).abs() > 0.0001
            || (self.thunder_strength - prev_thunder).abs() > 0.0001
            || (self.lightning_flash - prev_flash).abs() > 0.0001
        {
            self.snapshot_dirty = true;
        }
    }
}

fn step_toward(cur: f32, target: f32, max_delta: f32) -> f32 {
    if (target - cur).abs() <= max_delta {
        target
    } else if target > cur {
        cur + max_delta
    } else {
        cur - max_delta
    }
}

fn add_item_stack_exact(
    inv: &mut Vec<ItemStack>,
    registry: &GameDataRegistry,
    mut stack: ItemStack,
) {
    if stack.count == 0 {
        return;
    }
    let max_stack = registry
        .item_by_id(stack.item.as_str())
        .map(|d| d.max_stack)
        .unwrap_or(64)
        .max(1);
    for slot in inv.iter_mut() {
        if slot.can_stack_with(&stack) && slot.count < max_stack {
            let room = max_stack - slot.count;
            let add = room.min(stack.count);
            slot.count += add;
            stack.count -= add;
            if stack.count == 0 {
                return;
            }
        }
    }
    while stack.count > 0 {
        let take = stack.count.min(max_stack);
        let mut part = stack.clone();
        part.count = take;
        inv.push(part);
        stack.count -= take;
    }
}

fn voxel_to_chunk_pos(pos: [f32; 3]) -> ChunkPos {
    let (cpos, _) = world_to_chunk_and_local(WorldVoxelPos::new(
        pos[0].floor() as i32,
        pos[1].floor() as i32,
        pos[2].floor() as i32,
    ));
    cpos
}

fn add_item_stack(inv: &mut Vec<ItemStack>, key: &str, count: u16) {
    if count == 0 {
        return;
    }
    let Ok(rid) = ResourceId::parse(key) else {
        return;
    };
    let candidate = ItemStack::new(rid.clone(), count);
    if let Some(slot) = inv.iter_mut().find(|s| s.can_stack_with(&candidate)) {
        slot.count = slot.count.saturating_add(count);
    } else {
        inv.push(candidate);
    }
}

fn consume_item_stack(inv: &mut Vec<ItemStack>, key: &str, count: u16) -> bool {
    let Ok(rid) = ResourceId::parse(key) else {
        return false;
    };
    let have: u16 = inv
        .iter()
        .filter(|s| s.item == rid && s.components.is_empty())
        .map(|s| s.count)
        .sum();
    if have < count {
        return false;
    }
    let mut rem = count;
    let mut i = 0;
    while i < inv.len() && rem > 0 {
        if inv[i].item == rid && inv[i].components.is_empty() {
            if inv[i].count <= rem {
                rem -= inv[i].count;
                inv.remove(i);
                continue;
            } else {
                inv[i].count -= rem;
                rem = 0;
            }
        }
        i += 1;
    }
    true
}

fn count_matching(
    inv: &[ItemStack],
    reg: &GameDataRegistry,
    ing: &voxel_schema::RecipeIngredient,
) -> u16 {
    inv.iter()
        .filter(|s| reg.ingredient_matches(ing, s.item.as_str()))
        .map(|s| s.count)
        .sum()
}

fn consume_matching(
    inv: &mut Vec<ItemStack>,
    reg: &GameDataRegistry,
    ing: &voxel_schema::RecipeIngredient,
    count: u16,
) {
    let mut rem = count;
    let mut i = 0;
    while i < inv.len() && rem > 0 {
        if reg.ingredient_matches(ing, inv[i].item.as_str()) {
            if inv[i].count <= rem {
                rem -= inv[i].count;
                inv.remove(i);
                continue;
            } else {
                inv[i].count -= rem;
                rem = 0;
            }
        }
        i += 1;
    }
}

fn set_voxel(
    dw: &mut DimensionWorld,
    dim: &DimensionId,
    x: i32,
    y: i32,
    z: i32,
    block_id: u16,
) -> ServerPacket {
    let wpos = WorldVoxelPos::new(x, y, z);
    let (cpos, local) = world_to_chunk_and_local(wpos);
    let arc_chunk = dw
        .chunks
        .entry(cpos)
        .or_insert_with(|| Arc::new(ChunkData::new(cpos)));
    let chunk_mut = Arc::make_mut(arc_chunk);
    let idx = ChunkData::voxel_index(local.x as usize, local.y as usize, local.z as usize) as u16;
    chunk_mut.set(
        local.x as usize,
        local.y as usize,
        local.z as usize,
        block_id,
    );
    chunk_mut.clear_state_meta(idx);
    dw.dirty_storage.insert(cpos);
    dw.dirty_light_urgent.insert(cpos);
    dw.fluid_scheduler.enqueue_around(wpos);
    ServerPacket::BlockDelta {
        pos: DimChunkPos::new(dim.clone(), cpos),
        local,
        block_id,
    }
}

fn break_voxel(
    registry: &GameDataRegistry,
    dim: &DimensionId,
    dw: &mut DimensionWorld,
    x: i32,
    y: i32,
    z: i32,
) -> Option<(String, Option<String>, ServerPacket)> {
    let wpos = WorldVoxelPos::new(x, y, z);
    let (cpos, local) = world_to_chunk_and_local(wpos);
    let arc_chunk = dw.chunks.get_mut(&cpos)?;
    let old_id = arc_chunk.get(local.x as usize, local.y as usize, local.z as usize);
    let air_id = registry.block_id("air").unwrap_or(0);
    if old_id == air_id {
        return None;
    }
    let block_key = registry
        .block(old_id)
        .map(|b| b.key.clone())
        .unwrap_or_else(|| "stone".to_string());
    let drop_item = registry.block(old_id).and_then(|b| b.drop_item.clone());
    let chunk_mut = Arc::make_mut(arc_chunk);
    let idx = ChunkData::voxel_index(local.x as usize, local.y as usize, local.z as usize) as u16;
    chunk_mut.set(local.x as usize, local.y as usize, local.z as usize, air_id);
    chunk_mut.clear_state_meta(idx);
    dw.dirty_storage.insert(cpos);
    dw.dirty_light_urgent.insert(cpos);
    dw.fluid_scheduler.enqueue_around(wpos);
    Some((
        block_key,
        drop_item,
        ServerPacket::BlockDelta {
            pos: DimChunkPos::new(dim.clone(), cpos),
            local,
            block_id: air_id,
        },
    ))
}

struct ServerWorldAccess<'a> {
    registry: &'a GameDataRegistry,
    dim: &'a DimensionId,
    dw: &'a mut DimensionWorld,
    camp_stockpile: &'a mut Vec<ItemStack>,
    deltas: &'a mut Vec<ServerPacket>,
}

impl<'a> WorldAccess for ServerWorldAccess<'a> {
    fn is_solid(&self, x: i32, y: i32, z: i32) -> bool {
        let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
        let Some(chunk) = self.dw.chunks.get(&cpos) else {
            return false;
        };
        let id = chunk.get(local.x as usize, local.y as usize, local.z as usize);
        self.registry.block(id).is_some_and(|b| b.solid)
    }

    fn block_key(&self, x: i32, y: i32, z: i32) -> Option<&str> {
        let (cpos, local) = world_to_chunk_and_local(WorldVoxelPos::new(x, y, z));
        let chunk = self.dw.chunks.get(&cpos)?;
        let id = chunk.get(local.x as usize, local.y as usize, local.z as usize);
        self.registry.block(id).map(|b| b.key.as_str())
    }

    fn break_block_for_companion(&mut self, x: i32, y: i32, z: i32) -> Option<String> {
        let (_block_key, drop_item, delta) =
            break_voxel(self.registry, self.dim, self.dw, x, y, z)?;
        self.deltas.push(delta);
        drop_item
    }

    fn deposit_to_camp(&mut self, item_key: String, count: u16) {
        add_item_stack(self.camp_stockpile, &item_key, count);
    }
}
