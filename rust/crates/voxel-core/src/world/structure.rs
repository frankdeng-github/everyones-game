use std::collections::{BTreeMap, HashMap};

use voxel_schema::{GameDataRegistry, StructureDef};

use crate::chunk::BlockId;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct StructureBlockWrite {
    pub x: i32,
    pub y: i32,
    pub z: i32,
    pub block_id: BlockId,
}

pub fn plan_structure_blocks(
    structure: &StructureDef,
    origin: [i32; 3],
    registry: &GameDataRegistry,
) -> Vec<StructureBlockWrite> {
    let mut writes = Vec::new();
    let mut char_buf = [0u8; 4];

    for (dy, layer) in structure.layers.iter().enumerate() {
        for (dz, row) in layer.iter().enumerate() {
            for (dx, ch) in row.chars().enumerate() {
                if ch == '.' || ch == ' ' {
                    continue;
                }
                let ch_key = ch.encode_utf8(&mut char_buf);
                let Some(block_key) = structure.palette.get(ch_key) else {
                    continue;
                };
                let Some(block_id) = registry.block_id(block_key) else {
                    continue;
                };
                writes.push(StructureBlockWrite {
                    x: origin[0] + dx as i32 - structure.anchor[0],
                    y: origin[1] + dy as i32 - structure.anchor[1],
                    z: origin[2] + dz as i32 - structure.anchor[2],
                    block_id,
                });
            }
        }
    }

    writes
}

pub fn extract_structure_from_voxels<F>(
    key: &str,
    name: &str,
    min: [i32; 3],
    max: [i32; 3],
    registry: &GameDataRegistry,
    get_block: F,
) -> Result<StructureDef, String>
where
    F: Fn(i32, i32, i32) -> BlockId,
{
    if key.is_empty()
        || !key
            .bytes()
            .all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'_')
    {
        return Err(format!(
            "invalid structure key '{key}': must match ^[a-z0-9_]+$"
        ));
    }

    let mut dims = [0usize; 3];
    for axis in 0..3 {
        if max[axis] < min[axis] {
            return Err(format!(
                "invalid bounds on axis {axis}: max {} < min {}",
                max[axis], min[axis]
            ));
        }
        let span = max[axis] - min[axis] + 1;
        if !(1..=32).contains(&span) {
            return Err(format!(
                "structure size on axis {axis} ({span}) must be in 1..=32"
            ));
        }
        dims[axis] = span as usize;
    }

    let [w, h, d] = dims;
    let air_id = registry.block_id("air").unwrap_or(0);
    let palette_chars: Vec<char> =
        "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789#*+=@%&-_~:;!?"
            .chars()
            .collect();

    let mut id_to_char: HashMap<BlockId, char> = HashMap::new();
    let mut palette: BTreeMap<String, String> = BTreeMap::new();
    let mut next_char_idx = 0usize;

    let mut layers = Vec::with_capacity(h);
    for dy in 0..h {
        let wy = min[1] + dy as i32;
        let mut layer = Vec::with_capacity(d);
        for dz in 0..d {
            let wz = min[2] + dz as i32;
            let mut row = String::with_capacity(w);
            for dx in 0..w {
                let wx = min[0] + dx as i32;
                let block_id = get_block(wx, wy, wz);
                if block_id == air_id {
                    row.push('.');
                    continue;
                }
                let ch = if let Some(&existing) = id_to_char.get(&block_id) {
                    existing
                } else {
                    let Some(block_def) = registry.block(block_id) else {
                        return Err(format!("unknown block id {block_id} at ({wx}, {wy}, {wz})"));
                    };
                    let Some(&ch) = palette_chars.get(next_char_idx) else {
                        return Err(
                            "too many distinct block types for single-char palette".to_string()
                        );
                    };
                    next_char_idx += 1;
                    id_to_char.insert(block_id, ch);
                    palette.insert(ch.to_string(), block_def.key.clone());
                    ch
                };
                row.push(ch);
            }
            layer.push(row);
        }
        layers.push(layer);
    }

    Ok(StructureDef {
        key: key.to_string(),
        name: name.to_string(),
        size: [w as u16, h as u16, d as u16],
        anchor: [(w as i32) / 2, 0, (d as i32) / 2],
        biomes: Vec::new(),
        palette,
        layers,
    })
}
