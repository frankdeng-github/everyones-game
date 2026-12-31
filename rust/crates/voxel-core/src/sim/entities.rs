use std::collections::HashMap;

use crate::phys::{sweep_aabb, Aabb};
use crate::DimensionId;
use crate::{CombatEvent, EntitySnapshot};
use voxel_schema::{
    EntityAiProfile, EntityCategory, EntityDef, EntityFaction, EntitySaveState, GameDataRegistry,
    MapMarkerDef, MapMarkerKind, WorldPresetDef,
};

const GRAVITY: f32 = 20.0;
const MAX_FALL_SPEED: f32 = 30.0;
const NATURAL_SPAWN_INTERVAL_TICKS: u64 = 40;
const MAX_ALIVE_ENTITIES: usize = 24;
const DESPAWN_DISTANCE: f32 = 64.0;
const DEFAULT_AGGRO_RANGE: f32 = 12.0;
const ENTITY_HURT_INVULN_TICKS: u8 = 10;

#[derive(Debug, Clone)]
pub struct SplitMix64 {
    state: u64,
}

impl SplitMix64 {
    pub fn new(seed: u64) -> Self {
        Self { state: seed }
    }

    pub fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_add(0x9e37_79b9_7f4a_7c15);
        let mut z = self.state;
        z = (z ^ (z >> 30)).wrapping_mul(0xbf58_476d_1ce4_e5b9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94d0_49bb_1331_11eb);
        z ^ (z >> 31)
    }

    pub fn next_f32(&mut self) -> f32 {
        ((self.next_u64() >> 40) as f32) / ((1u64 << 24) as f32)
    }

    pub fn range_f32(&mut self, min: f32, max: f32) -> f32 {
        min + (max - min) * self.next_f32()
    }

    pub fn range_i32(&mut self, min: i32, max: i32) -> i32 {
        if min >= max {
            return min;
        }
        let span = (max - min + 1) as u64;
        min + (self.next_u64() % span) as i32
    }

    pub fn range_u16(&mut self, min: u16, max: u16) -> u16 {
        if min >= max {
            return min;
        }
        let span = (max - min + 1) as u64;
        min + (self.next_u64() % span) as u16
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum EntityAiState {
    Idle,
    Wander,
    Flee,
    Patrol,
    Chase,
    Attack,
}

impl EntityAiState {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Idle => "idle",
            Self::Wander => "wander",
            Self::Flee => "flee",
            Self::Patrol => "patrol",
            Self::Chase => "chase",
            Self::Attack => "attack",
        }
    }
}

#[derive(Debug, Clone)]
pub struct EntityInstance {
    pub id: u32,
    pub entity_key: String,
    pub dimension: DimensionId,
    pub pos: [f32; 3],
    pub vel: [f32; 3],
    pub yaw: f32,
    pub hp: f32,
    pub max_hp: f32,
    pub ai_state: EntityAiState,
    pub hurt_flash_ticks: u8,
    pub hurt_invuln_ticks: u8,
    pub last_hurt_damage: f32,
    pub attack_cooldown: f32,
    pub flee_timer: f32,
    pub aggro_target_player: bool,
    pub wander_target: Option<[f32; 3]>,
    pub wander_timer: f32,
    pub home_pos: [f32; 3],
    pub marker_id: Option<String>,
    pub on_ground: bool,
}

pub struct WorldPhysicsView<'a> {
    pub is_solid: &'a dyn Fn(i32, i32, i32) -> bool,
    pub is_chunk_loaded: &'a dyn Fn(i32, i32) -> bool,
    pub ground_y_at: &'a dyn Fn(i32, i32) -> Option<f32>,
    pub biome_at: &'a dyn Fn(i32, i32) -> Option<String>,
    pub light_at: &'a dyn Fn(i32, i32, i32) -> u8,
}

pub struct EntityTickResult {
    pub player_damage: f32,
    pub player_knockback: Option<[f32; 3]>,
    pub combat_events: Vec<CombatEvent>,
    pub changed: bool,
}

pub struct HitEntityResult {
    pub entity_id: u32,
    pub entity_key: String,
    pub killed: bool,
    pub drops: Vec<(String, u16)>,
    pub events: Vec<CombatEvent>,
}

