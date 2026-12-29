use std::collections::HashMap;

use godot::classes::rendering_server::PrimitiveType;
use godot::classes::{RenderingServer, ShaderMaterial};
use godot::prelude::*;
use voxel_core::{DimChunkPos, DimensionId, CHUNK_SIZE_I32};
use voxel_mesher::ChunkMeshData;

use crate::mesh_upload::build_surface_arrays;

struct ChunkRidEntry {
    mesh_rid: Rid,
    instance_rid: Rid,
    vertex_count: i32,
}

/// Manages chunk mesh/instance RIDs directly via `RenderingServer::singleton()`,
/// avoiding per-chunk `MeshInstance3D` / `StaticBody3D` scene tree nodes.
pub struct RidChunkRenderer {
    chunks: HashMap<DimChunkPos, ChunkRidEntry>,
    total_vertices: i32,
    material_rid: Option<Rid>,
}

impl Default for RidChunkRenderer {
    fn default() -> Self {
        Self::new()
    }
}

impl RidChunkRenderer {
    pub fn new() -> Self {
        Self {
            chunks: HashMap::new(),
            total_vertices: 0,
            material_rid: None,
        }
    }

    pub fn set_material(&mut self, material: Option<&Gd<ShaderMaterial>>) {
        let mat_rid = material.map(|m| m.get_rid());
        self.material_rid = mat_rid;
        if let Some(rid) = mat_rid {
            let mut rs = RenderingServer::singleton();
            for entry in self.chunks.values() {
                rs.instance_geometry_set_material_override(entry.instance_rid, rid);
            }
        }
    }

    pub fn upload_chunk(&mut self, dpos: DimChunkPos, data: &ChunkMeshData, scenario: Option<Rid>) {
        self.remove_chunk(&dpos);

        let Some(arrays) = build_surface_arrays(data) else {
            return;
        };

        let mut rs = RenderingServer::singleton();
        let mesh_rid = rs.mesh_create();
        rs.mesh_add_surface_from_arrays(mesh_rid, PrimitiveType::TRIANGLES, &arrays);

        let instance_rid = rs.instance_create();
        rs.instance_set_base(instance_rid, mesh_rid);
        if let Some(scen) = scenario {
            rs.instance_set_scenario(instance_rid, scen);
        }

        let origin = Vector3::new(
            (dpos.pos.x * CHUNK_SIZE_I32) as f32,
            (dpos.pos.y * CHUNK_SIZE_I32) as f32,
            (dpos.pos.z * CHUNK_SIZE_I32) as f32,
        );
        rs.instance_set_transform(instance_rid, Transform3D::new(Basis::IDENTITY, origin));

        if let Some(mat_rid) = self.material_rid {
            rs.instance_geometry_set_material_override(instance_rid, mat_rid);
        }

        let vertex_count = data.positions.len() as i32;
        self.total_vertices += vertex_count;
        self.chunks.insert(
            dpos,
            ChunkRidEntry {
                mesh_rid,
                instance_rid,
                vertex_count,
            },
        );
    }

    pub fn remove_chunk(&mut self, dpos: &DimChunkPos) {
        if let Some(entry) = self.chunks.remove(dpos) {
            self.total_vertices -= entry.vertex_count;
            let mut rs = RenderingServer::singleton();
            rs.free_rid(entry.instance_rid);
            rs.free_rid(entry.mesh_rid);
        }
    }

    pub fn remove_stale_dimensions(&mut self, active_dim: &DimensionId) {
        let stale: Vec<DimChunkPos> = self
            .chunks
            .keys()
            .filter(|dpos| &dpos.dim != active_dim)
            .cloned()
            .collect();
        for dpos in stale {
            self.remove_chunk(&dpos);
        }
    }

    pub fn clear(&mut self) {
        if self.chunks.is_empty() {
            self.total_vertices = 0;
            return;
        }
        let mut rs = RenderingServer::singleton();
        for (_, entry) in self.chunks.drain() {
            rs.free_rid(entry.instance_rid);
            rs.free_rid(entry.mesh_rid);
        }
        self.total_vertices = 0;
    }

    pub fn chunk_count(&self) -> i32 {
        self.chunks.len() as i32
    }

    pub fn total_vertices(&self) -> i32 {
        self.total_vertices
    }
}
