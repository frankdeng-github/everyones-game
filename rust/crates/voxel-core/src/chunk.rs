use std::collections::HashSet;

use crate::coords::{ChunkPos, CHUNK_SIZE, CHUNK_VOLUME};

pub type BlockId = u16;

#[derive(Debug, Clone)]
enum ChunkStorage {
    Uniform(BlockId),
    Indexed8 {
        palette: Vec<BlockId>,
        indices: Box<[u8; CHUNK_VOLUME]>,
    },
    Dense16 {
        voxels: Box<[BlockId; CHUNK_VOLUME]>,
    },
}

#[derive(Debug, Clone)]
pub struct ChunkData {
    pub pos: ChunkPos,
    storage: ChunkStorage,
}

impl ChunkData {
    pub fn new(pos: ChunkPos) -> Self {
        Self {
            pos,
            storage: ChunkStorage::Uniform(0),
        }
    }

    pub fn new_filled(pos: ChunkPos, fill: BlockId) -> Self {
        Self {
            pos,
            storage: ChunkStorage::Uniform(fill),
        }
    }

    #[inline]
    fn idx(x: usize, y: usize, z: usize) -> usize {
        debug_assert!(x < CHUNK_SIZE && y < CHUNK_SIZE && z < CHUNK_SIZE);
        (y * CHUNK_SIZE + z) * CHUNK_SIZE + x
    }

    #[inline]
    pub fn get(&self, x: usize, y: usize, z: usize) -> BlockId {
        let i = Self::idx(x, y, z);
        match &self.storage {
            ChunkStorage::Uniform(id) => *id,
            ChunkStorage::Indexed8 { palette, indices } => palette[indices[i] as usize],
            ChunkStorage::Dense16 { voxels } => voxels[i],
        }
    }

    pub fn set(&mut self, x: usize, y: usize, z: usize, id: BlockId) {
        let i = Self::idx(x, y, z);
        match &mut self.storage {
            ChunkStorage::Uniform(current) => {
                if *current == id {
                    return;
                }
                let old = *current;
                let palette = vec![old, id];
                let mut indices = Box::new([0u8; CHUNK_VOLUME]);
                indices[i] = 1;
                self.storage = ChunkStorage::Indexed8 { palette, indices };
            }
            ChunkStorage::Indexed8 { palette, indices } => {
                let current_id = palette[indices[i] as usize];
                if current_id == id {
                    return;
                }
                if let Some(p_idx) = palette.iter().position(|&b| b == id) {
                    indices[i] = p_idx as u8;
                } else if palette.len() < 256 {
                    let p_idx = palette.len() as u8;
                    palette.push(id);
                    indices[i] = p_idx;
                } else {
                    let mut voxels = Box::new([0u16; CHUNK_VOLUME]);
                    for (dst, &src_idx) in voxels.iter_mut().zip(indices.iter()) {
                        *dst = palette[src_idx as usize];
                    }
                    voxels[i] = id;
                    self.storage = ChunkStorage::Dense16 { voxels };
                }
                self.try_downgrade();
            }
            ChunkStorage::Dense16 { voxels } => {
                if voxels[i] == id {
                    return;
                }
                voxels[i] = id;
                self.try_downgrade();
            }
        }
    }

    fn try_downgrade(&mut self) {
        match &self.storage {
            ChunkStorage::Uniform(_) => {}
            ChunkStorage::Indexed8 { palette, indices } => {
                if palette.len() <= 1 {
                    let id = palette.first().copied().unwrap_or(0);
                    self.storage = ChunkStorage::Uniform(id);
                    return;
                }
                let first = indices[0];
                if indices.iter().all(|&idx| idx == first) {
                    self.storage = ChunkStorage::Uniform(palette[first as usize]);
                }
            }
            ChunkStorage::Dense16 { voxels } => {
                let first = voxels[0];
                if voxels.iter().all(|&v| v == first) {
                    self.storage = ChunkStorage::Uniform(first);
                }
            }
        }
    }

    #[inline]
    pub fn is_uniform(&self) -> bool {
        matches!(self.storage, ChunkStorage::Uniform(_))
    }

    pub fn palette_len(&self) -> usize {
        match &self.storage {
            ChunkStorage::Uniform(_) => 1,
            ChunkStorage::Indexed8 { palette, .. } => palette.len(),
            ChunkStorage::Dense16 { voxels } => {
                let mut set = HashSet::new();
                for &v in voxels.iter() {
                    set.insert(v);
                }
                set.len()
            }
        }
    }

    pub fn to_dense(&self) -> Vec<u16> {
        match &self.storage {
            ChunkStorage::Uniform(id) => vec![*id; CHUNK_VOLUME],
            ChunkStorage::Indexed8 { palette, indices } => {
                indices.iter().map(|&idx| palette[idx as usize]).collect()
            }
            ChunkStorage::Dense16 { voxels } => voxels.to_vec(),
        }
    }
}
