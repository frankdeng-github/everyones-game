const EPS: f32 = 1e-4;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct Aabb {
    pub min: [f32; 3],
    pub max: [f32; 3],
}

impl Aabb {
    #[inline]
    pub const fn new(min: [f32; 3], max: [f32; 3]) -> Self {
        Self { min, max }
    }

    #[inline]
    pub fn from_foot_center(x: f32, y: f32, z: f32, width: f32, height: f32) -> Self {
        let half = width * 0.5;
        Self {
            min: [x - half, y, z - half],
            max: [x + half, y + height, z + half],
        }
    }

    #[inline]
    pub fn translate(self, delta: [f32; 3]) -> Self {
        Self {
            min: [
                self.min[0] + delta[0],
                self.min[1] + delta[1],
                self.min[2] + delta[2],
            ],
            max: [
                self.max[0] + delta[0],
                self.max[1] + delta[1],
                self.max[2] + delta[2],
            ],
        }
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct SweepResult {
    pub min: [f32; 3],
    pub delta_applied: [f32; 3],
    pub collided_x: bool,
    pub collided_y: bool,
    pub collided_z: bool,
    pub on_ground: bool,
}

pub fn is_aabb_colliding<F>(aabb: Aabb, mut is_solid: F) -> bool
where
    F: FnMut(i32, i32, i32) -> bool,
{
    let min_x = (aabb.min[0] + EPS).floor() as i32;
    let max_x = (aabb.max[0] - EPS).floor() as i32;
    let min_y = (aabb.min[1] + EPS).floor() as i32;
    let max_y = (aabb.max[1] - EPS).floor() as i32;
    let min_z = (aabb.min[2] + EPS).floor() as i32;
    let max_z = (aabb.max[2] - EPS).floor() as i32;

    for y in min_y..=max_y {
        for z in min_z..=max_z {
            for x in min_x..=max_x {
                if is_solid(x, y, z) {
                    return true;
                }
            }
        }
    }
    false
}

pub fn sweep_aabb<F>(aabb: Aabb, delta: [f32; 3], mut is_solid: F) -> SweepResult
where
    F: FnMut(i32, i32, i32) -> bool,
{
    let mut cur = aabb;
    let mut applied = [0.0f32; 3];

    // Y axis first
    let mut collided_y = false;
    let mut on_ground = false;
    if delta[1] != 0.0 {
        let next = cur.translate([0.0, delta[1], 0.0]);
        if !is_aabb_colliding(next, &mut is_solid) {
            cur = next;
            applied[1] = delta[1];
        } else {
            collided_y = true;
            if delta[1] < 0.0 {
                on_ground = true;
            }
        }
    }

    // X axis
    let mut collided_x = false;
    if delta[0] != 0.0 {
        let next = cur.translate([delta[0], 0.0, 0.0]);
        if !is_aabb_colliding(next, &mut is_solid) {
            cur = next;
            applied[0] = delta[0];
        } else {
            collided_x = true;
        }
    }

    // Z axis
    let mut collided_z = false;
    if delta[2] != 0.0 {
        let next = cur.translate([0.0, 0.0, delta[2]]);
        if !is_aabb_colliding(next, &mut is_solid) {
            cur = next;
            applied[2] = delta[2];
        } else {
            collided_z = true;
        }
    }

    SweepResult {
        min: cur.min,
        delta_applied: applied,
        collided_x,
        collided_y,
        collided_z,
        on_ground,
    }
}
