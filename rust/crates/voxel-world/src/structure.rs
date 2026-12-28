use voxel_data::{GameDataRegistry, StructureDef};

use crate::chunk::BlockId;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct StructureBlockWrite {
    pub x: i32,
    pub y: i32,
    pub z: i32,
    pub block_id: BlockId,
}

pub fn plan_structure_blocks(
    _structure: &StructureDef,
    _origin: [i32; 3],
    _registry: &GameDataRegistry,
) -> Vec<StructureBlockWrite> {
    Vec::new()
}

pub fn extract_structure_from_voxels<F>(
    _key: &str,
    _name: &str,
    _min: [i32; 3],
    _max: [i32; 3],
    _registry: &GameDataRegistry,
    _get_block: F,
) -> Result<StructureDef, String>
where
    F: Fn(i32, i32, i32) -> BlockId,
{
    Err("not implemented".to_string())
}
