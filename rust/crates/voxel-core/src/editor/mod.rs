use std::collections::VecDeque;

use voxel_schema::{GameDataRegistry, StructureDef};

use crate::world::{extract_structure_from_voxels, WorldVoxelPos};

/// Brush shape for voxel editing operations.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BrushShape {
    Box,
    Sphere,
    Replace { from_block: u16, to_block: u16 },
}

/// A single reversible voxel edit operation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct VoxelEditOp {
    pub pos: WorldVoxelPos,
    pub old_block: u16,
    pub new_block: u16,
}

/// A labeled batch of voxel edits for undo/redo history.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct EditBatch {
    pub label: String,
    pub ops: Vec<VoxelEditOp>,
}

/// Bounded undo/redo stack for voxel edit batches.
#[derive(Debug, Clone)]
pub struct EditHistory {
    max_entries: usize,
    undo_stack: VecDeque<EditBatch>,
    redo_stack: Vec<EditBatch>,
}

impl Default for EditHistory {
    fn default() -> Self {
        Self::new(64)
    }
}

impl EditHistory {
    pub fn new(max_entries: usize) -> Self {
        Self {
            max_entries: max_entries.max(1),
            undo_stack: VecDeque::new(),
            redo_stack: Vec::new(),
        }
    }

    pub fn push(&mut self, batch: EditBatch) {
        if batch.ops.is_empty() {
            return;
        }
        if self.undo_stack.len() >= self.max_entries {
            self.undo_stack.pop_front();
        }
        self.undo_stack.push_back(batch);
        self.redo_stack.clear();
    }

    pub fn pop_undo(&mut self) -> Option<EditBatch> {
        let batch = self.undo_stack.pop_back()?;
        self.redo_stack.push(batch.clone());
        Some(batch)
    }

    pub fn pop_redo(&mut self) -> Option<EditBatch> {
        let batch = self.redo_stack.pop()?;
        if self.undo_stack.len() >= self.max_entries {
            self.undo_stack.pop_front();
        }
        self.undo_stack.push_back(batch.clone());
        Some(batch)
    }

    pub fn can_undo(&self) -> bool {
        !self.undo_stack.is_empty()
    }

    pub fn can_redo(&self) -> bool {
        !self.redo_stack.is_empty()
    }

    pub fn clear(&mut self) {
        self.undo_stack.clear();
        self.redo_stack.clear();
    }
}

fn normalized_bounds(min: [i32; 3], max: [i32; 3]) -> ([i32; 3], [i32; 3]) {
    (
        [min[0].min(max[0]), min[1].min(max[1]), min[2].min(max[2])],
        [min[0].max(max[0]), min[1].max(max[1]), min[2].max(max[2])],
    )
}

/// Plans a solid axis-aligned box of voxels.
pub fn plan_brush_box(min: [i32; 3], max: [i32; 3], block_id: u16) -> Vec<(WorldVoxelPos, u16)> {
    let (lo, hi) = normalized_bounds(min, max);
    let mut ops = Vec::new();
    for y in lo[1]..=hi[1] {
        for z in lo[2]..=hi[2] {
            for x in lo[0]..=hi[0] {
                ops.push((WorldVoxelPos::new(x, y, z), block_id));
            }
        }
    }
    ops
}

/// Plans a sphere of voxels centered at `center` with `radius`.
pub fn plan_brush_sphere(
    center: [i32; 3],
    radius: f32,
    block_id: u16,
) -> Vec<(WorldVoxelPos, u16)> {
    if !radius.is_finite() || radius < 0.0 {
        return Vec::new();
    }
    let r_ceil = radius.ceil() as i32;
    let r_sq = radius * radius;
    let mut ops = Vec::new();
    for dy in -r_ceil..=r_ceil {
        for dz in -r_ceil..=r_ceil {
            for dx in -r_ceil..=r_ceil {
                let dist_sq = (dx * dx + dy * dy + dz * dz) as f32;
                if dist_sq <= r_sq {
                    ops.push((
                        WorldVoxelPos::new(center[0] + dx, center[1] + dy, center[2] + dz),
                        block_id,
                    ));
                }
            }
        }
    }
    ops
}

/// Plans a replacement brush over `[min, max]` that only replaces `from_id` with `to_id`.
pub fn plan_brush_replace<F: FnMut(WorldVoxelPos) -> u16>(
    min: [i32; 3],
    max: [i32; 3],
    from_id: u16,
    to_id: u16,
    mut read_voxel: F,
) -> Vec<(WorldVoxelPos, u16)> {
    let (lo, hi) = normalized_bounds(min, max);
    let mut ops = Vec::new();
    for y in lo[1]..=hi[1] {
        for z in lo[2]..=hi[2] {
            for x in lo[0]..=hi[0] {
                let pos = WorldVoxelPos::new(x, y, z);
                if read_voxel(pos) == from_id {
                    ops.push((pos, to_id));
                }
            }
        }
    }
    ops
}

