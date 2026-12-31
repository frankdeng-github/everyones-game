use voxel_schema::GameDataRegistry;

use voxel_core::{BlockId, ChunkData, CHUNK_SIZE, CHUNK_SIZE_I32};

#[derive(Debug, Clone, Default)]
pub struct ChunkMeshData {
    pub positions: Vec<[f32; 3]>,
    pub normals: Vec<[f32; 3]>,
    pub uvs: Vec<[f32; 2]>,
    pub uv2s: Vec<[f32; 2]>,
    pub colors: Vec<[f32; 4]>,
    /// Opaque / alpha-cutout faces (solid blocks, leaves).
    pub indices: Vec<u32>,
    /// Translucent liquid faces (non-solid transparent blocks such as water).
    /// Rendered as a separate surface so they sort after all opaque geometry.
    pub translucent_indices: Vec<u32>,
    pub collision_triangles: Vec<[f32; 3]>,
}

/// Liquids (non-solid + transparent + replaceable, e.g. water) are rendered in the translucent pass.
#[inline]
pub fn is_translucent_liquid(block_id: BlockId, registry: &GameDataRegistry) -> bool {
    if block_id == 0 {
        return false;
    }
    registry
        .block(block_id)
        .map(|b| !b.solid && b.transparent && b.replaceable)
        .unwrap_or(false)
}

/// Backward-compatible alias for `ARCHITECTURE.md`
pub type MeshBuffer = ChunkMeshData;

pub struct ChunkNeighborhood<'a> {
    chunks: [Option<&'a ChunkData>; 27],
}

impl<'a> ChunkNeighborhood<'a> {
    pub fn new(center: &'a ChunkData) -> Self {
        let mut chunks = [None; 27];
        chunks[13] = Some(center);
        Self { chunks }
    }

    pub fn set_neighbor(&mut self, dx: i32, dy: i32, dz: i32, chunk: &'a ChunkData) {
        if (-1..=1).contains(&dx) && (-1..=1).contains(&dy) && (-1..=1).contains(&dz) {
            let idx = ((dy + 1) * 3 + (dz + 1)) * 3 + (dx + 1);
            self.chunks[idx as usize] = Some(chunk);
        }
    }

    #[inline]
    pub fn get_block(&self, x: i32, y: i32, z: i32) -> BlockId {
        self.lookup(x, y, z).unwrap_or(0)
    }

    /// `None` when the chunk holding (x, y, z) is not loaded/provided.
    #[inline]
    pub fn lookup(&self, x: i32, y: i32, z: i32) -> Option<BlockId> {
        let dx = if x < 0 {
            -1
        } else if x >= CHUNK_SIZE_I32 {
            1
        } else {
            0
        };
        let dy = if y < 0 {
            -1
        } else if y >= CHUNK_SIZE_I32 {
            1
        } else {
            0
        };
        let dz = if z < 0 {
            -1
        } else if z >= CHUNK_SIZE_I32 {
            1
        } else {
            0
        };

        let idx = ((dy + 1) * 3 + (dz + 1)) * 3 + (dx + 1);
        self.chunks[idx as usize].map(|c| {
            let lx = (x - dx * CHUNK_SIZE_I32) as usize;
            let ly = (y - dy * CHUNK_SIZE_I32) as usize;
            let lz = (z - dz * CHUNK_SIZE_I32) as usize;
            c.get(lx, ly, lz)
        })
    }

    /// Sample `(sky_light, block_light)` in `0..=15` at `(x, y, z)`.
    /// Defaults to `(15, 0)` when a chunk has no computed `ChunkLight` or is above loaded chunks.
    #[inline]
    pub fn lookup_light(&self, x: i32, y: i32, z: i32) -> (u8, u8) {
        let dx = if x < 0 {
            -1
        } else if x >= CHUNK_SIZE_I32 {
            1
        } else {
            0
        };
        let dy = if y < 0 {
            -1
        } else if y >= CHUNK_SIZE_I32 {
            1
        } else {
            0
        };
        let dz = if z < 0 {
            -1
        } else if z >= CHUNK_SIZE_I32 {
            1
        } else {
            0
        };

        let idx = ((dy + 1) * 3 + (dz + 1)) * 3 + (dx + 1);
        match self.chunks[idx as usize] {
            Some(c) => match c.light() {
                Some(l) => {
                    let lx = (x - dx * CHUNK_SIZE_I32) as usize;
                    let ly = (y - dy * CHUNK_SIZE_I32) as usize;
                    let lz = (z - dz * CHUNK_SIZE_I32) as usize;
                    let vi = ChunkData::voxel_index(lx, ly, lz);
                    (l.get_sky(vi), l.get_block(vi))
                }
                None => (15, 0),
            },
            None => (15, 0),
        }
    }
}

