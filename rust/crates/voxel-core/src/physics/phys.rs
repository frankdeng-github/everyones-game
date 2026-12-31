const EPS: f32 = 1e-4;
const DEPENETRATE_SKIN: f32 = 2e-4;
const MAX_HORIZ_DEPENETRATE: f32 = 1.05;
const MAX_UP_DEPENETRATE: f32 = 1.85;
const MAX_DOWN_DEPENETRATE: f32 = 1.05;

pub const PLAYER_COLLIDER_WIDTH: f32 = 0.7;
pub const PLAYER_COLLIDER_HEIGHT: f32 = 1.75;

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

#[inline]
pub fn aabb_intersects_voxel(aabb: Aabb, vx: i32, vy: i32, vz: i32) -> bool {
    let min_x = (aabb.min[0] + EPS).floor() as i32;
    let max_x = (aabb.max[0] - EPS).floor() as i32;
    let min_y = (aabb.min[1] + EPS).floor() as i32;
    let max_y = (aabb.max[1] - EPS).floor() as i32;
    let min_z = (aabb.min[2] + EPS).floor() as i32;
    let max_z = (aabb.max[2] - EPS).floor() as i32;
    vx >= min_x && vx <= max_x && vy >= min_y && vy <= max_y && vz >= min_z && vz <= max_z
}

fn push_unique_bounded(out: &mut Vec<f32>, val: f32, min_v: f32, max_v: f32) {
    if !val.is_finite() || val < min_v || val > max_v {
        return;
    }
    if !out.iter().any(|&v| (v - val).abs() < 1e-5) {
        out.push(val);
    }
}

