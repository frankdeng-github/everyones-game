use serde::{Deserialize, Serialize};
use voxel_data::GameDataRegistry;

pub const CHUNK_SIZE: usize = 16;
pub const CHUNK_VOLUME: usize = CHUNK_SIZE * CHUNK_SIZE * CHUNK_SIZE;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct ChunkPos {
    pub x: i32,
    pub y: i32,
    pub z: i32,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct VoxelCoord {
    pub x: i32,
    pub y: i32,
    pub z: i32,
}

#[derive(Debug, Clone)]
pub struct ChunkData {
    pub pos: ChunkPos,
    voxels: Vec<u16>,
}

impl ChunkData {
    pub fn new(pos: ChunkPos) -> Self {
        Self {
            pos,
            voxels: vec![0; CHUNK_VOLUME],
        }
    }

    #[inline]
    fn idx(x: usize, y: usize, z: usize) -> usize {
        (y * CHUNK_SIZE + z) * CHUNK_SIZE + x
    }

    pub fn get(&self, x: usize, y: usize, z: usize) -> u16 {
        self.voxels[Self::idx(x, y, z)]
    }

    pub fn set(&mut self, x: usize, y: usize, z: usize, id: u16) {
        let i = Self::idx(x, y, z);
        self.voxels[i] = id;
    }

    pub fn as_slice(&self) -> &[u16] {
        &self.voxels
    }
}

#[derive(Debug, Clone, Default)]
pub struct MeshBuffer {
    pub positions: Vec<[f32; 3]>,
    pub normals: Vec<[f32; 3]>,
    pub uvs: Vec<[f32; 2]>,
    pub uv2s: Vec<[f32; 2]>,
    pub indices: Vec<u32>,
}

pub struct GreedyMesher;

impl GreedyMesher {
    pub fn mesh(_chunk: &ChunkData, _registry: &GameDataRegistry) -> MeshBuffer {
        MeshBuffer::default()
    }
}

pub struct TerrainGenerator;

impl TerrainGenerator {
    pub fn generate_chunk(
        _seed: u64,
        pos: ChunkPos,
        _registry: &GameDataRegistry,
    ) -> ChunkData {
        ChunkData::new(pos)
    }
}
