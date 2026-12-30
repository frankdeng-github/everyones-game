use godot::classes::mesh::ArrayType;
use godot::prelude::*;
use voxel_mesher::ChunkMeshData;

/// Build Godot surface arrays (`VarArray`) from `ChunkMeshData`.
/// Returns `None` if the mesh has no indices or positions.
pub fn build_surface_arrays(data: &ChunkMeshData) -> Option<VarArray> {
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
    let indices: PackedInt32Array = voxel_mesher::to_cw_indices(&data.indices)
        .into_iter()
        .map(|i| i as i32)
        .collect();

    let mut arrays = VarArray::new();
    arrays.resize(ArrayType::MAX.ord() as usize, &Variant::nil());
    arrays.set(ArrayType::VERTEX.ord() as usize, &vertices.to_variant());
    arrays.set(ArrayType::NORMAL.ord() as usize, &normals.to_variant());
    arrays.set(ArrayType::TEX_UV.ord() as usize, &uvs.to_variant());
    arrays.set(ArrayType::TEX_UV2.ord() as usize, &uv2s.to_variant());
    arrays.set(ArrayType::COLOR.ord() as usize, &colors.to_variant());
    arrays.set(ArrayType::INDEX.ord() as usize, &indices.to_variant());

    Some(arrays)
}
