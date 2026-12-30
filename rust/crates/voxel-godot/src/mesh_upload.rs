use godot::classes::mesh::ArrayType;
use godot::prelude::*;
use voxel_mesher::ChunkMeshData;

/// Build Godot surface arrays (`VarArray`) for the opaque/cutout faces of `ChunkMeshData`.
/// Returns `None` if there are no opaque faces.
pub fn build_surface_arrays(data: &ChunkMeshData) -> Option<VarArray> {
    build_compacted_surface(data, &data.indices)
}

/// Build Godot surface arrays for translucent liquid faces (water).
/// Returns `None` if the chunk has no liquid faces.
pub fn build_translucent_surface_arrays(data: &ChunkMeshData) -> Option<VarArray> {
    build_compacted_surface(data, &data.translucent_indices)
}

/// Build one surface containing only the vertices referenced by `ccw_indices`,
/// so opaque and translucent surfaces don't duplicate each other's vertex data.
fn build_compacted_surface(data: &ChunkMeshData, ccw_indices: &[u32]) -> Option<VarArray> {
    if ccw_indices.is_empty() || data.positions.is_empty() {
        return None;
    }

    let mut remap: Vec<i32> = vec![-1; data.positions.len()];
    let mut vertices = PackedVector3Array::new();
    let mut normals = PackedVector3Array::new();
    let mut uvs = PackedVector2Array::new();
    let mut uv2s = PackedVector2Array::new();
    let mut colors = PackedColorArray::new();
    let mut local_indices: Vec<u32> = Vec::with_capacity(ccw_indices.len());

    for &src in ccw_indices {
        let s = src as usize;
        if remap[s] < 0 {
            remap[s] = vertices.len() as i32;
            let p = data.positions[s];
            let n = data.normals[s];
            let u = data.uvs[s];
            let u2 = data.uv2s[s];
            let c = data.colors[s];
            vertices.push(Vector3::new(p[0], p[1], p[2]));
            normals.push(Vector3::new(n[0], n[1], n[2]));
            uvs.push(Vector2::new(u[0], u[1]));
            uv2s.push(Vector2::new(u2[0], u2[1]));
            colors.push(Color::from_rgba(c[0], c[1], c[2], c[3]));
        }
        local_indices.push(remap[s] as u32);
    }

    let indices: PackedInt32Array = voxel_mesher::to_cw_indices(&local_indices)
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
