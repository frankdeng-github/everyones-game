use voxel_protocol::CompanionSnapshot;
use voxel_world::phys::{sweep_aabb, Aabb};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum CompanionFsmState {
    Idle,
    ScanResource,
    MoveToTarget,
    Harvest,
    ReturnToBeacon,
    Deposit,
}

impl CompanionFsmState {
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Idle => "idle",
            Self::ScanResource => "scan_resource",
            Self::MoveToTarget => "move_to_target",
            Self::Harvest => "harvest",
            Self::ReturnToBeacon => "return_to_beacon",
            Self::Deposit => "deposit",
        }
    }
}

pub trait WorldAccess {
    fn is_solid(&self, x: i32, y: i32, z: i32) -> bool;
    fn block_key(&self, x: i32, y: i32, z: i32) -> Option<&str>;
    fn break_block_for_companion(&mut self, x: i32, y: i32, z: i32) -> Option<String>;
    fn deposit_to_camp(&mut self, item_key: String, count: u16);
}

pub trait CompanionBrain: Send + Sync {
    fn tick(&mut self, world: &mut dyn WorldAccess, dt: f32) -> CompanionSnapshot;
    fn snapshot(&self) -> CompanionSnapshot;
    fn set_mode(&mut self, mode: &str);
    fn home_beacon(&self) -> [i32; 3];
}

pub struct DeterministicGatherBrain {
    pub id: u32,
    pub x: f32,
    pub y: f32,
    pub z: f32,
    pub beacon_pos: [i32; 3],
    pub state: CompanionFsmState,
    pub target_block: Option<[i32; 3]>,
    pub carried_item: Option<String>,
    pub carried_count: u16,
    pub move_speed: f32,
    pub harvest_timer: f32,
    pub scan_cooldown: f32,
    pub paused: bool,
}

impl DeterministicGatherBrain {
    pub fn new(id: u32, x: f32, y: f32, z: f32, beacon_pos: [i32; 3]) -> Self {
        Self {
            id,
            x,
            y,
            z,
            beacon_pos,
            state: CompanionFsmState::Idle,
            target_block: None,
            carried_item: None,
            carried_count: 0,
            move_speed: 3.5,
            harvest_timer: 0.0,
            scan_cooldown: 0.0,
            paused: false,
        }
    }

    fn is_gatherable(key: &str) -> bool {
        matches!(key, "oak_log" | "coal_ore" | "stone")
    }

    fn scan_nearest_resource(&self, world: &dyn WorldAccess) -> Option<[i32; 3]> {
        let cx = self.x.floor() as i32;
        let cy = self.y.floor() as i32;
        let cz = self.z.floor() as i32;
        let mut best: Option<([i32; 3], i32)> = None;

        for dy in -4..=6 {
            for dz in -12..=12 {
                for dx in -12..=12 {
                    let wx = cx + dx;
                    let wy = cy + dy;
                    let wz = cz + dz;
                    if let Some(key) = world.block_key(wx, wy, wz) {
                        if Self::is_gatherable(key) {
                            let dist2 = dx * dx + dy * dy + dz * dz;
                            if best.is_none_or(|(_, bdist)| dist2 < bdist) {
                                best = Some(([wx, wy, wz], dist2));
                            }
                        }
                    }
                }
            }
        }
        best.map(|(pos, _)| pos)
    }

