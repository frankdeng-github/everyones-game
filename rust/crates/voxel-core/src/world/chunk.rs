use std::collections::{HashMap, HashSet};

use crate::coords::{ChunkPos, CHUNK_SIZE, CHUNK_VOLUME};

pub type BlockId = u16;

/// Packed 4-bit sky light (high nibble) + 4-bit block light (low nibble) per voxel.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ChunkLight {
    pub data: Box<[u8; CHUNK_VOLUME]>,
}

impl ChunkLight {
    pub fn new_dark() -> Self {
        Self {
            data: Box::new([0u8; CHUNK_VOLUME]),
        }
    }

    #[inline]
    pub fn get_sky(&self, idx: usize) -> u8 {
        (self.data[idx] >> 4) & 0x0F
    }

    #[inline]
    pub fn set_sky(&mut self, idx: usize, level: u8) {
        self.data[idx] = (self.data[idx] & 0x0F) | ((level & 0x0F) << 4);
    }

    #[inline]
    pub fn get_block(&self, idx: usize) -> u8 {
        self.data[idx] & 0x0F
    }

    #[inline]
    pub fn set_block(&mut self, idx: usize, level: u8) {
        self.data[idx] = (self.data[idx] & 0xF0) | (level & 0x0F);
    }
}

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
    light: Option<Box<ChunkLight>>,
    state_meta: Option<HashMap<u16, u16>>,
}

impl ChunkData {
    pub fn new(pos: ChunkPos) -> Self {
        Self {
            pos,
            storage: ChunkStorage::Uniform(0),
            light: None,
            state_meta: None,
        }
    }

    pub fn new_filled(pos: ChunkPos, fill: BlockId) -> Self {
        Self {
            pos,
            storage: ChunkStorage::Uniform(fill),
            light: None,
            state_meta: None,
        }
    }

    pub fn from_dense(pos: ChunkPos, voxels: &[u16]) -> Self {
        if voxels.len() != CHUNK_VOLUME {
            return Self::new(pos);
        }
        let first = voxels[0];
        let mut palette = Vec::with_capacity(16);
        palette.push(first);
        let mut indices = Box::new([0u8; CHUNK_VOLUME]);
        for (i, &v) in voxels.iter().enumerate() {
            if v == first {
                continue;
            }
            if let Some(pidx) = palette.iter().position(|&b| b == v) {
                indices[i] = pidx as u8;
            } else if palette.len() < 256 {
                let pidx = palette.len() as u8;
                palette.push(v);
                indices[i] = pidx;
            } else {
                let dense: Box<[BlockId; CHUNK_VOLUME]> =
                    voxels.to_vec().into_boxed_slice().try_into().unwrap();
                return Self {
                    pos,
                    storage: ChunkStorage::Dense16 { voxels: dense },
                    light: None,
                    state_meta: None,
                };
            }
        }
        let storage = if palette.len() == 1 {
            ChunkStorage::Uniform(first)
        } else {
            ChunkStorage::Indexed8 { palette, indices }
        };
        Self {
            pos,
            storage,
            light: None,
            state_meta: None,
        }
    }

    #[inline]
    pub fn voxel_index(x: usize, y: usize, z: usize) -> usize {
        debug_assert!(x < CHUNK_SIZE && y < CHUNK_SIZE && z < CHUNK_SIZE);
        (y * CHUNK_SIZE + z) * CHUNK_SIZE + x
    }

    #[inline]
    fn idx(x: usize, y: usize, z: usize) -> usize {
        Self::voxel_index(x, y, z)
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

    #[inline]
    pub fn palette_ids(&self) -> Option<&[BlockId]> {
        match &self.storage {
            ChunkStorage::Uniform(id) => Some(std::slice::from_ref(id)),
            ChunkStorage::Indexed8 { palette, .. } => Some(palette.as_slice()),
            ChunkStorage::Dense16 { .. } => None,
        }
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

    #[inline]
    pub fn light(&self) -> Option<&ChunkLight> {
        self.light.as_deref()
    }

    pub fn light_mut(&mut self) -> &mut ChunkLight {
        self.light
            .get_or_insert_with(|| Box::new(ChunkLight::new_dark()))
    }

    pub fn set_light(&mut self, light: ChunkLight) {
        self.light = Some(Box::new(light));
    }

    #[inline]
    pub fn state_meta(&self, idx: u16) -> Option<u16> {
        self.state_meta.as_ref().and_then(|m| m.get(&idx).copied())
    }

    pub fn set_state_meta(&mut self, idx: u16, val: u16) {
        self.state_meta
            .get_or_insert_with(HashMap::new)
            .insert(idx, val);
    }

    pub fn clear_state_meta(&mut self, idx: u16) {
        if let Some(m) = &mut self.state_meta {
            m.remove(&idx);
            if m.is_empty() {
                self.state_meta = None;
            }
        }
    }
}