pub struct GreedyMesher;

impl GreedyMesher {
    pub fn mesh(chunk: &ChunkData, registry: &GameDataRegistry) -> ChunkMeshData {
        let neighbors = ChunkNeighborhood::new(chunk);
        build_chunk_mesh(chunk, &neighbors, registry)
    }
}

#[derive(Clone, Copy, PartialEq, Eq)]
struct FaceCell {
    block_id: BlockId,
    tex_layer: u16,
    emissive: u8,
    sky_light: u8,
    block_light: u8,
    ao: [u8; 4],
}

#[inline]
fn is_occluding(block_id: BlockId, registry: &GameDataRegistry) -> bool {
    if block_id == 0 {
        return false;
    }
    registry
        .block(block_id)
        .map(|b| b.solid && !b.transparent)
        .unwrap_or(false)
}

#[inline]
fn ao_value(level: u8) -> f32 {
    match level {
        0 => 0.40,
        1 => 0.60,
        2 => 0.80,
        _ => 1.00,
    }
}

#[inline]
fn vertex_ao(side1: bool, side2: bool, corner: bool) -> u8 {
    if side1 && side2 {
        0
    } else {
        3 - (side1 as u8 + side2 as u8 + corner as u8)
    }
}

#[derive(Clone, Copy)]
struct FaceSpec {
    d: usize,
    u: usize,
    v: usize,
    normal: [i32; 3],
    is_pos: bool,
}

fn compute_face_ao(
    neighbors: &ChunkNeighborhood<'_>,
    registry: &GameDataRegistry,
    np: [i32; 3],
    u: usize,
    v: usize,
) -> [u8; 4] {
    let mut ao = [3u8; 4];
    let corners = [(0i32, 0i32), (1, 0), (1, 1), (0, 1)];
    for (ci, &(cu, cv)) in corners.iter().enumerate() {
        let su = if cu == 0 { -1 } else { 1 };
        let sv = if cv == 0 { -1 } else { 1 };

        let mut s1p = np;
        s1p[u] += su;
        let mut s2p = np;
        s2p[v] += sv;
        let mut cp = np;
        cp[u] += su;
        cp[v] += sv;

        let s1 = is_occluding(neighbors.get_block(s1p[0], s1p[1], s1p[2]), registry);
        let s2 = is_occluding(neighbors.get_block(s2p[0], s2p[1], s2p[2]), registry);
        let c = is_occluding(neighbors.get_block(cp[0], cp[1], cp[2]), registry);
        ao[ci] = vertex_ao(s1, s2, c);
    }
    ao
}