pub struct EntityManager {
    pub entities: Vec<EntityInstance>,
    next_id: u32,
    rng: SplitMix64,
    marker_respawn_timers: HashMap<String, f32>,
    spawned_npc_markers: HashMap<String, bool>,
}

impl EntityManager {
    pub fn new(seed: u64) -> Self {
        Self {
            entities: Vec::new(),
            next_id: 1,
            rng: SplitMix64::new(seed ^ 0x517c_c1b7_2722_0a95),
            marker_respawn_timers: HashMap::new(),
            spawned_npc_markers: HashMap::new(),
        }
    }

    pub fn spawn_entity(
        &mut self,
        registry: &GameDataRegistry,
        entity_key: &str,
        dimension: DimensionId,
        pos: [f32; 3],
        marker_id: Option<String>,
        home_pos: Option<[f32; 3]>,
    ) -> Option<u32> {
        let def = registry.entity_by_id(entity_key)?;
        let id = self.next_id;
        self.next_id = self.next_id.saturating_add(1);
        let hp = def.max_hp.max(1.0);
        let home = home_pos.unwrap_or(pos);
        let ai_state = match def.resolved_ai_profile() {
            EntityAiProfile::StaticNpc => EntityAiState::Idle,
            EntityAiProfile::WanderFlee => EntityAiState::Wander,
            EntityAiProfile::GuardRetaliate | EntityAiProfile::PatrolChaseMelee => {
                EntityAiState::Patrol
            }
            _ => EntityAiState::Idle,
        };
        self.entities.push(EntityInstance {
            id,
            entity_key: def.key.clone(),
            dimension,
            pos,
            vel: [0.0, 0.0, 0.0],
            yaw: 0.0,
            hp,
            max_hp: hp,
            ai_state,
            hurt_flash_ticks: 0,
            hurt_invuln_ticks: 0,
            last_hurt_damage: 0.0,
            attack_cooldown: 0.0,
            flee_timer: 0.0,
            aggro_target_player: false,
            wander_target: None,
            wander_timer: self.rng.range_f32(0.5, 3.0),
            home_pos: home,
            marker_id,
            on_ground: false,
        });
        Some(id)
    }

    pub fn load_from_save(&mut self, registry: &GameDataRegistry, saved: &[EntitySaveState]) {
        self.entities.clear();
        let mut max_id = 0u32;
        for s in saved {
            let Some(def) = registry.entity_by_id(&s.entity_key) else {
                continue;
            };
            let dim = DimensionId::parse(s.dimension.as_str())
                .unwrap_or_else(|_| DimensionId::overworld());
            max_id = max_id.max(s.id);
            if let Some(mid) = &s.marker_id {
                if def.resolved_category() == EntityCategory::Npc {
                    self.spawned_npc_markers.insert(mid.clone(), true);
                }
            }
            self.entities.push(EntityInstance {
                id: s.id,
                entity_key: s.entity_key.clone(),
                dimension: dim,
                pos: s.position,
                vel: [0.0, 0.0, 0.0],
                yaw: 0.0,
                hp: s.hp.clamp(0.1, def.max_hp.max(1.0)),
                max_hp: def.max_hp.max(1.0),
                ai_state: EntityAiState::Idle,
                hurt_flash_ticks: 0,
                hurt_invuln_ticks: 0,
                last_hurt_damage: 0.0,
                attack_cooldown: 0.0,
                flee_timer: 0.0,
                aggro_target_player: false,
                wander_target: None,
                wander_timer: self.rng.range_f32(0.5, 3.0),
                home_pos: s.home_pos,
                marker_id: s.marker_id.clone(),
                on_ground: false,
            });
        }
        self.next_id = max_id.saturating_add(1).max(1);
    }

    pub fn to_save_states(&self) -> Vec<EntitySaveState> {
        self.entities
            .iter()
            .map(|e| EntitySaveState {
                id: e.id,
                entity_key: e.entity_key.clone(),
                dimension: voxel_schema::ResourceId::parse(e.dimension.as_str())
                    .unwrap_or_else(|_| DimensionId::overworld().resource_id().clone()),
                position: e.pos,
                hp: e.hp,
                marker_id: e.marker_id.clone(),
                home_pos: e.home_pos,
            })
            .collect()
    }