/// Exports a bounded voxel region (max 32x32x32) into a `StructureDef`.
pub fn export_region_to_structure<F: FnMut(WorldVoxelPos) -> u16>(
    key: &str,
    name: &str,
    min: [i32; 3],
    max: [i32; 3],
    mut read_voxel: F,
    registry: &GameDataRegistry,
) -> Result<StructureDef, String> {
    let mut dims = [0usize; 3];
    for axis in 0..3 {
        if max[axis] < min[axis] {
            return Err(format!(
                "invalid bounds on axis {axis}: max {} < min {}",
                max[axis], min[axis]
            ));
        }
        let span = (max[axis] - min[axis] + 1) as usize;
        if span > 32 {
            return Err(format!(
                "region axis {axis} size {span} exceeds maximum 32x32x32"
            ));
        }
        dims[axis] = span;
    }

    let mut samples = Vec::with_capacity(dims[0] * dims[1] * dims[2]);
    for y in min[1]..=max[1] {
        for z in min[2]..=max[2] {
            for x in min[0]..=max[0] {
                samples.push(read_voxel(WorldVoxelPos::new(x, y, z)));
            }
        }
    }

    extract_structure_from_voxels(key, name, min, max, registry, |x, y, z| {
        let lx = (x - min[0]) as usize;
        let ly = (y - min[1]) as usize;
        let lz = (z - min[2]) as usize;
        let idx = (ly * dims[2] + lz) * dims[0] + lx;
        samples[idx]
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::HashMap;
    use std::path::Path;

    fn load_registry() -> GameDataRegistry {
        let data_dir = Path::new(env!("CARGO_MANIFEST_DIR"))
            .join("../../..")
            .join("data");
        GameDataRegistry::load_from_dir(&data_dir).expect("load data dir")
    }

    #[test]
    fn brush_box_sphere_and_replace_plan_expected_voxels() {
        let box_ops = plan_brush_box([1, 2, 3], [0, 1, 2], 5);
        assert_eq!(box_ops.len(), 8);
        assert!(box_ops.iter().all(|(_, id)| *id == 5));

        let sphere_ops = plan_brush_sphere([0, 0, 0], 1.0, 7);
        assert_eq!(sphere_ops.len(), 7); // center + 6 axial neighbors

        let mut world = HashMap::new();
        world.insert(WorldVoxelPos::new(0, 0, 0), 2);
        world.insert(WorldVoxelPos::new(1, 0, 0), 3);
        let replace_ops =
            plan_brush_replace([0, 0, 0], [1, 0, 0], 2, 9, |p| *world.get(&p).unwrap_or(&0));
        assert_eq!(replace_ops, vec![(WorldVoxelPos::new(0, 0, 0), 9)]);
    }

    #[test]
    fn edit_history_undo_redo_and_bound() {
        let mut hist = EditHistory::new(2);
        assert!(!hist.can_undo());
        assert!(!hist.can_redo());

        for i in 0..3 {
            hist.push(EditBatch {
                label: format!("b{i}"),
                ops: vec![VoxelEditOp {
                    pos: WorldVoxelPos::new(i, 0, 0),
                    old_block: 0,
                    new_block: 1,
                }],
            });
        }
        assert!(hist.can_undo());
        let b2 = hist.pop_undo().unwrap();
        assert_eq!(b2.label, "b2");
        assert!(hist.can_redo());
        let b1 = hist.pop_undo().unwrap();
        assert_eq!(b1.label, "b1");
        assert!(!hist.can_undo()); // b0 was evicted by bound=2

        let redo = hist.pop_redo().unwrap();
        assert_eq!(redo.label, "b1");
        hist.clear();
        assert!(!hist.can_undo());
        assert!(!hist.can_redo());
    }

    #[test]
    fn export_region_to_structure_enforces_limit_and_exports() {
        let reg = load_registry();
        let stone = reg.block_id("stone").unwrap();

        let too_big = export_region_to_structure(
            "too_big",
            "Too Big",
            [0, 0, 0],
            [32, 0, 0],
            |_| stone,
            &reg,
        );
        assert!(too_big.is_err());

        let ok = export_region_to_structure(
            "mini_pad",
            "Mini Pad",
            [0, 0, 0],
            [1, 0, 1],
            |_| stone,
            &reg,
        )
        .expect("export 2x1x2");
        assert_eq!(ok.size, [2, 1, 2]);
    }
}
