use crate::chunk::BlockId;
use crate::coords::WorldVoxelPos;

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct RaycastHit {
    pub pos: WorldVoxelPos,
    pub normal: [i32; 3],
    pub block_id: BlockId,
    pub distance: f32,
}

pub fn raycast_voxel<F>(
    origin: [f32; 3],
    dir: [f32; 3],
    max_dist: f32,
    mut get_block: F,
) -> Option<RaycastHit>
where
    F: FnMut(WorldVoxelPos) -> BlockId,
{
    if !origin.iter().all(|v| v.is_finite())
        || !dir.iter().all(|v| v.is_finite())
        || !max_dist.is_finite()
    {
        return None;
    }
    let len_sq = dir[0] * dir[0] + dir[1] * dir[1] + dir[2] * dir[2];
    if !len_sq.is_finite() || len_sq < 1e-12 || max_dist <= 0.0 {
        return None;
    }
    let inv_len = 1.0 / len_sq.sqrt();
    let dx = dir[0] * inv_len;
    let dy = dir[1] * inv_len;
    let dz = dir[2] * inv_len;

    let mut vx = origin[0].floor() as i32;
    let mut vy = origin[1].floor() as i32;
    let mut vz = origin[2].floor() as i32;

    let step_x = if dx > 0.0 {
        1
    } else if dx < 0.0 {
        -1
    } else {
        0
    };
    let step_y = if dy > 0.0 {
        1
    } else if dy < 0.0 {
        -1
    } else {
        0
    };
    let step_z = if dz > 0.0 {
        1
    } else if dz < 0.0 {
        -1
    } else {
        0
    };

    let t_delta_x = if step_x != 0 {
        (1.0 / dx).abs()
    } else {
        f32::INFINITY
    };
    let t_delta_y = if step_y != 0 {
        (1.0 / dy).abs()
    } else {
        f32::INFINITY
    };
    let t_delta_z = if step_z != 0 {
        (1.0 / dz).abs()
    } else {
        f32::INFINITY
    };

    let mut t_max_x = if step_x > 0 {
        ((vx as f32 + 1.0) - origin[0]) * t_delta_x
    } else if step_x < 0 {
        (origin[0] - vx as f32) * t_delta_x
    } else {
        f32::INFINITY
    };

    let mut t_max_y = if step_y > 0 {
        ((vy as f32 + 1.0) - origin[1]) * t_delta_y
    } else if step_y < 0 {
        (origin[1] - vy as f32) * t_delta_y
    } else {
        f32::INFINITY
    };

    let mut t_max_z = if step_z > 0 {
        ((vz as f32 + 1.0) - origin[2]) * t_delta_z
    } else if step_z < 0 {
        (origin[2] - vz as f32) * t_delta_z
    } else {
        f32::INFINITY
    };

    let mut t = 0.0f32;
    let mut normal = [0i32; 3];

    while t <= max_dist {
        let pos = WorldVoxelPos::new(vx, vy, vz);
        let block_id = get_block(pos);
        if block_id != 0 {
            return Some(RaycastHit {
                pos,
                normal,
                block_id,
                distance: t,
            });
        }

        if t_max_x < t_max_y {
            if t_max_x < t_max_z {
                t = t_max_x;
                t_max_x += t_delta_x;
                vx += step_x;
                normal = [-step_x, 0, 0];
            } else {
                t = t_max_z;
                t_max_z += t_delta_z;
                vz += step_z;
                normal = [0, 0, -step_z];
            }
        } else if t_max_y < t_max_z {
            t = t_max_y;
            t_max_y += t_delta_y;
            vy += step_y;
            normal = [0, -step_y, 0];
        } else {
            t = t_max_z;
            t_max_z += t_delta_z;
            vz += step_z;
            normal = [0, 0, -step_z];
        }
    }

    None
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn raycast_rejects_non_finite_inputs() {
        assert!(raycast_voxel([f32::NAN, 0.0, 0.0], [1.0, 0.0, 0.0], 5.0, |_| 1).is_none());
        assert!(raycast_voxel([0.0, 0.0, 0.0], [f32::INFINITY, 0.0, 0.0], 5.0, |_| 1).is_none());
        assert!(raycast_voxel([0.0, 0.0, 0.0], [1.0, 0.0, 0.0], f32::NAN, |_| 1).is_none());
    }
}