fn build_slice_mask(
    center: &ChunkData,
    neighbors: &ChunkNeighborhood<'_>,
    registry: &GameDataRegistry,
    face: FaceSpec,
    slice: i32,
    mask: &mut [Option<FaceCell>; CHUNK_SIZE * CHUNK_SIZE],
) {
    for iv in 0..CHUNK_SIZE_I32 {
        for iu in 0..CHUNK_SIZE_I32 {
            let mut p = [0i32; 3];
            p[face.d] = slice;
            p[face.u] = iu;
            p[face.v] = iv;

            let block_id = center.get(p[0] as usize, p[1] as usize, p[2] as usize);
            let cell_idx = (iv as usize) * CHUNK_SIZE + (iu as usize);
            if block_id == 0 {
                mask[cell_idx] = None;
                continue;
            }

            let np = [
                p[0] + face.normal[0],
                p[1] + face.normal[1],
                p[2] + face.normal[2],
            ];
            let neighbor = neighbors.lookup(np[0], np[1], np[2]);
            let neighbor_id = neighbor.unwrap_or(0);

            let visible =
                if neighbor.is_none() && face.d != 1 && is_translucent_liquid(block_id, registry) {
                    // Unknown horizontal neighbour (chunk not loaded yet): don't build a
                    // water wall at the chunk border; it is remeshed once the neighbour loads.
                    false
                } else if neighbor_id == 0 {
                    true
                } else if neighbor_id == block_id {
                    false
                } else {
                    registry
                        .block(neighbor_id)
                        .map(|b| b.transparent)
                        .unwrap_or(false)
                };

            if !visible {
                mask[cell_idx] = None;
                continue;
            }

            let block_def = registry.block(block_id);
            let tex_name = block_def.map(|b| match face.d {
                1 if face.is_pos => b.textures.top.as_str(),
                1 => b.textures.bottom.as_str(),
                _ => b.textures.side.as_str(),
            });
            let tex_layer = tex_name
                .and_then(|name| registry.texture_layer_by_name.get(name).copied())
                .unwrap_or(0);
            let emissive = block_def.map(|b| b.light_emission).unwrap_or(0);
            let (sky_light, raw_blk) = neighbors.lookup_light(np[0], np[1], np[2]);
            let block_light = raw_blk.max(emissive);
            let ao = compute_face_ao(neighbors, registry, np, face.u, face.v);

            mask[cell_idx] = Some(FaceCell {
                block_id,
                tex_layer,
                emissive,
                sky_light,
                block_light,
                ao,
            });
        }
    }
}

#[allow(clippy::too_many_arguments)]
fn emit_quad(
    mesh: &mut ChunkMeshData,
    registry: &GameDataRegistry,
    face: FaceSpec,
    slice: i32,
    iu: usize,
    iv: usize,
    w: usize,
    h: usize,
    cell: FaceCell,
) {
    let d_pos = (slice + if face.is_pos { 1 } else { 0 }) as f32;
    let u0 = iu as f32;
    let u1 = (iu + w) as f32;
    let v0 = iv as f32;
    let v1 = (iv + h) as f32;

    let make_pos = |uu: f32, vv: f32| -> [f32; 3] {
        let mut pos = [0.0f32; 3];
        pos[face.d] = d_pos;
        pos[face.u] = uu;
        pos[face.v] = vv;
        pos
    };

    let p00 = make_pos(u0, v0);
    let p10 = make_pos(u1, v0);
    let p11 = make_pos(u1, v1);
    let p01 = make_pos(u0, v1);

    let base_idx = mesh.positions.len() as u32;
    mesh.positions.extend_from_slice(&[p00, p10, p11, p01]);

    let n_f32 = [
        face.normal[0] as f32,
        face.normal[1] as f32,
        face.normal[2] as f32,
    ];
    mesh.normals.extend_from_slice(&[n_f32; 4]);

    let wf = w as f32;
    let hf = h as f32;
    let face_uvs = if face.v == 1 {
        [[0.0, hf], [wf, hf], [wf, 0.0], [0.0, 0.0]]
    } else {
        [[0.0, 0.0], [wf, 0.0], [wf, hf], [0.0, hf]]
    };
    mesh.uvs.extend_from_slice(&face_uvs);

    let uv2 = [cell.tex_layer as f32, cell.emissive as f32];
    mesh.uv2s.extend_from_slice(&[uv2; 4]);

    let sky_f = cell.sky_light as f32 / 15.0;
    let blk_f = cell.block_light as f32 / 15.0;
    for &a in &cell.ao {
        let av = ao_value(a);
        mesh.colors.push([av, sky_f, blk_f, 1.0]);
    }

    // Determine winding so (v1 - v0) x (v2 - v0) . normal > 0
    let e1 = [p10[0] - p00[0], p10[1] - p00[1], p10[2] - p00[2]];
    let e2 = [p11[0] - p00[0], p11[1] - p00[1], p11[2] - p00[2]];
    let cross = [
        e1[1] * e2[2] - e1[2] * e2[1],
        e1[2] * e2[0] - e1[0] * e2[2],
        e1[0] * e2[1] - e1[1] * e2[0],
    ];
    let ccw_forward = cross[0] * n_f32[0] + cross[1] * n_f32[1] + cross[2] * n_f32[2] > 0.0;

    let flip_diag = cell.ao[0] + cell.ao[2] < cell.ao[1] + cell.ao[3];
    let tri_indices: [u32; 6] = match (ccw_forward, flip_diag) {
        (true, false) => [0, 1, 2, 0, 2, 3],
        (true, true) => [1, 2, 3, 1, 3, 0],
        (false, false) => [0, 2, 1, 0, 3, 2],
        (false, true) => [1, 3, 2, 1, 0, 3],
    };

    let is_solid = registry
        .block(cell.block_id)
        .map(|b| b.solid)
        .unwrap_or(false);
    let translucent = is_translucent_liquid(cell.block_id, registry);

    for &ti in &tri_indices {
        let v_idx = base_idx + ti;
        if translucent {
            mesh.translucent_indices.push(v_idx);
        } else {
            mesh.indices.push(v_idx);
        }
        if is_solid {
            mesh.collision_triangles
                .push(mesh.positions[v_idx as usize]);
        }
    }
}