    pub fn kill_non_npc_mobs(&mut self, registry: &GameDataRegistry) -> usize {
        let before = self.entities.len();
        self.entities.retain(|e| {
            registry
                .entity_by_id(&e.entity_key)
                .map(|d| {
                    matches!(
                        d.resolved_category(),
                        EntityCategory::Npc | EntityCategory::Companion | EntityCategory::Player
                    )
                })
                .unwrap_or(false)
        });
        before.saturating_sub(self.entities.len())
    }

    pub fn get(&self, id: u32) -> Option<&EntityInstance> {
        self.entities.iter().find(|e| e.id == id)
    }

    pub fn snapshots(
        &self,
        registry: &GameDataRegistry,
        dimension: DimensionId,
    ) -> Vec<EntitySnapshot> {
        self.entities
            .iter()
            .filter(|e| e.dimension == dimension)
            .filter_map(|e| {
                let def = registry.entity_by_id(&e.entity_key)?;
                Some(EntitySnapshot {
                    id: e.id,
                    entity_key: e.entity_key.clone(),
                    name: def.name.clone(),
                    category: format!("{:?}", def.resolved_category()).to_lowercase(),
                    faction: format!("{:?}", def.resolved_faction()).to_lowercase(),
                    sprite: def.resolved_sprite().to_string(),
                    visual_type: def.visual_type.as_str().to_string(),
                    model: def.resolved_model().to_string(),
                    x: e.pos[0],
                    y: e.pos[1],
                    z: e.pos[2],
                    yaw: e.yaw,
                    width: def.width,
                    height: def.height,
                    hp: e.hp,
                    max_hp: e.max_hp,
                    state: e.ai_state.as_str().to_string(),
                    hurt_flash_ticks: e.hurt_flash_ticks,
                })
            })
            .collect()
    }

