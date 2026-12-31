use crate::physics::phys::{depenetrate_aabb, sweep_aabb_ex, Aabb};

/// Minecraft Java 20 TPS physics constants calibrated for 60 Hz continuous midpoint integration.
/// MC 20 TPS forward Euler (`v0 = 0.42 b/t`, `g = 0.08 b/t^2`, `drag = 0.98/t`) yields
/// peak = 1.2522 m and airtime = 0.60 s. With 60 Hz midpoint integration, `v0 = 9.28 m/s`
/// reproduces the exact 1.252 m peak and crisp ~0.58 s arc.
pub const MC_TICKS_PER_SEC: f32 = 20.0;
pub const MC_GRAVITY: f32 = 32.0;
pub const MC_JUMP_VELOCITY: f32 = 9.28;
pub const MC_WADE_HOP_VELOCITY: f32 = 8.6;
pub const MC_VERTICAL_DRAG_PER_TICK: f32 = 0.98;
pub const MC_AIR_HORIZ_DRAG_PER_TICK: f32 = 0.91;
pub const MC_DEFAULT_SLIPPERINESS: f32 = 0.6;
pub const MC_WALK_SPEED: f32 = 4.317;
pub const MC_SPRINT_FACTOR: f32 = 1.3;
pub const MC_SNEAK_FACTOR: f32 = 0.3;
pub const MC_WADE_SPEED_FACTOR: f32 = 0.65;
pub const MC_SPRINT_JUMP_BOOST: f32 = 4.0;
pub const MC_STEP_HEIGHT: f32 = 0.6;
pub const MC_AIR_ACCEL: f32 = 10.0;

#[derive(Debug, Clone, Copy)]
pub struct PlayerKinematicsInput {
    pub foot_pos: [f32; 3],
    pub velocity: [f32; 3],
    pub wish_dir_xz: [f32; 2],
    pub width: f32,
    pub height: f32,
    pub dt: f32,
    pub base_speed: f32,
    pub on_ground: bool,
    pub is_sprinting: bool,
    pub is_sneaking: bool,
    pub is_shallow_water: bool,
    pub jump_triggered: bool,
    pub ground_slipperiness: f32,
}

#[derive(Debug, Clone, Copy)]
pub struct PlayerKinematicsOutput {
    pub foot_pos: [f32; 3],
    pub velocity: [f32; 3],
    pub on_ground: bool,
    pub collided_x: bool,
    pub collided_y: bool,
    pub collided_z: bool,
    pub stepped_up: bool,
}

