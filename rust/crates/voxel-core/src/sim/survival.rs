use voxel_schema::GameMode;

pub const MAX_HUNGER: u8 = 20;
pub const MAX_SATURATION: f32 = 20.0;
pub const DEFAULT_SATURATION: f32 = 5.0;
pub const EXHAUSTION_THRESHOLD: f32 = 4.0;
pub const SPRINT_MIN_HUNGER: u8 = 7;

pub const MAX_AIR_TICKS: i16 = 300;
pub const AIR_REFILL_PER_TICK: i16 = 4;
pub const DROWN_DAMAGE_INTERVAL_TICKS: u8 = 40;
pub const DROWN_DAMAGE: f32 = 2.0;

pub const SUFFOCATION_INTERVAL_TICKS: u8 = 20;
pub const SUFFOCATION_DAMAGE: f32 = 1.0;

pub const HURT_INVULN_TICKS: u8 = 10;
pub const FAST_REGEN_TICKS: u8 = 10;
pub const SLOW_REGEN_TICKS: u8 = 80;
pub const STARVE_TICKS: u8 = 80;
pub const REGEN_EXHAUSTION: f32 = 6.0;

pub const FALL_SAFE_DISTANCE: f32 = 3.0;
pub const EAT_DURATION_TICKS: u8 = 32;

pub const EXHAUSTION_SPRINT_PER_METER: f32 = 0.1;
pub const EXHAUSTION_JUMP: f32 = 0.05;
pub const EXHAUSTION_SPRINT_JUMP: f32 = 0.2;
pub const EXHAUSTION_MINE_BLOCK: f32 = 0.005;
pub const EXHAUSTION_ATTACK: f32 = 0.1;

#[derive(Debug, Default)]
pub struct SurvivalTickResult {
    pub drown_damage: f32,
    pub suffocate_damage: f32,
    pub starve_damage: f32,
    pub healed: f32,
    pub ate_slot: Option<usize>,
    pub changed: bool,
}

#[derive(Debug, Clone)]
pub struct SurvivalState {
    pub game_mode: GameMode,
    pub hunger: u8,
    pub saturation: f32,
    pub exhaustion: f32,
    pub air_ticks: i16,
    pub hurt_invuln_ticks: u8,
    pub last_hurt_damage: f32,
    pub fall_distance: f32,
    pub on_ground: bool,
    pub vel_y: f32,
    pub in_water: bool,
    pub is_sprinting: bool,
    pub is_flying: bool,
    pub attack_charge_ticks: u16,
    pub eating_active: bool,
    pub eating_slot: usize,
    pub eating_ticks: u8,
    drown_timer: u8,
    suffocate_timer: u8,
    regen_timer: u8,
    starve_timer: u8,
    prev_pos: [f32; 3],
    has_prev_pos: bool,
}

impl SurvivalState {
    pub fn new(initial_pos: [f32; 3]) -> Self {
        Self {
            game_mode: GameMode::Survival,
            hunger: MAX_HUNGER,
            saturation: DEFAULT_SATURATION,
            exhaustion: 0.0,
            air_ticks: MAX_AIR_TICKS,
            hurt_invuln_ticks: 0,
            last_hurt_damage: 0.0,
            fall_distance: 0.0,
            on_ground: true,
            vel_y: 0.0,
            in_water: false,
            is_sprinting: false,
            is_flying: false,
            attack_charge_ticks: 200,
            eating_active: false,
            eating_slot: 0,
            eating_ticks: 0,
            drown_timer: 0,
            suffocate_timer: 0,
            regen_timer: 0,
            starve_timer: 0,
            prev_pos: initial_pos,
            has_prev_pos: true,
        }
    }

    pub fn is_creative(&self) -> bool {
        self.game_mode == GameMode::Creative
    }

    pub fn can_sprint(&self) -> bool {
        self.is_creative() || self.hunger >= SPRINT_MIN_HUNGER
    }