    #[allow(clippy::too_many_arguments)]
    pub fn tick(
        &mut self,
        dt: f32,
        tick_count: u64,
        dimension: DimensionId,
        player_pos: [f32; 3],
        player_creative: bool,
        registry: &GameDataRegistry,
        preset: Option<&WorldPresetDef>,
        world: &WorldPhysicsView<'_>,
    ) -> EntityTickResult {
        let mut result = EntityTickResult {
            player_damage: 0.0,
            player_knockback: None,
            combat_events: Vec::new(),
            changed: false,
        };

        // 1. Update marker respawn timers & spawn markers
        for timer in self.marker_respawn_timers.values_mut() {
            if *timer > 0.0 {
                *timer = (*timer - dt).max(0.0);
            }
        }
        if let Some(preset_def) = preset {
            self.process_markers(
                dimension.clone(),
                registry,
                &preset_def.markers,
                world,
                &mut result,
            );
        }

        // 2. Natural biome ecosystem spawning every 40 ticks
        if tick_count.is_multiple_of(NATURAL_SPAWN_INTERVAL_TICKS) {
            let alive_in_dim = self
                .entities
                .iter()
                .filter(|e| e.dimension == dimension)
                .count();
            if alive_in_dim < MAX_ALIVE_ENTITIES {
                self.try_natural_spawn(dimension.clone(), player_pos, registry, world, &mut result);
            }
        }

        // 3. Despawn non-marker wild entities > 64 blocks from player
        let despawn_sq = DESPAWN_DISTANCE * DESPAWN_DISTANCE;
        let before_len = self.entities.len();
        self.entities.retain(|e| {
            if e.dimension != dimension || e.marker_id.is_some() {
                return true;
            }
            let dx = e.pos[0] - player_pos[0];
            let dz = e.pos[2] - player_pos[2];
            (dx * dx + dz * dz) <= despawn_sq
        });
        if self.entities.len() != before_len {
            result.changed = true;
        }

        // 4. Update AI & physics for all entities in active dimension
        for i in 0..self.entities.len() {
            if self.entities[i].dimension != dimension {
                continue;
            }
            let Some(def) = registry.entity_by_id(&self.entities[i].entity_key) else {
                continue;
            };
            let chunk_x = (self.entities[i].pos[0].floor() as i32).div_euclid(16);
            let chunk_z = (self.entities[i].pos[2].floor() as i32).div_euclid(16);
            if !(world.is_chunk_loaded)(chunk_x, chunk_z) {
                continue;
            }

            if self.entities[i].hurt_flash_ticks > 0 {
                self.entities[i].hurt_flash_ticks -= 1;
            }
            if self.entities[i].hurt_invuln_ticks > 0 {
                self.entities[i].hurt_invuln_ticks -= 1;
                if self.entities[i].hurt_invuln_ticks == 0 {
                    self.entities[i].last_hurt_damage = 0.0;
                }
            }
            if self.entities[i].attack_cooldown > 0.0 {
                self.entities[i].attack_cooldown = (self.entities[i].attack_cooldown - dt).max(0.0);
            }
            if self.entities[i].flee_timer > 0.0 {
                self.entities[i].flee_timer = (self.entities[i].flee_timer - dt).max(0.0);
            }

            let ai_profile = def.resolved_ai_profile();
            let mut move_dir = [0.0f32; 2];
            let mut speed = def.move_speed;

            let dx_p = player_pos[0] - self.entities[i].pos[0];
            let dy_p = player_pos[1] - self.entities[i].pos[1];
            let dz_p = player_pos[2] - self.entities[i].pos[2];
            let dist_sq_p = dx_p * dx_p + dy_p * dy_p + dz_p * dz_p;
            let dist_p = dist_sq_p.sqrt();

            match ai_profile {
                EntityAiProfile::StaticNpc => {
                    self.entities[i].ai_state = EntityAiState::Idle;
                    if dist_p <= 12.0 && dist_p > 0.01 {
                        self.entities[i].yaw = dx_p.atan2(dz_p);
                    }
                    speed = 0.0;
                }
                EntityAiProfile::WanderFlee => {
                    if self.entities[i].flee_timer > 0.0 {
                        self.entities[i].ai_state = EntityAiState::Flee;
                        if dist_p > 0.01 {
                            move_dir = [-dx_p / dist_p, -dz_p / dist_p];
                            speed *= 1.35;
                        }
                    } else {
                        self.entities[i].ai_state = EntityAiState::Wander;
                        move_dir = self.update_wander(i, dt, 8.0);
                    }
                }
                EntityAiProfile::GuardRetaliate => {
                    if self.entities[i].aggro_target_player && !player_creative {
                        if dist_p > 24.0 {
                            self.entities[i].aggro_target_player = false;
                            self.entities[i].ai_state = EntityAiState::Patrol;
                            move_dir = self.update_wander(i, dt, 6.0);
                        } else if dist_p <= def.attack_range {
                            self.entities[i].ai_state = EntityAiState::Attack;
                            speed = 0.0;
                            self.try_melee_player(i, def, player_pos, &mut result);
                        } else {
                            self.entities[i].ai_state = EntityAiState::Chase;
                            if dist_p > 0.01 {
                                move_dir = [dx_p / dist_p, dz_p / dist_p];
                            }
                        }
                    } else {
                        self.entities[i].ai_state = EntityAiState::Patrol;
                        move_dir = self.update_wander(i, dt, 6.0);
                    }
                }
                EntityAiProfile::PatrolChaseMelee => {
                    let aggro_r = if def.aggro_range > 0.0 {
                        def.aggro_range
                    } else {
                        DEFAULT_AGGRO_RANGE
                    };
                    if !player_creative && dist_p <= def.attack_range {
                        self.entities[i].ai_state = EntityAiState::Attack;
                        speed = 0.0;
                        self.try_melee_player(i, def, player_pos, &mut result);
                    } else if !player_creative && dist_p <= aggro_r {
                        self.entities[i].ai_state = EntityAiState::Chase;
                        if dist_p > 0.01 {
                            move_dir = [dx_p / dist_p, dz_p / dist_p];
                        }
                    } else {
                        self.entities[i].ai_state = EntityAiState::Patrol;
                        move_dir = self.update_wander(i, dt, 8.0);
                    }
                }
                _ => {
                    speed = 0.0;
                }
            }

            if move_dir[0].abs() > 0.01 || move_dir[1].abs() > 0.01 {
                self.entities[i].yaw = move_dir[0].atan2(move_dir[1]);
            }

            // Apply horizontal velocity + knockback decay + gravity
            let vx = move_dir[0] * speed + self.entities[i].vel[0];
            let vz = move_dir[1] * speed + self.entities[i].vel[2];
            self.entities[i].vel[0] *= (1.0 - 10.0 * dt).max(0.0);
            self.entities[i].vel[2] *= (1.0 - 10.0 * dt).max(0.0);

            self.entities[i].vel[1] = (self.entities[i].vel[1] - GRAVITY * dt).max(-MAX_FALL_SPEED);

            let delta = [vx * dt, self.entities[i].vel[1] * dt, vz * dt];
            let aabb = Aabb::from_foot_center(
                self.entities[i].pos[0],
                self.entities[i].pos[1],
                self.entities[i].pos[2],
                def.width,
                def.height,
            );
            let sweep = sweep_aabb(aabb, delta, |x, y, z| (world.is_solid)(x, y, z));
            let mut new_min = sweep.min;
            let mut on_ground = sweep.on_ground;

            // Step-up 1 block if blocked horizontally while on ground
            if (sweep.collided_x || sweep.collided_z) && (self.entities[i].on_ground || on_ground) {
                let step_up =
                    sweep_aabb(aabb, [0.0, 1.05, 0.0], |x, y, z| (world.is_solid)(x, y, z));
                if !step_up.collided_y {
                    let up_aabb = Aabb::new(
                        step_up.min,
                        [
                            step_up.min[0] + def.width,
                            step_up.min[1] + def.height,
                            step_up.min[2] + def.width,
                        ],
                    );
                    let horiz = sweep_aabb(up_aabb, [delta[0], 0.0, delta[2]], |x, y, z| {
                        (world.is_solid)(x, y, z)
                    });
                    let horiz_aabb = Aabb::new(
                        horiz.min,
                        [
                            horiz.min[0] + def.width,
                            horiz.min[1] + def.height,
                            horiz.min[2] + def.width,
                        ],
                    );
                    let down = sweep_aabb(horiz_aabb, [0.0, -1.05, 0.0], |x, y, z| {
                        (world.is_solid)(x, y, z)
                    });
                    new_min = down.min;
                    on_ground = down.on_ground;
                }
            }

            if sweep.collided_y && self.entities[i].vel[1] < 0.0 {
                self.entities[i].vel[1] = 0.0;
            }
            self.entities[i].on_ground = on_ground;
            let half = def.width * 0.5;
            self.entities[i].pos = [new_min[0] + half, new_min[1], new_min[2] + half];
            result.changed = true;
        }

        result
    }