pub fn step_player_kinematics<F>(
    input: PlayerKinematicsInput,
    mut is_solid: F,
) -> PlayerKinematicsOutput
where
    F: FnMut(i32, i32, i32) -> bool,
{
    let dt = input.dt.clamp(0.0, 0.1);
    if dt <= 0.0 {
        return PlayerKinematicsOutput {
            foot_pos: input.foot_pos,
            velocity: input.velocity,
            on_ground: input.on_ground,
            collided_x: false,
            collided_y: false,
            collided_z: false,
            stepped_up: false,
        };
    }

    let mut vel = input.velocity;
    let wish_len = (input.wish_dir_xz[0] * input.wish_dir_xz[0]
        + input.wish_dir_xz[1] * input.wish_dir_xz[1])
        .sqrt();
    let wish = if wish_len > 1e-4 {
        [
            input.wish_dir_xz[0] / wish_len,
            input.wish_dir_xz[1] / wish_len,
        ]
    } else {
        [0.0, 0.0]
    };

    let ticks = MC_TICKS_PER_SEC * dt;
    let slip = input.ground_slipperiness.clamp(0.2, 0.995);
    let state_mult = if input.is_shallow_water {
        if input.is_sneaking {
            MC_SNEAK_FACTOR
        } else {
            MC_WADE_SPEED_FACTOR
        }
    } else if input.is_sneaking {
        MC_SNEAK_FACTOR
    } else if input.is_sprinting {
        MC_SPRINT_FACTOR
    } else {
        1.0
    };
    let target_speed = input.base_speed.max(0.5) * state_mult;

    // Horizontal momentum (MC ground slipperiness vs airborne 0.91 retention).
    let prev_vx = vel[0];
    let prev_vz = vel[2];
    if input.on_ground {
        let ground_drag = (slip * MC_AIR_HORIZ_DRAG_PER_TICK).powf(ticks);
        let gain = 1.0 - ground_drag;
        vel[0] = vel[0] * ground_drag + wish[0] * target_speed * gain;
        vel[2] = vel[2] * ground_drag + wish[1] * target_speed * gain;
        if wish_len <= 1e-4 && (vel[0] * vel[0] + vel[2] * vel[2]) < 1e-4 {
            vel[0] = 0.0;
            vel[2] = 0.0;
        }
    } else {
        let air_drag = MC_AIR_HORIZ_DRAG_PER_TICK.powf(ticks);
        vel[0] = vel[0] * air_drag + wish[0] * MC_AIR_ACCEL * dt;
        vel[2] = vel[2] * air_drag + wish[1] * MC_AIR_ACCEL * dt;
        let max_air = target_speed.max((prev_vx * prev_vx + prev_vz * prev_vz).sqrt() * air_drag);
        let cur_h = (vel[0] * vel[0] + vel[2] * vel[2]).sqrt();
        if cur_h > max_air && cur_h > 1e-5 {
            let s = max_air / cur_h;
            vel[0] *= s;
            vel[2] *= s;
        }
    }

    // Jump impulse + iconic Minecraft sprint-jump horizontal surge.
    let mut grounded = input.on_ground;
    if input.jump_triggered {
        vel[1] = if input.is_shallow_water {
            MC_WADE_HOP_VELOCITY
        } else {
            MC_JUMP_VELOCITY
        };
        grounded = false;
        if input.is_sprinting && !input.is_shallow_water && wish_len > 1e-4 {
            vel[0] += wish[0] * MC_SPRINT_JUMP_BOOST;
            vel[2] += wish[1] * MC_SPRINT_JUMP_BOOST;
        }
    }

    // Midpoint vertical integration with MC 32 m/s^2 gravity & 0.98/tick air drag.
    let vy_before = vel[1];
    let v_drag = MC_VERTICAL_DRAG_PER_TICK.powf(ticks);
    let vy_after = (vy_before - MC_GRAVITY * dt) * v_drag;
    let dy = 0.5 * (vy_before + vy_after) * dt;
    vel[1] = vy_after;

    let delta = [vel[0] * dt, dy, vel[2] * dt];
    let aabb = Aabb::from_foot_center(
        input.foot_pos[0],
        input.foot_pos[1],
        input.foot_pos[2],
        input.width,
        input.height,
    );
    let start = depenetrate_aabb(aabb, &mut is_solid);
    let prevent_ledge = input.is_sneaking && grounded && !input.is_shallow_water;
    let mut sweep = sweep_aabb_ex(start, delta, prevent_ledge, &mut is_solid);
    let mut stepped_up = false;

    // Auto step-height (0.6 blocks) when grounded and blocked horizontally while not sneaking.
    if grounded
        && !input.is_sneaking
        && (sweep.collided_x || sweep.collided_z)
        && (delta[0].abs() > 1e-5 || delta[2].abs() > 1e-5)
    {
        let up = sweep_aabb_ex(start, [0.0, MC_STEP_HEIGHT, 0.0], false, &mut is_solid);
        if up.delta_applied[1] > 0.05 {
            let raised = Aabb::new(
                up.min,
                [
                    up.min[0] + input.width,
                    up.min[1] + input.height,
                    up.min[2] + input.width,
                ],
            );
            let horiz = sweep_aabb_ex(raised, [delta[0], 0.0, delta[2]], false, &mut is_solid);
            let raised_horiz = Aabb::new(
                horiz.min,
                [
                    horiz.min[0] + input.width,
                    horiz.min[1] + input.height,
                    horiz.min[2] + input.width,
                ],
            );
            let down = sweep_aabb_ex(
                raised_horiz,
                [0.0, -up.delta_applied[1] - 0.02, 0.0],
                false,
                &mut is_solid,
            );
            let base_dist_sq = sweep.delta_applied[0] * sweep.delta_applied[0]
                + sweep.delta_applied[2] * sweep.delta_applied[2];
            let step_dist_sq = horiz.delta_applied[0] * horiz.delta_applied[0]
                + horiz.delta_applied[2] * horiz.delta_applied[2];
            if down.on_ground && step_dist_sq > base_dist_sq + 1e-5 {
                sweep.min = down.min;
                sweep.collided_x = horiz.collided_x;
                sweep.collided_z = horiz.collided_z;
                sweep.collided_y = down.collided_y;
                sweep.on_ground = true;
                stepped_up = true;
            }
        }
    }

    if sweep.collided_x {
        vel[0] = 0.0;
    }
    if sweep.collided_y {
        vel[1] = 0.0;
    }
    if sweep.collided_z {
        vel[2] = 0.0;
    }

    let half = input.width * 0.5;
    PlayerKinematicsOutput {
        foot_pos: [sweep.min[0] + half, sweep.min[1], sweep.min[2] + half],
        velocity: vel,
        on_ground: sweep.on_ground,
        collided_x: sweep.collided_x,
        collided_y: sweep.collided_y,
        collided_z: sweep.collided_z,
        stepped_up,
    }
}