    pub fn attack_charge(&self, attack_speed: f32) -> f32 {
        let full_ticks = 20.0 / attack_speed.max(0.2);
        (self.attack_charge_ticks as f32 / full_ticks).clamp(0.0, 1.0)
    }

    pub fn attack_damage_multiplier(&self, attack_speed: f32) -> f32 {
        let c = self.attack_charge(attack_speed);
        0.2 + 0.8 * c * c
    }

    pub fn reset_attack_charge(&mut self) {
        self.attack_charge_ticks = 0;
    }

    pub fn set_game_mode(&mut self, mode: GameMode) {
        self.game_mode = mode;
        if mode == GameMode::Creative {
            self.air_ticks = MAX_AIR_TICKS;
            self.fall_distance = 0.0;
            self.drown_timer = 0;
            self.suffocate_timer = 0;
            self.starve_timer = 0;
            self.stop_eating();
        } else {
            self.is_flying = false;
            self.fall_distance = 0.0;
        }
    }

    pub fn add_exhaustion(&mut self, amount: f32) {
        if self.is_creative() || amount <= 0.0 || !amount.is_finite() {
            return;
        }
        self.exhaustion = (self.exhaustion + amount).min(40.0);
        while self.exhaustion >= EXHAUSTION_THRESHOLD {
            self.exhaustion -= EXHAUSTION_THRESHOLD;
            if self.saturation > 0.0 {
                self.saturation = (self.saturation - 1.0).max(0.0);
            } else if self.hunger > 0 {
                self.hunger -= 1;
            }
        }
    }

    /// Apply damage respecting Creative immunity and Minecraft's 10-tick hurt invulnerability window.
    /// Higher damage within the window applies only the delta above `last_hurt_damage`.
    pub fn apply_damage(&mut self, hp: &mut f32, amount: f32, bypass_invuln: bool) -> f32 {
        if self.is_creative() || amount <= 0.0 || !amount.is_finite() || *hp <= 0.0 {
            return 0.0;
        }
        let dealt = if self.hurt_invuln_ticks > 0 && !bypass_invuln {
            if amount > self.last_hurt_damage {
                let delta = amount - self.last_hurt_damage;
                self.last_hurt_damage = amount;
                delta
            } else {
                return 0.0;
            }
        } else {
            self.hurt_invuln_ticks = HURT_INVULN_TICKS;
            self.last_hurt_damage = amount;
            amount
        };
        *hp = (*hp - dealt).max(0.0);
        dealt
    }

    pub fn consume_food(&mut self, food_hunger: u8, food_saturation: f32) -> bool {
        if food_hunger == 0 && food_saturation <= 0.0 {
            return false;
        }
        if !self.is_creative() && self.hunger >= MAX_HUNGER {
            return false;
        }
        self.hunger = self.hunger.saturating_add(food_hunger).min(MAX_HUNGER);
        self.saturation = (self.saturation + food_saturation).min(self.hunger as f32);
        true
    }

    pub fn start_eating(&mut self, slot: usize) -> bool {
        if self.eating_active && self.eating_slot == slot {
            return false;
        }
        self.eating_active = true;
        self.eating_slot = slot;
        self.eating_ticks = 0;
        true
    }

    pub fn stop_eating(&mut self) -> bool {
        let was = self.eating_active || self.eating_ticks > 0;
        self.eating_active = false;
        self.eating_ticks = 0;
        was
    }

    pub fn eating_progress(&self) -> f32 {
        if !self.eating_active {
            return 0.0;
        }
        (self.eating_ticks as f32 / EAT_DURATION_TICKS as f32).clamp(0.0, 1.0)
    }

    pub fn reset_motion_anchor(&mut self, pos: [f32; 3]) {
        self.prev_pos = pos;
        self.has_prev_pos = true;
        self.fall_distance = 0.0;
        self.vel_y = 0.0;
    }