    fn update_wander(&mut self, idx: usize, dt: f32, radius: f32) -> [f32; 2] {
        self.entities[idx].wander_timer -= dt;
        if self.entities[idx].wander_timer <= 0.0 || self.entities[idx].wander_target.is_none() {
            self.entities[idx].wander_timer = self.rng.range_f32(2.0, 5.0);
            let angle = self.rng.range_f32(0.0, std::f32::consts::TAU);
            let dist = self.rng.range_f32(1.5, radius);
            let tx = self.entities[idx].home_pos[0] + angle.cos() * dist;
            let tz = self.entities[idx].home_pos[2] + angle.sin() * dist;
            self.entities[idx].wander_target = Some([tx, self.entities[idx].home_pos[1], tz]);
        }
        if let Some(target) = self.entities[idx].wander_target {
            let dx = target[0] - self.entities[idx].pos[0];
            let dz = target[2] - self.entities[idx].pos[2];
            let d = (dx * dx + dz * dz).sqrt();
            if d > 0.4 {
                return [dx / d, dz / d];
            }
        }
        [0.0, 0.0]
    }

    fn try_melee_player(
        &mut self,
        idx: usize,
        def: &EntityDef,
        player_pos: [f32; 3],
        result: &mut EntityTickResult,
    ) {
        if self.entities[idx].attack_cooldown > 0.0 {
            return;
        }
        let dmg = def.attack_damage.max(0.0);
        self.entities[idx].attack_cooldown = def.attack_cooldown.max(0.2);
        if dmg > 0.0 {
            result.player_damage += dmg;
            let dx = player_pos[0] - self.entities[idx].pos[0];
            let dz = player_pos[2] - self.entities[idx].pos[2];
            let len = (dx * dx + dz * dz).sqrt();
            let (kx, kz) = if len > 0.01 {
                (dx / len * 6.5, dz / len * 6.5)
            } else {
                (0.0, 6.5)
            };
            result.player_knockback = Some([kx, 4.2, kz]);
            result.combat_events.push(CombatEvent {
                kind: "entity_hit_player".to_string(),
                attacker_id: Some(self.entities[idx].id),
                target_id: Some(0),
                damage: dmg,
                target_pos: player_pos,
                message: format!("{} hit player for {:.1} damage", def.name, dmg),
            });
            result.changed = true;
        }
    }