/// Push an already-overlapping AABB out of solid voxels via the shortest collision-free offset.
pub fn depenetrate_aabb<F>(aabb: Aabb, mut is_solid: F) -> Aabb
where
    F: FnMut(i32, i32, i32) -> bool,
{
    let min_x = (aabb.min[0] + EPS).floor() as i32;
    let max_x = (aabb.max[0] - EPS).floor() as i32;
    let min_y = (aabb.min[1] + EPS).floor() as i32;
    let max_y = (aabb.max[1] - EPS).floor() as i32;
    let min_z = (aabb.min[2] + EPS).floor() as i32;
    let max_z = (aabb.max[2] - EPS).floor() as i32;

    let mut dxs = vec![0.0f32];
    let mut dys = vec![0.0f32];
    let mut dzs = vec![0.0f32];
    let mut any_solid = false;

    for y in min_y..=max_y {
        for z in min_z..=max_z {
            for x in min_x..=max_x {
                if !is_solid(x, y, z) {
                    continue;
                }
                any_solid = true;
                push_unique_bounded(
                    &mut dxs,
                    (x as f32) - aabb.max[0] - DEPENETRATE_SKIN,
                    -MAX_HORIZ_DEPENETRATE,
                    MAX_HORIZ_DEPENETRATE,
                );
                push_unique_bounded(
                    &mut dxs,
                    ((x + 1) as f32) - aabb.min[0] + DEPENETRATE_SKIN,
                    -MAX_HORIZ_DEPENETRATE,
                    MAX_HORIZ_DEPENETRATE,
                );
                let up = ((y + 1) as f32) - aabb.min[1];
                push_unique_bounded(&mut dys, up, -MAX_DOWN_DEPENETRATE, MAX_UP_DEPENETRATE);
                push_unique_bounded(
                    &mut dys,
                    up + DEPENETRATE_SKIN,
                    -MAX_DOWN_DEPENETRATE,
                    MAX_UP_DEPENETRATE,
                );
                push_unique_bounded(
                    &mut dys,
                    (y as f32) - aabb.max[1] - DEPENETRATE_SKIN,
                    -MAX_DOWN_DEPENETRATE,
                    MAX_UP_DEPENETRATE,
                );
                push_unique_bounded(
                    &mut dzs,
                    (z as f32) - aabb.max[2] - DEPENETRATE_SKIN,
                    -MAX_HORIZ_DEPENETRATE,
                    MAX_HORIZ_DEPENETRATE,
                );
                push_unique_bounded(
                    &mut dzs,
                    ((z + 1) as f32) - aabb.min[2] + DEPENETRATE_SKIN,
                    -MAX_HORIZ_DEPENETRATE,
                    MAX_HORIZ_DEPENETRATE,
                );
            }
        }
    }

    if !any_solid {
        return aabb;
    }

    let mut best: Option<(f32, Aabb)> = None;
    for &dy in &dys {
        for &dx in &dxs {
            for &dz in &dzs {
                if dx == 0.0 && dy == 0.0 && dz == 0.0 {
                    continue;
                }
                let dist_sq = dx * dx + dy * dy + dz * dz;
                let score = if dy > 0.0 { dist_sq - 1e-6 } else { dist_sq };
                if best.is_some_and(|(bscore, _)| score >= bscore) {
                    continue;
                }
                let cand = aabb.translate([dx, dy, dz]);
                if !is_aabb_colliding(cand, &mut is_solid) {
                    best = Some((score, cand));
                }
            }
        }
    }

    best.map_or(aabb, |(_, resolved)| resolved)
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

fn find_landing_y<F>(cur: Aabb, next_min_y: f32, is_solid: &mut F) -> Option<f32>
where
    F: FnMut(i32, i32, i32) -> bool,
{
    let min_x = (cur.min[0] + EPS).floor() as i32;
    let max_x = (cur.max[0] - EPS).floor() as i32;
    let min_z = (cur.min[2] + EPS).floor() as i32;
    let max_z = (cur.max[2] - EPS).floor() as i32;
    let low_y = (next_min_y + EPS).floor() as i32;
    let high_y = (cur.min[1] - EPS).floor() as i32;
    if high_y < low_y {
        return None;
    }
    for y in (low_y..=high_y).rev() {
        for z in min_z..=max_z {
            for x in min_x..=max_x {
                if is_solid(x, y, z) {
                    return Some((y + 1) as f32);
                }
            }
        }
    }
    None
}

fn clamp_ledge_step<F>(cur: Aabb, axis: usize, delta_axis: f32, is_solid: &mut F) -> f32
where
    F: FnMut(i32, i32, i32) -> bool,
{
    let mut lo = 0.0f32;
    let mut hi = delta_axis;
    for _ in 0..6 {
        let mid = 0.5 * (lo + hi);
        let mut step = [0.0f32; 3];
        step[axis] = mid;
        let cand = cur.translate(step);
        if !is_aabb_colliding(cand, &mut *is_solid)
            && is_aabb_colliding(cand.translate([0.0, -0.08, 0.0]), &mut *is_solid)
        {
            lo = mid;
        } else {
            hi = mid;
        }
    }
    lo
}

pub fn sweep_aabb<F>(aabb: Aabb, delta: [f32; 3], is_solid: F) -> SweepResult
where
    F: FnMut(i32, i32, i32) -> bool,
{
    sweep_aabb_ex(aabb, delta, false, is_solid)
}

pub fn sweep_aabb_ex<F>(
    aabb: Aabb,
    delta: [f32; 3],
    prevent_ledge_fall: bool,
    mut is_solid: F,
) -> SweepResult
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
                if let Some(land_y) = find_landing_y(cur, next.min[1], &mut is_solid) {
                    let clamp_dy = land_y - cur.min[1];
                    if clamp_dy <= 0.0 && clamp_dy >= delta[1] {
                        let clamped = cur.translate([0.0, clamp_dy, 0.0]);
                        if !is_aabb_colliding(clamped, &mut is_solid) {
                            cur = clamped;
                            applied[1] = clamp_dy;
                        }
                    }
                }
            }
        }
    }

    let guard_ledge = prevent_ledge_fall
        && (on_ground || is_aabb_colliding(cur.translate([0.0, -0.08, 0.0]), &mut is_solid));

    // X axis
    let mut collided_x = false;
    if delta[0] != 0.0 {
        let next = cur.translate([delta[0], 0.0, 0.0]);
        if !is_aabb_colliding(next, &mut is_solid) {
            if !guard_ledge || is_aabb_colliding(next.translate([0.0, -0.08, 0.0]), &mut is_solid) {
                cur = next;
                applied[0] = delta[0];
            } else {
                let safe_dx = clamp_ledge_step(cur, 0, delta[0], &mut is_solid);
                cur = cur.translate([safe_dx, 0.0, 0.0]);
                applied[0] = safe_dx;
                collided_x = true;
            }
        } else {
            collided_x = true;
        }
    }

    // Z axis
    let mut collided_z = false;
    if delta[2] != 0.0 {
        let next = cur.translate([0.0, 0.0, delta[2]]);
        if !is_aabb_colliding(next, &mut is_solid) {
            if !guard_ledge || is_aabb_colliding(next.translate([0.0, -0.08, 0.0]), &mut is_solid) {
                cur = next;
                applied[2] = delta[2];
            } else {
                let safe_dz = clamp_ledge_step(cur, 2, delta[2], &mut is_solid);
                cur = cur.translate([0.0, 0.0, safe_dz]);
                applied[2] = safe_dz;
                collided_z = true;
            }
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