    fn step_toward(&mut self, world: &dyn WorldAccess, tx: f32, tz: f32, dt: f32) -> bool {
        let dx = tx - self.x;
        let dz = tz - self.z;
        let dist = (dx * dx + dz * dz).sqrt();
        if dist <= 1.15 {
            return true;
        }

        let step = (self.move_speed * dt).min(dist);
        let vx = (dx / dist) * step;
        let vz = (dz / dist) * step;

        let aabb = Aabb::from_foot_center(self.x, self.y, self.z, 0.5, 1.2);
        let res = sweep_aabb(aabb, [vx, 0.0, vz], |x, y, z| world.is_solid(x, y, z));

        if res.collided_x || res.collided_z {
            let iy = self.y.floor() as i32;
            let step_aabb = Aabb::from_foot_center(self.x, (iy + 1) as f32, self.z, 0.5, 1.2);
            let step_res = sweep_aabb(step_aabb, [vx, 0.0, vz], |x, y, z| world.is_solid(x, y, z));
            if !step_res.collided_x && !step_res.collided_z {
                self.x += step_res.delta_applied[0];
                self.z += step_res.delta_applied[2];
                self.y = (iy + 1) as f32;
            }
        } else {
            self.x += res.delta_applied[0];
            self.z += res.delta_applied[2];
            let fall_aabb = Aabb::from_foot_center(self.x, self.y, self.z, 0.5, 1.2);
            let fall = sweep_aabb(fall_aabb, [0.0, -1.0, 0.0], |x, y, z| {
                world.is_solid(x, y, z)
            });
            if !fall.on_ground && self.y > -32.0 {
                self.y += fall.delta_applied[1];
            }
        }
        false
    }
}

impl CompanionBrain for DeterministicGatherBrain {
    fn tick(&mut self, world: &mut dyn WorldAccess, dt: f32) -> CompanionSnapshot {
        if self.paused {
            return self.snapshot();
        }

        match self.state {
            CompanionFsmState::Idle => {
                self.state = CompanionFsmState::ScanResource;
            }
            CompanionFsmState::ScanResource => {
                if self.scan_cooldown > 0.0 {
                    self.scan_cooldown = (self.scan_cooldown - dt).max(0.0);
                } else if let Some(target) = self.scan_nearest_resource(world) {
                    self.target_block = Some(target);
                    self.state = CompanionFsmState::MoveToTarget;
                } else {
                    self.scan_cooldown = 1.0;
                }
            }
            CompanionFsmState::MoveToTarget => {
                if let Some([tx, ty, tz]) = self.target_block {
                    let reached = self.step_toward(world, tx as f32 + 0.5, tz as f32 + 0.5, dt);
                    if reached && (self.y - ty as f32).abs() <= 3.0 {
                        self.harvest_timer = 0.0;
                        self.state = CompanionFsmState::Harvest;
                    } else if reached {
                        self.target_block = None;
                        self.state = CompanionFsmState::ScanResource;
                    }
                } else {
                    self.state = CompanionFsmState::ScanResource;
                }
            }
            CompanionFsmState::Harvest => {
                self.harvest_timer += dt;
                if self.harvest_timer >= 0.45 {
                    if let Some([tx, ty, tz]) = self.target_block.take() {
                        if let Some(item_key) = world.break_block_for_companion(tx, ty, tz) {
                            self.carried_item = Some(item_key);
                            self.carried_count = 1;
                            self.state = CompanionFsmState::ReturnToBeacon;
                            return self.snapshot();
                        }
                    }
                    self.state = CompanionFsmState::ScanResource;
                }
            }
            CompanionFsmState::ReturnToBeacon => {
                let bx = self.beacon_pos[0] as f32 + 0.5;
                let bz = self.beacon_pos[2] as f32 + 0.5;
                if self.step_toward(world, bx, bz, dt) {
                    self.state = CompanionFsmState::Deposit;
                }
            }
            CompanionFsmState::Deposit => {
                if let Some(item) = self.carried_item.take() {
                    let count = self.carried_count;
                    self.carried_count = 0;
                    world.deposit_to_camp(item, count);
                }
                self.state = CompanionFsmState::Idle;
            }
        }

        self.snapshot()
    }

    fn snapshot(&self) -> CompanionSnapshot {
        CompanionSnapshot {
            id: self.id,
            x: self.x,
            y: self.y,
            z: self.z,
            state: self.state.as_str().to_string(),
            carried_item: self.carried_item.clone(),
            carried_count: self.carried_count,
        }
    }

    fn set_mode(&mut self, mode: &str) {
        self.paused = mode == "idle" || mode == "pause";
        if !self.paused && self.state == CompanionFsmState::Idle {
            self.state = CompanionFsmState::ScanResource;
        }
    }

    fn home_beacon(&self) -> [i32; 3] {
        self.beacon_pos
    }
}