    fn process_markers(
        &mut self,
        dimension: DimensionId,
        registry: &GameDataRegistry,
        markers: &[MapMarkerDef],
        world: &WorldPhysicsView<'_>,
        result: &mut EntityTickResult,
    ) {
        if dimension != DimensionId::overworld() {
            return;
        }
        for marker in markers {
            match marker.kind {
                MapMarkerKind::Npc
                | MapMarkerKind::MonsterNest
                | MapMarkerKind::CreatureHabitat => {}
                _ => continue,
            }
            let Some(entity_key) = marker.entity_key.as_deref() else {
                continue;
            };
            let cx = marker.x.div_euclid(16);
            let cz = marker.z.div_euclid(16);
            if !(world.is_chunk_loaded)(cx, cz) {
                continue;
            }

            if marker.kind == MapMarkerKind::Npc {
                if self
                    .spawned_npc_markers
                    .get(&marker.id)
                    .copied()
                    .unwrap_or(false)
                {
                    continue;
                }
                let already_exists = self
                    .entities
                    .iter()
                    .any(|e| e.marker_id.as_deref() == Some(marker.id.as_str()));
                if already_exists {
                    self.spawned_npc_markers.insert(marker.id.clone(), true);
                    continue;
                }
                let y = marker
                    .y_override
                    .map(|v| v as f32)
                    .or_else(|| (world.ground_y_at)(marker.x, marker.z))
                    .unwrap_or(64.0);
                let pos = [marker.x as f32 + 0.5, y, marker.z as f32 + 0.5];
                if self
                    .spawn_entity(
                        registry,
                        entity_key,
                        dimension.clone(),
                        pos,
                        Some(marker.id.clone()),
                        Some(pos),
                    )
                    .is_some()
                {
                    self.spawned_npc_markers.insert(marker.id.clone(), true);
                    result.changed = true;
                }
                continue;
            }

            // MonsterNest or CreatureHabitat
            let alive_count = self
                .entities
                .iter()
                .filter(|e| e.marker_id.as_deref() == Some(marker.id.as_str()))
                .count();
            if alive_count >= marker.count as usize {
                continue;
            }
            let timer = self
                .marker_respawn_timers
                .get(&marker.id)
                .copied()
                .unwrap_or(0.0);
            if timer > 0.0 {
                continue;
            }

            let radius = marker.radius.max(1) as i32;
            let sx = marker.x + self.rng.range_i32(-radius, radius);
            let sz = marker.z + self.rng.range_i32(-radius, radius);
            let scx = sx.div_euclid(16);
            let scz = sz.div_euclid(16);
            if !(world.is_chunk_loaded)(scx, scz) {
                continue;
            }
            let Some(sy) = (world.ground_y_at)(sx, sz) else {
                continue;
            };
            let pos = [sx as f32 + 0.5, sy, sz as f32 + 0.5];
            let home = [marker.x as f32 + 0.5, sy, marker.z as f32 + 0.5];
            if self
                .spawn_entity(
                    registry,
                    entity_key,
                    dimension.clone(),
                    pos,
                    Some(marker.id.clone()),
                    Some(home),
                )
                .is_some()
            {
                result.changed = true;
            }
        }
    }