    /// Update player movement state, sprint/jump exhaustion, and fall distance.
    /// Returns any fall damage dealt upon landing.
    #[allow(clippy::too_many_arguments)]
    pub fn update_motion(
        &mut self,
        pos: [f32; 3],
        on_ground: bool,
        vel_y: f32,
        in_water: bool,
        is_sprinting: bool,
        is_flying: bool,
        hp: &mut f32,
    ) -> f32 {
        let mut fall_damage = 0.0;
        if self.has_prev_pos {
            let dx = pos[0] - self.prev_pos[0];
            let dy = pos[1] - self.prev_pos[1];
            let dz = pos[2] - self.prev_pos[2];
            let horiz = (dx * dx + dz * dz).sqrt();
            let realistic_step = horiz < 12.0 && dy.abs() < 25.0;

            if realistic_step {
                if is_sprinting && !is_flying && !in_water && horiz > 0.001 {
                    self.add_exhaustion(horiz * EXHAUSTION_SPRINT_PER_METER);
                }
                if !on_ground && self.on_ground && dy > 0.05 && !is_flying && !in_water {
                    self.add_exhaustion(if is_sprinting {
                        EXHAUSTION_SPRINT_JUMP
                    } else {
                        EXHAUSTION_JUMP
                    });
                }

                if in_water || is_flying || self.is_creative() {
                    self.fall_distance = 0.0;
                } else if !on_ground {
                    if dy < 0.0 {
                        self.fall_distance += -dy;
                    }
                } else {
                    if !self.on_ground && dy < 0.0 {
                        self.fall_distance += -dy;
                    }
                    if self.fall_distance > FALL_SAFE_DISTANCE {
                        let raw = (self.fall_distance - FALL_SAFE_DISTANCE).floor();
                        if raw > 0.0 {
                            fall_damage = self.apply_damage(hp, raw, false);
                        }
                    }
                    self.fall_distance = 0.0;
                }
            } else {
                // Large teleport discontinuity: reset fall tracking safely.
                self.fall_distance = 0.0;
            }
        }

        self.prev_pos = pos;
        self.has_prev_pos = true;
        self.on_ground = on_ground;
        self.vel_y = vel_y;
        self.in_water = in_water;
        self.is_sprinting = is_sprinting;
        self.is_flying = is_flying && self.is_creative();
        fall_damage
    }

