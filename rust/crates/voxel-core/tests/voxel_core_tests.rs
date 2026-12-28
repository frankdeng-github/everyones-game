use std::path::Path;
use std::time::Instant;

use voxel_core::{
    build_chunk_mesh, chunk_and_local_to_world, generate_chunk, raycast_voxel,
    world_to_chunk_and_local, ChunkData, ChunkNeighborhood, ChunkPos, WorldVoxelPos, CHUNK_SIZE,
};
use voxel_data::GameDataRegistry;

fn load_registry() -> GameDataRegistry {
    let data_dir = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .join("data");
    GameDataRegistry::load_from_dir(&data_dir).expect("load data dir")
}

#[test]
fn coords_round_trip_negative_and_positive() {
    for wx in [-33, -17, -16, -1, 0, 1, 15, 16, 31] {
        for wy in [-16, 0, 16] {
            for wz in [-17, 0, 17] {
                let w = WorldVoxelPos::new(wx, wy, wz);
                let (c, l) = world_to_chunk_and_local(w);
                assert_eq!(chunk_and_local_to_world(c, l), w);
            }
        }
    }
}

#[test]
fn palette_round_trip() {
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    assert!(chunk.is_uniform());
    assert_eq!(chunk.palette_len(), 1);

    // Upgrade to Indexed8
    chunk.set(1, 2, 3, 5);
    assert!(!chunk.is_uniform());
    assert_eq!(chunk.palette_len(), 2);
    assert_eq!(chunk.get(1, 2, 3), 5);
    assert_eq!(chunk.get(0, 0, 0), 0);

    // Upgrade to Dense16 (>256 unique IDs)
    for i in 0..300u16 {
        let x = (i as usize) % CHUNK_SIZE;
        let y = ((i as usize) / CHUNK_SIZE) % CHUNK_SIZE;
        let z = (i as usize) / (CHUNK_SIZE * CHUNK_SIZE);
        chunk.set(x, y, z, i + 10);
    }
    assert_eq!(chunk.palette_len(), 302);
    for i in 0..300u16 {
        let x = (i as usize) % CHUNK_SIZE;
        let y = ((i as usize) / CHUNK_SIZE) % CHUNK_SIZE;
        let z = (i as usize) / (CHUNK_SIZE * CHUNK_SIZE);
        assert_eq!(chunk.get(x, y, z), i + 10);
    }

    // Downgrade back to Uniform
    for y in 0..CHUNK_SIZE {
        for z in 0..CHUNK_SIZE {
            for x in 0..CHUNK_SIZE {
                chunk.set(x, y, z, 7);
            }
        }
    }
    assert!(chunk.is_uniform());
    assert_eq!(chunk.palette_len(), 1);
    assert_eq!(chunk.get(8, 8, 8), 7);
}

#[test]
fn outward_ccw_normal_dot_product_positive_all_6_faces() {
    let reg = load_registry();
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    chunk.set(8, 8, 8, 1);

    let neighbors = ChunkNeighborhood::new(&chunk);
    let mesh = build_chunk_mesh(&chunk, &neighbors, &reg);
    assert_eq!(mesh.indices.len(), 36); // 6 faces * 2 tris * 3 indices

    for &tri in mesh.indices.as_chunks::<3>().0 {
        let p0 = mesh.positions[tri[0] as usize];
        let p1 = mesh.positions[tri[1] as usize];
        let p2 = mesh.positions[tri[2] as usize];
        let n = mesh.normals[tri[0] as usize];

        let e1 = [p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]];
        let e2 = [p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]];
        let cross = [
            e1[1] * e2[2] - e1[2] * e2[1],
            e1[2] * e2[0] - e1[0] * e2[2],
            e1[0] * e2[1] - e1[1] * e2[0],
        ];
        let dot = cross[0] * n[0] + cross[1] * n[1] + cross[2] * n[2];
        assert!(dot > 0.0, "Expected outward CCW normal dot > 0, got {dot}");
    }
}

#[test]
fn greedy_meshing_vertex_reduction_ge_50_percent() {
    let reg = load_registry();
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    for x in 0..CHUNK_SIZE {
        for z in 0..CHUNK_SIZE {
            chunk.set(x, 0, z, 1);
        }
    }

    let neighbors = ChunkNeighborhood::new(&chunk);
    let mesh = build_chunk_mesh(&chunk, &neighbors, &reg);

    // Naive meshing of 16x16x1 slab has at least 16*16*2*4 = 2048 vertices (top+bottom) + sides
    let naive_min_vertices = 16 * 16 * 2 * 4;
    assert!(
        mesh.positions.len() <= naive_min_vertices / 2,
        "Expected >= 50% vertex reduction, got {} vertices",
        mesh.positions.len()
    );
}

#[test]
fn ao_corner_darkening() {
    let reg = load_registry();
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    chunk.set(8, 8, 8, 3); // stone
    chunk.set(9, 9, 8, 3); // occluder next to +Y face of (8,8,8)

    let neighbors = ChunkNeighborhood::new(&chunk);
    let mesh = build_chunk_mesh(&chunk, &neighbors, &reg);

    let has_darkened = mesh.colors.iter().any(|c| c[0] < 0.99);
    assert!(has_darkened, "Expected at least one AO-darkened vertex");
}

#[test]
fn dda_exact_hit_and_face_normal() {
    let hit = raycast_voxel([0.5, 0.5, 0.5], [1.0, 0.0, 0.0], 10.0, |pos| {
        if pos == WorldVoxelPos::new(4, 0, 0) {
            3
        } else {
            0
        }
    })
    .expect("should hit");

    assert_eq!(hit.pos, WorldVoxelPos::new(4, 0, 0));
    assert_eq!(hit.normal, [-1, 0, 0]);
    assert_eq!(hit.block_id, 3);
}

#[test]
#[ignore]
fn bench_chunk_gen_and_greedy_mesh_under_2ms() {
    let reg = load_registry();
    let start = Instant::now();
    let mut total_verts = 0usize;

    for cx in 0..8 {
        for cz in 0..8 {
            let pos = ChunkPos::new(cx, 0, cz);
            let chunk = generate_chunk(pos, 42, &reg);
            let neighbors = ChunkNeighborhood::new(&chunk);
            let mesh = build_chunk_mesh(&chunk, &neighbors, &reg);
            total_verts += mesh.positions.len();
        }
    }

    let elapsed = start.elapsed();
    let mean_ms = elapsed.as_secs_f64() * 1000.0 / 64.0;
    println!(
        "64 chunks gen+mesh: total={elapsed:?}, mean_ms={mean_ms:.3}, total_verts={total_verts}"
    );
    assert!(mean_ms <= 2.0, "Expected mean_ms <= 2.0, got {mean_ms:.3}");
}