    fn try_natural_spawn(
        &mut self,
        dimension: DimensionId,
        player_pos: [f32; 3],
        registry: &GameDataRegistry,
        world: &WorldPhysicsView<'_>,
        result: &mut EntityTickResult,
    ) {
        let angle = self.rng.range_f32(0.0, std::f32::consts::TAU);
        let dist = self.rng.range_f32(16.0, 40.0);
        let sx = (player_pos[0] + angle.cos() * dist).floor() as i32;
        let sz = (player_pos[2] + angle.sin() * dist).floor() as i32;
        let cx = sx.div_euclid(16);
        let cz = sz.div_euclid(16);
        if !(world.is_chunk_loaded)(cx, cz) {
            return;
        }
        let Some(_sy) = (world.ground_y_at)(sx, sz) else {
            return;
        };
        let Some(biome_key) = (world.biome_at)(sx, sz) else {
            return;
        };

        let mut candidates: Vec<(&EntityDef, u16)> = Vec::new();
        let mut total_weight = 0u32;
        for def in &registry.entities {
            let Some(rules) = &def.spawn_rules else {
                continue;
            };
            if !rules.biomes.is_empty() && !rules.biomes.iter().any(|b| b == &biome_key) {
                continue;
            }
            let nearby_count = self
                .entities
                .iter()
                .filter(|e| {
                    e.dimension == dimension
                        && e.entity_key == def.key
                        && (e.pos[0] - sx as f32).abs() <= 48.0
                        && (e.pos[2] - sz as f32).abs() <= 48.0
                })
                .count();
            if nearby_count >= rules.max_nearby as usize {
                continue;
            }
            let w = rules.weight.max(1);
            total_weight += w as u32;
            candidates.push((def, w));
        }

        if candidates.is_empty() || total_weight == 0 {
            return;
        }

        let mut roll = (self.rng.next_u64() % total_weight as u64) as u32;
        let mut chosen = candidates[0].0;
        for (def, w) in candidates {
            if roll < w as u32 {
                chosen = def;
                break;
            }
            roll -= w as u32;
        }

        let rules = chosen.spawn_rules.as_ref().unwrap();
        let group_size =
            self.rng
                .range_u16(rules.min_group as u16, rules.max_group as u16) as usize;
        let alive_in_dim = self
            .entities
            .iter()
            .filter(|e| e.dimension == dimension)
            .count();
        let to_spawn = group_size.min(MAX_ALIVE_ENTITIES.saturating_sub(alive_in_dim));

        for _ in 0..to_spawn {
            let ox = sx + self.rng.range_i32(-2, 2);
            let oz = sz + self.rng.range_i32(-2, 2);
            if !(world.is_chunk_loaded)(ox.div_euclid(16), oz.div_euclid(16)) {
                continue;
            }
            let Some(oy) = (world.ground_y_at)(ox, oz) else {
                continue;
            };
            if chosen.resolved_faction() == EntityFaction::Hostile
                && (world.light_at)(ox, oy.floor() as i32, oz) > 7
            {
                continue;
            }
            let pos = [ox as f32 + 0.5, oy, oz as f32 + 0.5];
            if self
                .spawn_entity(
                    registry,
                    &chosen.key,
                    dimension.clone(),
                    pos,
                    None,
                    Some(pos),
                )
                .is_some()
            {
                result.changed = true;
            }
        }
    }

