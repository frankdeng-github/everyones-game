use std::collections::HashMap;

use godot::classes::rendering_server::PrimitiveType;
use godot::classes::{RenderingServer, ShaderMaterial};
use godot::prelude::*;
use voxel_core::{DimChunkPos, DimensionId, CHUNK_SIZE_I32};
use voxel_mesher::ChunkMeshData;

use crate::mesh_upload::{build_surface_arrays, build_translucent_surface_arrays};

struct ChunkRidEntry {
    mesh_rid: Rid,
    instance_rid: Rid,
    vertex_count: i32,
    opaque_surface: Option<i32>,
    translucent_surface: Option<i32>,
}

/// Manages chunk mesh/instance RIDs directly via `RenderingServer::singleton()`,
/// avoiding per-chunk `MeshInstance3D` / `StaticBody3D` scene tree nodes.
///
/// Each chunk mesh has up to two surfaces: opaque/cutout terrain and translucent
/// liquids. They use separate materials so water is always blended after every
/// opaque face instead of in mesh index order.
pub struct RidChunkRenderer {
    chunks: HashMap<DimChunkPos, ChunkRidEntry>,
    total_vertices: i32,
    material_rid: Option<Rid>,
    water_material_rid: Option<Rid>,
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
            water_material_rid: None,
        }
    }

    /// Water falls back to the terrain material until a dedicated one is set.
    fn effective_water_material(&self) -> Option<Rid> {
        self.water_material_rid.or(self.material_rid)
    }

    fn apply_entry_materials(&self, entry: &ChunkRidEntry) {
        let mut rs = RenderingServer::singleton();
        if let (Some(idx), Some(mat)) = (entry.opaque_surface, self.material_rid) {
            rs.mesh_surface_set_material(entry.mesh_rid, idx, mat);
        }
        if let (Some(idx), Some(mat)) = (entry.translucent_surface, self.effective_water_material())
        {
            rs.mesh_surface_set_material(entry.mesh_rid, idx, mat);
        }
    }

    pub fn set_material(&mut self, material: Option<&Gd<ShaderMaterial>>) {
        self.material_rid = material.map(|m| m.get_rid());
        for entry in self.chunks.values() {
            self.apply_entry_materials(entry);
        }
    }

    pub fn set_water_material(&mut self, material: Option<&Gd<ShaderMaterial>>) {
        self.water_material_rid = material.map(|m| m.get_rid());
        for entry in self.chunks.values() {
            self.apply_entry_materials(entry);
        }
    }

    pub fn upload_chunk(&mut self, dpos: DimChunkPos, data: &ChunkMeshData, scenario: Option<Rid>) {
        self.remove_chunk(&dpos);

        let opaque = build_surface_arrays(data);
        let translucent = build_translucent_surface_arrays(data);
        if opaque.is_none() && translucent.is_none() {
            return;
        }

        let mut rs = RenderingServer::singleton();
        let mesh_rid = rs.mesh_create();
        let mut next_surface = 0i32;
        let mut opaque_surface = None;
        let mut translucent_surface = None;
        if let Some(arrays) = opaque {
            rs.mesh_add_surface_from_arrays(mesh_rid, PrimitiveType::TRIANGLES, &arrays);
            opaque_surface = Some(next_surface);
            next_surface += 1;
        }
        if let Some(arrays) = translucent {
            rs.mesh_add_surface_from_arrays(mesh_rid, PrimitiveType::TRIANGLES, &arrays);
            translucent_surface = Some(next_surface);
        }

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

        let vertex_count = data.positions.len() as i32;
        let entry = ChunkRidEntry {
            mesh_rid,
            instance_rid,
            vertex_count,
            opaque_surface,
            translucent_surface,
        };
        self.apply_entry_materials(&entry);
        self.total_vertices += vertex_count;
        self.chunks.insert(dpos, entry);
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

    pub fn translucent_chunk_count(&self) -> i32 {
        self.chunks
            .values()
            .filter(|e| e.translucent_surface.is_some())
            .count() as i32
    }

    pub fn total_vertices(&self) -> i32 {
        self.total_vertices
    }
}
