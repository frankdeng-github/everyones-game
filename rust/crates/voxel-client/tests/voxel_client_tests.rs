use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};

use voxel_client::{build_chunk_mesh, ChunkNeighborhood, ClientWorld};
use voxel_data::GameDataRegistry;
use voxel_protocol::{LocalTransport, ServerPacket, ServerTransport};
use voxel_world::{
    generate_chunk, ChunkData, ChunkPos, DimChunkPos, DimensionId, LocalVoxelPos, CHUNK_SIZE,
};

fn load_registry() -> GameDataRegistry {
    let data_dir = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .join("data");
    GameDataRegistry::load_from_dir(&data_dir).expect("load data dir")
}

#[test]
fn outward_ccw_normal_dot_product_positive_all_6_faces() {
    let reg = load_registry();
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    chunk.set(8, 8, 8, 1);

    let neighbors = ChunkNeighborhood::new(&chunk);
    let mesh = build_chunk_mesh(&chunk, &neighbors, &reg);
    assert_eq!(mesh.indices.len(), 36);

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
    chunk.set(8, 8, 8, 3);
    chunk.set(9, 9, 8, 3);

    let neighbors = ChunkNeighborhood::new(&chunk);
    let mesh = build_chunk_mesh(&chunk, &neighbors, &reg);

    let has_darkened = mesh.colors.iter().any(|c| c[0] < 0.99);
    assert!(has_darkened, "Expected at least one AO-darkened vertex");
}

#[test]
fn client_world_handles_chunk_load_delta_unload_and_raycast() {
    let reg = Arc::new(load_registry());
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut cw = ClientWorld::new(Arc::clone(&reg), Box::new(client_tx));

    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    chunk.set(4, 0, 0, reg.block_id("stone").unwrap());
    server_tx.send(ServerPacket::ChunkLoaded {
        pos: dpos.clone(),
        chunk: Arc::new(chunk),
    });

    cw.poll();
    assert_eq!(cw.cached_chunk_count(), 1);
    let hit = cw
        .raycast_voxel([0.5, 0.5, 0.5], [1.0, 0.0, 0.0], 10.0)
        .expect("client raycast should hit stone");
    assert_eq!(hit.pos.x, 4);

    // BlockDelta removes stone -> raycast misses
    server_tx.send(ServerPacket::BlockDelta {
        pos: dpos.clone(),
        local: LocalVoxelPos::new(4, 0, 0),
        block_id: 0,
    });
    cw.poll();
    assert!(cw
        .raycast_voxel([0.5, 0.5, 0.5], [1.0, 0.0, 0.0], 10.0)
        .is_none());

    // Wait briefly for mesh pool
    for _ in 0..20 {
        cw.poll();
        if !cw.drain_ready_meshes(8).is_empty() {
            break;
        }
        std::thread::sleep(Duration::from_millis(5));
    }

    // Unload
    server_tx.send(ServerPacket::ChunkUnloaded { pos: dpos.clone() });
    cw.poll();
    assert_eq!(cw.cached_chunk_count(), 0);
    assert_eq!(cw.drain_unloaded_chunks(), vec![dpos]);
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
