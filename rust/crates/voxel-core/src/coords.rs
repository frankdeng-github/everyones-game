use serde::{Deserialize, Serialize};

pub const CHUNK_SIZE: usize = 16;
pub const CHUNK_SIZE_I32: i32 = 16;
pub const CHUNK_VOLUME: usize = CHUNK_SIZE * CHUNK_SIZE * CHUNK_SIZE;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default, Serialize, Deserialize)]
pub struct ChunkPos {
    pub x: i32,
    pub y: i32,
    pub z: i32,
}

impl ChunkPos {
    #[inline]
    pub const fn new(x: i32, y: i32, z: i32) -> Self {
        Self { x, y, z }
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default, Serialize, Deserialize)]
pub struct WorldVoxelPos {
    pub x: i32,
    pub y: i32,
    pub z: i32,
}

impl WorldVoxelPos {
    #[inline]
    pub const fn new(x: i32, y: i32, z: i32) -> Self {
        Self { x, y, z }
    }
}

pub type VoxelCoord = WorldVoxelPos;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, Default, Serialize, Deserialize)]
pub struct LocalVoxelPos {
    pub x: u8,
    pub y: u8,
    pub z: u8,
}

impl LocalVoxelPos {
    #[inline]
    pub const fn new(x: u8, y: u8, z: u8) -> Self {
        Self { x, y, z }
    }

    #[inline]
    pub const fn index(self) -> usize {
        ((self.y as usize) * CHUNK_SIZE + (self.z as usize)) * CHUNK_SIZE + (self.x as usize)
    }
}

#[inline]
pub fn world_to_chunk_and_local(w: WorldVoxelPos) -> (ChunkPos, LocalVoxelPos) {
    let cx = w.x.div_euclid(CHUNK_SIZE_I32);
    let cy = w.y.div_euclid(CHUNK_SIZE_I32);
    let cz = w.z.div_euclid(CHUNK_SIZE_I32);
    let lx = w.x.rem_euclid(CHUNK_SIZE_I32) as u8;
    let ly = w.y.rem_euclid(CHUNK_SIZE_I32) as u8;
    let lz = w.z.rem_euclid(CHUNK_SIZE_I32) as u8;
    (ChunkPos::new(cx, cy, cz), LocalVoxelPos::new(lx, ly, lz))
}

#[inline]
pub fn chunk_and_local_to_world(c: ChunkPos, l: LocalVoxelPos) -> WorldVoxelPos {
    WorldVoxelPos::new(
        c.x * CHUNK_SIZE_I32 + l.x as i32,
        c.y * CHUNK_SIZE_I32 + l.y as i32,
        c.z * CHUNK_SIZE_I32 + l.z as i32,
    )
}
