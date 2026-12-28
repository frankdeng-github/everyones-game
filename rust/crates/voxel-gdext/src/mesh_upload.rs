use godot::classes::mesh::{ArrayType, PrimitiveType};
use godot::classes::{
    ArrayMesh, CollisionShape3D, ConcavePolygonShape3D, Material, Mesh, MeshInstance3D,
    ShaderMaterial, Shape3D, StaticBody3D,
};
use godot::prelude::*;
use voxel_client::ChunkMeshData;
use voxel_world::{ChunkPos, CHUNK_SIZE_I32};

/// Build a Godot `ArrayMesh` from `ChunkMeshData`.
/// Returns `None` if the mesh has no indices.
pub fn build_array_mesh(data: &ChunkMeshData) -> Option<Gd<ArrayMesh>> {
    if data.indices.is_empty() || data.positions.is_empty() {
        return None;
    }

    let vertices: PackedVector3Array = data
        .positions
        .iter()
        .map(|p| Vector3::new(p[0], p[1], p[2]))
        .collect();
    let normals: PackedVector3Array = data
        .normals
        .iter()
        .map(|n| Vector3::new(n[0], n[1], n[2]))
        .collect();
    let uvs: PackedVector2Array = data.uvs.iter().map(|u| Vector2::new(u[0], u[1])).collect();
    let uv2s: PackedVector2Array = data.uv2s.iter().map(|u| Vector2::new(u[0], u[1])).collect();
    let colors: PackedColorArray = data
        .colors
        .iter()
        .map(|c| Color::from_rgba(c[0], c[1], c[2], c[3]))
        .collect();
    let indices: PackedInt32Array = data.indices.iter().map(|&i| i as i32).collect();

    let mut arrays = VarArray::new();
    arrays.resize(ArrayType::MAX.ord() as usize, &Variant::nil());
    arrays.set(ArrayType::VERTEX.ord() as usize, &vertices.to_variant());
    arrays.set(ArrayType::NORMAL.ord() as usize, &normals.to_variant());
    arrays.set(ArrayType::TEX_UV.ord() as usize, &uvs.to_variant());
    arrays.set(ArrayType::TEX_UV2.ord() as usize, &uv2s.to_variant());
    arrays.set(ArrayType::COLOR.ord() as usize, &colors.to_variant());
    arrays.set(ArrayType::INDEX.ord() as usize, &indices.to_variant());

    let mut mesh = ArrayMesh::new_gd();
    mesh.add_surface_from_arrays(PrimitiveType::TRIANGLES, &arrays);
    Some(mesh)
}

/// Build a `ConcavePolygonShape3D` from `collision_triangles`.
pub fn build_collision_shape(data: &ChunkMeshData) -> Option<Gd<ConcavePolygonShape3D>> {
    if data.collision_triangles.is_empty() {
        return None;
    }
    let faces: PackedVector3Array = data
        .collision_triangles
        .iter()
        .map(|p| Vector3::new(p[0], p[1], p[2]))
        .collect();
    let mut shape = ConcavePolygonShape3D::new_gd();
    shape.set_faces(&faces);
    Some(shape)
}

/// Create or update a per-chunk `MeshInstance3D` + `StaticBody3D` + `CollisionShape3D`.
pub fn create_chunk_node(
    pos: ChunkPos,
    data: &ChunkMeshData,
    material: Option<&Gd<ShaderMaterial>>,
) -> Option<Gd<MeshInstance3D>> {
    let array_mesh = build_array_mesh(data)?;

    let mut mesh_inst = MeshInstance3D::new_alloc();
    mesh_inst.set_name(&format!("Chunk_{}_{}_{}", pos.x, pos.y, pos.z));
    mesh_inst.set_position(Vector3::new(
        (pos.x * CHUNK_SIZE_I32) as f32,
        (pos.y * CHUNK_SIZE_I32) as f32,
        (pos.z * CHUNK_SIZE_I32) as f32,
    ));
    mesh_inst.set_mesh(&array_mesh.upcast::<Mesh>());

    if let Some(mat) = material {
        mesh_inst.set_material_override(&mat.clone().upcast::<Material>());
    }

    if let Some(col_shape) = build_collision_shape(data) {
        let mut body = StaticBody3D::new_alloc();
        body.set_name("StaticBody3D");

        let mut shape_node = CollisionShape3D::new_alloc();
        shape_node.set_name("CollisionShape3D");
        shape_node.set_shape(&col_shape.upcast::<Shape3D>());

        body.add_child(&shape_node);
        mesh_inst.add_child(&body);
    }

    Some(mesh_inst)
}