    pub fn tick(
        &mut self,
        hp: &mut f32,
        max_hp: f32,
        eyes_underwater: bool,
        head_suffocating: bool,
        held_food: Option<(u8, f32)>,
    ) -> SurvivalTickResult {
        let mut res = SurvivalTickResult::default();
        let prev_air = self.air_ticks;
        let prev_hunger = self.hunger;
        let prev_charge = self.attack_charge_ticks;
        let prev_eat = self.eating_ticks;

        if self.hurt_invuln_ticks > 0 {
            self.hurt_invuln_ticks -= 1;
            if self.hurt_invuln_ticks == 0 {
                self.last_hurt_damage = 0.0;
            }
        }
        if self.attack_charge_ticks < 200 {
            self.attack_charge_ticks += 1;
        }

        if self.is_creative() {
            self.air_ticks = MAX_AIR_TICKS;
            self.fall_distance = 0.0;
            self.drown_timer = 0;
            self.suffocate_timer = 0;
            self.regen_timer = 0;
            self.starve_timer = 0;
            if self.eating_active {
                self.stop_eating();
                res.changed = true;
            }
            if prev_charge != self.attack_charge_ticks && self.attack_charge_ticks <= 30 {
                res.changed = true;
            }
            return res;
        }

        // 1. Eating timer (32 ticks = 1.6 s)
        if self.eating_active {
            if let Some((fh, fs)) = held_food {
                if self.hunger < MAX_HUNGER {
                    self.eating_ticks = self.eating_ticks.saturating_add(1);
                    if self.eating_ticks >= EAT_DURATION_TICKS {
                        if self.consume_food(fh, fs) {
                            res.ate_slot = Some(self.eating_slot);
                        }
                        self.stop_eating();
                        res.changed = true;
                    }
                } else {
                    self.stop_eating();
                    res.changed = true;
                }
            } else {
                self.stop_eating();
                res.changed = true;
            }
        }

        // 2. Underwater air supply & drowning
        if eyes_underwater {
            if self.air_ticks > 0 {
                self.air_ticks -= 1;
                self.drown_timer = 0;
            } else {
                self.drown_timer = self.drown_timer.saturating_add(1);
                if self.drown_timer >= DROWN_DAMAGE_INTERVAL_TICKS {
                    self.drown_timer = 0;
                    res.drown_damage = self.apply_damage(hp, DROWN_DAMAGE, false);
                }
            }
        } else {
            self.drown_timer = 0;
            if self.air_ticks < MAX_AIR_TICKS {
                self.air_ticks = (self.air_ticks + AIR_REFILL_PER_TICK).min(MAX_AIR_TICKS);
            }
        }

        // 3. Suffocation inside solid opaque block
        if head_suffocating && *hp > 0.0 {
            self.suffocate_timer = self.suffocate_timer.saturating_add(1);
            if self.suffocate_timer >= SUFFOCATION_INTERVAL_TICKS {
                self.suffocate_timer = 0;
                res.suffocate_damage = self.apply_damage(hp, SUFFOCATION_DAMAGE, false);
            }
        } else {
            self.suffocate_timer = 0;
        }

        // 4. Hunger natural regeneration & starvation
        if *hp > 0.0 && *hp < max_hp {
            if self.hunger == MAX_HUNGER && self.saturation > 0.0 {
                self.regen_timer = self.regen_timer.saturating_add(1);
                if self.regen_timer >= FAST_REGEN_TICKS {
                    self.regen_timer = 0;
                    let before = *hp;
                    *hp = (*hp + 1.0).min(max_hp);
                    res.healed = *hp - before;
                    if res.healed > 0.0 {
                        self.add_exhaustion(REGEN_EXHAUSTION);
                    }
                }
            } else if self.hunger >= 18 {
                self.regen_timer = self.regen_timer.saturating_add(1);
                if self.regen_timer >= SLOW_REGEN_TICKS {
                    self.regen_timer = 0;
                    let before = *hp;
                    *hp = (*hp + 1.0).min(max_hp);
                    res.healed = *hp - before;
                    if res.healed > 0.0 {
                        self.add_exhaustion(REGEN_EXHAUSTION);
                    }
                }
            } else {
                self.regen_timer = 0;
            }
        } else {
            self.regen_timer = 0;
        }

        if self.hunger == 0 && *hp > 1.0 {
            self.starve_timer = self.starve_timer.saturating_add(1);
            if self.starve_timer >= STARVE_TICKS {
                self.starve_timer = 0;
                let max_starve = (*hp - 1.0).min(1.0);
                if max_starve > 0.0 {
                    res.starve_damage = self.apply_damage(hp, max_starve, false);
                }
            }
        } else {
            self.starve_timer = 0;
        }

        if prev_air != self.air_ticks
            || prev_hunger != self.hunger
            || prev_eat != self.eating_ticks
            || res.drown_damage > 0.0
            || res.suffocate_damage > 0.0
            || res.starve_damage > 0.0
            || res.healed > 0.0
            || (prev_charge != self.attack_charge_ticks && self.attack_charge_ticks <= 30)
        {
            res.changed = true;
        }

        res
    }

    pub fn reset_on_respawn(&mut self, spawn_pos: [f32; 3]) {
        self.hunger = MAX_HUNGER;
        self.saturation = DEFAULT_SATURATION;
        self.exhaustion = 0.0;
        self.air_ticks = MAX_AIR_TICKS;
        self.hurt_invuln_ticks = 20;
        self.last_hurt_damage = 0.0;
        self.fall_distance = 0.0;
        self.drown_timer = 0;
        self.suffocate_timer = 0;
        self.regen_timer = 0;
        self.starve_timer = 0;
        self.attack_charge_ticks = 200;
        self.stop_eating();
        self.reset_motion_anchor(spawn_pos);
    }
}
