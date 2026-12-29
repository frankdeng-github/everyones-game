use std::fmt;

use serde::{Deserialize, Serialize};
use voxel_schema::{DataError, ResourceId};

use crate::coords::ChunkPos;

#[derive(Debug, Clone, PartialEq, Eq, PartialOrd, Ord, Hash, Serialize, Deserialize)]
pub struct DimensionId(pub ResourceId);

impl DimensionId {
    pub fn overworld() -> Self {
        Self(ResourceId::parse("everyones_game:overworld").expect("valid overworld id"))
    }

    pub fn parse(raw: &str) -> Result<Self, DataError> {
        ResourceId::parse(raw).map(Self)
    }

    #[inline]
    pub fn as_str(&self) -> &str {
        self.0.as_str()
    }

    #[inline]
    pub fn resource_id(&self) -> &ResourceId {
        &self.0
    }
}

impl Default for DimensionId {
    fn default() -> Self {
        Self::overworld()
    }
}

impl fmt::Display for DimensionId {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        f.write_str(self.as_str())
    }
}

#[derive(Debug, Clone, PartialEq, Eq, Hash, Serialize, Deserialize)]
pub struct DimChunkPos {
    pub dim: DimensionId,
    pub pos: ChunkPos,
}

impl DimChunkPos {
    #[inline]
    pub fn new(dim: DimensionId, pos: ChunkPos) -> Self {
        Self { dim, pos }
    }
}