/// Convert right-handed CCW triangle indices to CW front-face winding (e.g. Godot 4 ArrayMesh).
pub fn to_cw_indices(ccw_indices: &[u32]) -> Vec<u32> {
    let mut out = Vec::with_capacity(ccw_indices.len());
    for tri in ccw_indices.as_chunks::<3>().0 {
        out.push(tri[0]);
        out.push(tri[2]);
        out.push(tri[1]);
    }
    out
}

fn greedy_merge_slice(
    mesh: &mut ChunkMeshData,
    registry: &GameDataRegistry,
    face: FaceSpec,
    slice: i32,
    mask: &mut [Option<FaceCell>; CHUNK_SIZE * CHUNK_SIZE],
) {
    for iv in 0..CHUNK_SIZE {
        let mut iu = 0;
        while iu < CHUNK_SIZE {
            let start_idx = iv * CHUNK_SIZE + iu;
            let Some(cell) = mask[start_idx] else {
                iu += 1;
                continue;
            };

            let mut w = 1;
            while iu + w < CHUNK_SIZE && mask[iv * CHUNK_SIZE + iu + w] == Some(cell) {
                w += 1;
            }

            let mut h = 1;
            'height: while iv + h < CHUNK_SIZE {
                for k in 0..w {
                    if mask[(iv + h) * CHUNK_SIZE + iu + k] != Some(cell) {
                        break 'height;
                    }
                }
                h += 1;
            }

            for dv in 0..h {
                for du in 0..w {
                    mask[(iv + dv) * CHUNK_SIZE + iu + du] = None;
                }
            }

            emit_quad(mesh, registry, face, slice, iu, iv, w, h, cell);
            iu += w;
        }
    }
}

pub fn build_chunk_mesh(
    center: &ChunkData,
    neighbors: &ChunkNeighborhood<'_>,
    registry: &GameDataRegistry,
) -> ChunkMeshData {
    let mut mesh = ChunkMeshData::default();
    if center.is_uniform() && center.get(0, 0, 0) == 0 {
        return mesh;
    }

    // 6 faces: (+X, -X, +Y, -Y, +Z, -Z)
    let faces = [
        FaceSpec {
            d: 0,
            u: 2,
            v: 1,
            normal: [1, 0, 0],
            is_pos: true,
        },
        FaceSpec {
            d: 0,
            u: 2,
            v: 1,
            normal: [-1, 0, 0],
            is_pos: false,
        },
        FaceSpec {
            d: 1,
            u: 0,
            v: 2,
            normal: [0, 1, 0],
            is_pos: true,
        },
        FaceSpec {
            d: 1,
            u: 0,
            v: 2,
            normal: [0, -1, 0],
            is_pos: false,
        },
        FaceSpec {
            d: 2,
            u: 0,
            v: 1,
            normal: [0, 0, 1],
            is_pos: true,
        },
        FaceSpec {
            d: 2,
            u: 0,
            v: 1,
            normal: [0, 0, -1],
            is_pos: false,
        },
    ];

    let mut mask: [Option<FaceCell>; CHUNK_SIZE * CHUNK_SIZE] = [None; CHUNK_SIZE * CHUNK_SIZE];

    for &face in &faces {
        for slice in 0..CHUNK_SIZE_I32 {
            build_slice_mask(center, neighbors, registry, face, slice, &mut mask);
            greedy_merge_slice(&mut mesh, registry, face, slice, &mut mask);
        }
    }

    mesh
}