    #[allow(clippy::too_many_arguments)]
    pub fn handle_player_attack(
        &mut self,
        dimension: DimensionId,
        origin: [f32; 3],
        dir: [f32; 3],
        max_dist: f32,
        damage: f32,
        is_crit: bool,
        knockback_strength: f32,
        registry: &GameDataRegistry,
        preset: Option<&WorldPresetDef>,
    ) -> Option<HitEntityResult> {
        if !origin.iter().all(|v| v.is_finite())
            || !dir.iter().all(|v| v.is_finite())
            || !max_dist.is_finite()
            || !damage.is_finite()
        {
            return None;
        }
        let clamped_dist = max_dist.clamp(0.1, 5.5);
        let dir_len = (dir[0] * dir[0] + dir[1] * dir[1] + dir[2] * dir[2]).sqrt();
        if !dir_len.is_finite() || dir_len < 1e-5 {
            return None;
        }
        let ndir = [dir[0] / dir_len, dir[1] / dir_len, dir[2] / dir_len];

        let mut best_idx: Option<usize> = None;
        let mut best_t = clamped_dist;

        for (i, e) in self.entities.iter().enumerate() {
            if e.dimension != dimension {
                continue;
            }
            let Some(def) = registry.entity_by_id(&e.entity_key) else {
                continue;
            };
            match def.resolved_category() {
                EntityCategory::Player | EntityCategory::Companion | EntityCategory::Npc => {
                    continue;
                }
                _ => {}
            }
            let aabb = Aabb::from_foot_center(e.pos[0], e.pos[1], e.pos[2], def.width, def.height);
            if let Some(t) = ray_aabb_intersect(origin, ndir, aabb, best_t) {
                best_t = t;
                best_idx = Some(i);
            }
        }

        let idx = best_idx?;
        let applied_damage = if self.entities[idx].hurt_invuln_ticks > 0 {
            if damage > self.entities[idx].last_hurt_damage {
                let delta = damage - self.entities[idx].last_hurt_damage;
                self.entities[idx].last_hurt_damage = damage;
                delta
            } else {
                return None;
            }
        } else {
            self.entities[idx].hurt_invuln_ticks = ENTITY_HURT_INVULN_TICKS;
            self.entities[idx].last_hurt_damage = damage;
            damage
        };

        self.entities[idx].hp -= applied_damage;
        self.entities[idx].hurt_flash_ticks = 6;
        let kb = knockback_strength.clamp(2.0, 14.0);
        self.entities[idx].vel[0] += ndir[0] * kb;
        self.entities[idx].vel[2] += ndir[2] * kb;
        self.entities[idx].vel[1] = self.entities[idx].vel[1].max(4.2);

        let entity_id = self.entities[idx].id;
        let entity_key = self.entities[idx].entity_key.clone();
        let target_pos = self.entities[idx].pos;

        if let Some(def) = registry.entity_by_id(&entity_key) {
            match def.resolved_ai_profile() {
                EntityAiProfile::WanderFlee => {
                    self.entities[idx].flee_timer = 4.0;
                }
                EntityAiProfile::GuardRetaliate => {
                    self.entities[idx].aggro_target_player = true;
                }
                _ => {}
            }
        }

        let mut events = Vec::new();
        if is_crit {
            events.push(CombatEvent {
                kind: "player_crit_entity".to_string(),
                attacker_id: Some(0),
                target_id: Some(entity_id),
                damage: applied_damage,
                target_pos,
                message: format!(
                    "Critical hit {} for {:.1} damage",
                    entity_key, applied_damage
                ),
            });
        }
        events.push(CombatEvent {
            kind: "player_hit_entity".to_string(),
            attacker_id: Some(0),
            target_id: Some(entity_id),
            damage: applied_damage,
            target_pos,
            message: format!("Hit {} for {:.1} damage", entity_key, applied_damage),
        });

        let mut drops = Vec::new();
        let killed = self.entities[idx].hp <= 0.0;
        if killed {
            let removed = self.entities.remove(idx);
            if let Some(mid) = &removed.marker_id {
                if let Some(p) = preset {
                    if let Some(m) = p.markers.iter().find(|m| &m.id == mid) {
                        if m.respawn_secs > 0 {
                            self.marker_respawn_timers
                                .insert(mid.clone(), m.respawn_secs as f32);
                        }
                    }
                }
            }

            if let Some(def) = registry.entity_by_id(&entity_key) {
                for drop in &def.drops {
                    if drop.chance >= 1.0 || self.rng.next_f32() < drop.chance {
                        let count = self.rng.range_u16(drop.min_count, drop.max_count).max(1);
                        drops.push((drop.item.clone(), count));
                        events.push(CombatEvent {
                            kind: "loot_drop".to_string(),
                            attacker_id: Some(0),
                            target_id: Some(entity_id),
                            damage: count as f32,
                            target_pos,
                            message: format!("Dropped {} x{}", drop.item, count),
                        });
                    }
                }
            }

            events.push(CombatEvent {
                kind: "entity_killed".to_string(),
                attacker_id: Some(0),
                target_id: Some(entity_id),
                damage: 0.0,
                target_pos,
                message: format!("{} defeated", entity_key),
            });
        }

        Some(HitEntityResult {
            entity_id,
            entity_key,
            killed,
            drops,
            events,
        })
    }
}

fn ray_aabb_intersect(origin: [f32; 3], dir: [f32; 3], aabb: Aabb, max_t: f32) -> Option<f32> {
    let mut tmin = 0.0f32;
    let mut tmax = max_t;
    for axis in 0..3 {
        if dir[axis].abs() < 1e-6 {
            if origin[axis] < aabb.min[axis] || origin[axis] > aabb.max[axis] {
                return None;
            }
        } else {
            let inv = 1.0 / dir[axis];
            let mut t1 = (aabb.min[axis] - origin[axis]) * inv;
            let mut t2 = (aabb.max[axis] - origin[axis]) * inv;
            if t1 > t2 {
                std::mem::swap(&mut t1, &mut t2);
            }
            tmin = tmin.max(t1);
            tmax = tmax.min(t2);
            if tmin > tmax {
                return None;
            }
        }
    }
    Some(tmin)
}
