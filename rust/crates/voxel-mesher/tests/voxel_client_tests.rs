use std::path::Path;
use std::sync::Arc;
use std::time::{Duration, Instant};

use voxel_core::{
    generate_chunk, ChunkData, ChunkPos, DimChunkPos, DimensionId, LocalVoxelPos,
    PlayerKinematicsInput, CHUNK_SIZE, MC_DEFAULT_SLIPPERINESS, MC_WALK_SPEED,
};
use voxel_core::{LocalTransport, ServerPacket, ServerTransport};
use voxel_mesher::{build_chunk_mesh, ChunkNeighborhood, ClientWorld};
use voxel_schema::GameDataRegistry;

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
fn water_faces_go_to_translucent_surface_after_opaque_seabed() {
    // Regression: water and seabed shared one surface/material, so seabed side faces
    // emitted after the water top face (+Z/-Z order) were drawn un-tinted over the water.
    let reg = load_registry();
    let sand = reg.block_id("sand").unwrap();
    let water = reg.block_id("water").unwrap();
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    // 4x4 pool: stepped sand floor (y=4 everywhere, y=5 on half), water filling up to y=6.
    for x in 4..8 {
        for z in 4..8 {
            chunk.set(x, 4, z, sand);
            if z < 6 {
                chunk.set(x, 5, z, sand);
            } else {
                chunk.set(x, 5, z, water);
            }
            chunk.set(x, 6, z, water);
        }
    }

    let neighbors = ChunkNeighborhood::new(&chunk);
    let mesh = build_chunk_mesh(&chunk, &neighbors, &reg);
    assert!(!mesh.indices.is_empty());
    assert!(!mesh.translucent_indices.is_empty());
    assert_eq!(mesh.translucent_indices.len() % 3, 0);

    // Every translucent vertex must lie on a water cell boundary; every opaque one on sand.
    let opaque: std::collections::HashSet<u32> = mesh.indices.iter().copied().collect();
    let translucent: std::collections::HashSet<u32> =
        mesh.translucent_indices.iter().copied().collect();
    assert!(opaque.is_disjoint(&translucent));

    // The water top face sits at y=7; no opaque face may reach that height.
    let max_opaque_y = mesh
        .indices
        .iter()
        .map(|&i| mesh.positions[i as usize][1])
        .fold(f32::MIN, f32::max);
    let max_water_y = mesh
        .translucent_indices
        .iter()
        .map(|&i| mesh.positions[i as usize][1])
        .fold(f32::MIN, f32::max);
    assert!(max_opaque_y <= 6.0, "opaque max y {max_opaque_y}");
    assert!(
        (max_water_y - 7.0).abs() < 1e-5,
        "water max y {max_water_y}"
    );
    // Water is non-solid: it must never contribute collision triangles above the sand.
    assert!(mesh.collision_triangles.iter().all(|p| p[1] <= 6.0));
    assert!(voxel_mesher::is_translucent_liquid(water, &reg));
    assert!(!voxel_mesher::is_translucent_liquid(sand, &reg));
}

#[test]
fn water_does_not_build_walls_at_unloaded_or_water_chunk_borders() {
    // Regression: water side faces were emitted against not-yet-loaded neighbour chunks
    // (treated as air), showing as a translucent "water wall" while swimming.
    let reg = load_registry();
    let water = reg.block_id("water").unwrap();
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let mut east = ChunkData::new(ChunkPos::new(1, 0, 0));
    for x in 0..CHUNK_SIZE {
        for z in 0..CHUNK_SIZE {
            for y in 0..8 {
                chunk.set(x, y, z, water);
                east.set(x, y, z, water);
            }
        }
    }

    let face_count = |mesh: &voxel_mesher::ChunkMeshData, normal: [f32; 3]| {
        mesh.translucent_indices
            .chunks(6)
            .filter(|q| mesh.normals[q[0] as usize] == normal)
            .count()
    };

    // No neighbours at all: only the top surface (and bottom against missing below is allowed).
    let alone = build_chunk_mesh(&chunk, &ChunkNeighborhood::new(&chunk), &reg);
    for n in [
        [1.0, 0.0, 0.0],
        [-1.0, 0.0, 0.0],
        [0.0, 0.0, 1.0],
        [0.0, 0.0, -1.0],
    ] {
        assert_eq!(
            face_count(&alone, n),
            0,
            "unexpected water wall facing {n:?}"
        );
    }
    assert!(
        face_count(&alone, [0.0, 1.0, 0.0]) > 0,
        "water surface must remain"
    );

    // Loaded water neighbour: still no faces on the shared border.
    let mut with_east = ChunkNeighborhood::new(&chunk);
    with_east.set_neighbor(1, 0, 0, &east);
    let joined = build_chunk_mesh(&chunk, &with_east, &reg);
    assert_eq!(face_count(&joined, [1.0, 0.0, 0.0]), 0);
}

#[test]
fn client_world_remeshes_existing_chunk_when_neighbor_loads() {
    let reg = Arc::new(load_registry());
    let stone = reg.block_id("stone").unwrap();
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut cw = ClientWorld::new(Arc::clone(&reg), Box::new(client_tx));

    let dim = DimensionId::overworld();
    let a = DimChunkPos::new(dim.clone(), ChunkPos::new(0, 0, 0));
    let b = DimChunkPos::new(dim, ChunkPos::new(1, 0, 0));
    let mut ca = ChunkData::new(ChunkPos::new(0, 0, 0));
    let mut cb = ChunkData::new(ChunkPos::new(1, 0, 0));
    for y in 0..CHUNK_SIZE {
        for z in 0..CHUNK_SIZE {
            ca.set(15, y, z, stone);
            cb.set(0, y, z, stone);
        }
    }

    let wait_mesh_for = |cw: &mut ClientWorld, pos: &DimChunkPos| {
        for _ in 0..400 {
            cw.poll();
            if let Some((_, m)) = cw
                .drain_ready_meshes(16)
                .into_iter()
                .rev()
                .find(|(p, _)| p == pos)
            {
                return Some(m);
            }
            std::thread::sleep(Duration::from_millis(5));
        }
        None
    };
    let east_faces = |m: &voxel_mesher::ChunkMeshData| {
        m.indices
            .chunks(6)
            .filter(|q| m.normals[q[0] as usize] == [1.0, 0.0, 0.0])
            .count()
    };

    server_tx.send(ServerPacket::ChunkLoaded {
        pos: a.clone(),
        chunk: Arc::new(ca),
    });
    let first = wait_mesh_for(&mut cw, &a).expect("initial mesh for chunk A");
    assert!(
        east_faces(&first) > 0,
        "A's border faces exist before B loads"
    );

    server_tx.send(ServerPacket::ChunkLoaded {
        pos: b,
        chunk: Arc::new(cb),
    });
    let rebuilt = wait_mesh_for(&mut cw, &a).expect("chunk A must be remeshed after B loads");
    assert_eq!(
        east_faces(&rebuilt),
        0,
        "border faces culled once neighbour is known"
    );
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

#[test]
fn sweep_player_aabb_handles_floor_wall_and_unloaded_void_safety() {
    let reg = Arc::new(load_registry());
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut cw = ClientWorld::new(Arc::clone(&reg), Box::new(client_tx));

    // Unloaded chunk: void protection must freeze player on_ground=true with zero delta.
    let void_res = cw.sweep_player_aabb([2.5, 2.0, 2.5], 0.6, 1.8, [0.5, -1.0, 0.0]);
    assert_eq!(void_res.delta_applied, [0.0, 0.0, 0.0]);
    assert!(void_res.collided_y);
    assert!(void_res.on_ground);

    // Load chunk with a stone floor at y=0 and a wall at x=4, y=1..=2, z=2.
    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let stone = reg.block_id("stone").unwrap();
    for x in 0..CHUNK_SIZE {
        for z in 0..CHUNK_SIZE {
            chunk.set(x, 0, z, stone);
        }
    }
    chunk.set(4, 1, 2, stone);
    chunk.set(4, 2, 2, stone);
    server_tx.send(ServerPacket::ChunkLoaded {
        pos: dpos,
        chunk: Arc::new(chunk),
    });
    cw.poll();

    // Falling onto y=0 floor stops on ground.
    let floor_res = cw.sweep_player_aabb([2.5, 1.0, 2.5], 0.6, 1.8, [0.0, -0.5, 0.0]);
    assert!(floor_res.collided_y);
    assert!(floor_res.on_ground);
    assert_eq!(floor_res.delta_applied[1], 0.0);

    // Moving +X into wall at x=4 stops X.
    let wall_res = cw.sweep_player_aabb([3.6, 1.0, 2.5], 0.6, 1.8, [0.5, 0.0, 0.0]);
    assert!(wall_res.collided_x);
    assert_eq!(wall_res.delta_applied[0], 0.0);
}

#[test]
fn reload_registry_rebuilds_mesh_pool_and_remeshes_cached_chunks() {
    let reg = Arc::new(load_registry());
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut cw = ClientWorld::new(Arc::clone(&reg), Box::new(client_tx));

    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    chunk.set(8, 8, 8, reg.block_id("stone").unwrap());
    server_tx.send(ServerPacket::ChunkLoaded {
        pos: dpos,
        chunk: Arc::new(chunk),
    });
    cw.poll();

    // Drain initial mesh
    let mut meshes = Vec::new();
    for _ in 0..50 {
        cw.poll();
        meshes.extend(cw.drain_ready_meshes(8));
        if !meshes.is_empty() {
            break;
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    assert!(!meshes.is_empty(), "expected initial mesh");

    // Reload registry and verify cached chunk is re-meshed
    cw.reload_registry(Arc::new(load_registry()));
    let mut remeshed = Vec::new();
    for _ in 0..50 {
        cw.poll();
        remeshed.extend(cw.drain_ready_meshes(8));
        if !remeshed.is_empty() {
            break;
        }
        std::thread::sleep(Duration::from_millis(5));
    }
    assert!(
        !remeshed.is_empty(),
        "expected re-mesh after reload_registry"
    );
}

#[test]
fn to_cw_indices_flips_all_6_faces_for_godot_front_winding() {
    let reg = load_registry();
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    chunk.set(8, 8, 8, 1);

    let neighbors = ChunkNeighborhood::new(&chunk);
    let mesh = build_chunk_mesh(&chunk, &neighbors, &reg);
    let cw = voxel_mesher::to_cw_indices(&mesh.indices);
    assert_eq!(cw.len(), 36);

    for &tri in cw.as_chunks::<3>().0 {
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
        assert!(dot < 0.0, "Expected Godot CW winding dot < 0, got {dot}");
    }
}

#[test]
fn vertical_side_face_uvs_place_texture_top_at_higher_y() {
    let reg = load_registry();
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    chunk.set(8, 8, 8, 1);

    let neighbors = ChunkNeighborhood::new(&chunk);
    let mesh = build_chunk_mesh(&chunk, &neighbors, &reg);

    let mut checked = 0;
    for i in 0..mesh.positions.len() {
        let n = mesh.normals[i];
        if n[1] == 0.0 {
            let y = mesh.positions[i][1];
            let v = mesh.uvs[i][1];
            if (y - 9.0).abs() < 1e-5 {
                assert!(
                    (v - 0.0).abs() < 1e-5,
                    "top edge of side face must map to v=0.0, got {v}"
                );
                checked += 1;
            } else if (y - 8.0).abs() < 1e-5 {
                assert!(
                    (v - 1.0).abs() < 1e-5,
                    "bottom edge of side face must map to v=1.0, got {v}"
                );
                checked += 1;
            }
        }
    }
    assert_eq!(checked, 16);
}

#[test]
fn client_world_blocks_overlapping_placement_and_depenetrates_stuck_player() {
    let reg = Arc::new(load_registry());
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut cw = ClientWorld::new(Arc::clone(&reg), Box::new(client_tx));

    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let grass = reg.block_id("grass").unwrap();
    let planks = reg.block_id("planks").unwrap();
    for x in 0..CHUNK_SIZE {
        for z in 0..CHUNK_SIZE {
            chunk.set(x, 4, z, grass);
        }
    }
    chunk.set(5, 5, 5, planks);
    server_tx.send(ServerPacket::ChunkLoaded {
        pos: dpos,
        chunk: Arc::new(chunk),
    });
    cw.poll();

    // Mid-jump overlapping (6, 5, 5): cannot place solid planks there.
    assert!(!cw.can_place_item_at([5.80, 5.35, 5.40], 0.7, 1.75, [6, 5, 5], "planks"));
    // Jumping clear above (6, 5, 5) (foot_y = 6.02): can place solid planks under feet.
    assert!(cw.can_place_item_at([6.50, 6.02, 5.50], 0.7, 1.75, [6, 5, 5], "planks"));

    // If the player is already partially overlapping planks at (5, 5, 5), sweep_player_aabb
    // must push them out instead of freezing all axes.
    let side_stuck = cw.sweep_player_aabb([4.80, 5.35, 5.40], 0.7, 1.75, [0.0, -0.1, 0.0]);
    let resolved_x = side_stuck.min[0] + 0.35;
    assert!(
        resolved_x <= 4.65,
        "expected player foot center pushed clear of x=5.0, got {resolved_x}"
    );
    assert!(
        side_stuck.min[1] < 5.35,
        "expected player to continue falling once pushed clear, got min_y={}",
        side_stuck.min[1]
    );

    // Async pillar-jump landing slightly below top of (5, 5, 5) snaps cleanly onto y = 6.0.
    let top_stuck = cw.sweep_player_aabb([5.50, 5.93, 5.50], 0.7, 1.75, [0.0, -0.1, 0.0]);
    assert!(
        (top_stuck.min[1] - 6.0).abs() < 1e-3,
        "expected player to land on top of block y=6.0, got {}",
        top_stuck.min[1]
    );
    assert!(top_stuck.on_ground);
}

#[test]
fn sweep_player_aabb_ex_prevents_sneak_ledge_fall_and_clamps_landing() {
    let reg = Arc::new(load_registry());
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut cw = ClientWorld::new(Arc::clone(&reg), Box::new(client_tx));

    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let stone = reg.block_id("stone").unwrap();
    chunk.set(5, 5, 5, stone);
    server_tx.send(ServerPacket::ChunkLoaded {
        pos: dpos,
        chunk: Arc::new(chunk),
    });
    cw.poll();

    // Flush landing onto (5, 5, 5) top surface y = 6.0.
    let land = cw.sweep_player_aabb_ex([5.5, 6.06, 5.5], 0.7, 1.75, [0.0, -0.2, 0.0], false);
    assert!(land.on_ground);
    assert!((land.min[1] - 6.0).abs() < 1e-4);

    // Sneaking off the single-block pillar keeps player on y = 6.0 without falling.
    let mut foot = [5.5f32, 6.0, 5.5];
    for _ in 0..25 {
        let res = cw.sweep_player_aabb_ex(foot, 0.7, 1.75, [0.08, -0.05, 0.0], true);
        foot = [res.min[0] + 0.35, res.min[1], res.min[2] + 0.35];
        assert!(
            res.on_ground,
            "sneaking player should stay supported on ledge"
        );
        assert!((foot[1] - 6.0).abs() < 1e-4);
    }
    assert!(foot[0] <= 6.351 && foot[0] > 6.2);

    // Releasing sneak allows stepping off into air.
    let fall = cw.sweep_player_aabb_ex(foot, 0.7, 1.75, [0.25, -0.05, 0.0], false);
    let next_foot = [fall.min[0] + 0.35, fall.min[1], fall.min[2] + 0.35];
    let drop = cw.sweep_player_aabb_ex(next_foot, 0.7, 1.75, [0.0, -0.1, 0.0], false);
    assert!(!drop.on_ground);
}

#[test]
fn client_world_step_player_kinematics_matches_mc_jump_and_slipperiness() {
    let reg = Arc::new(load_registry());
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut cw = ClientWorld::new(Arc::clone(&reg), Box::new(client_tx));

    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    let stone = reg.block_id("stone").unwrap();
    for x in 0..CHUNK_SIZE {
        for z in 0..CHUNK_SIZE {
            chunk.set(x, 0, z, stone);
        }
    }
    server_tx.send(ServerPacket::ChunkLoaded {
        pos: dpos,
        chunk: Arc::new(chunk),
    });
    cw.poll();

    let dt = 1.0f32 / 60.0;
    let mut pos = [8.5f32, 1.0, 8.5];
    let mut vel = [0.0f32; 3];
    let mut on_ground = true;
    let mut peak_y = pos[1];
    for step in 0..70 {
        let out = cw.step_player_kinematics(PlayerKinematicsInput {
            foot_pos: pos,
            velocity: vel,
            wish_dir_xz: [0.0, 0.0],
            width: 0.7,
            height: 1.75,
            dt,
            base_speed: MC_WALK_SPEED,
            on_ground,
            is_sprinting: false,
            is_sneaking: false,
            is_shallow_water: false,
            jump_triggered: step == 0,
            ground_slipperiness: MC_DEFAULT_SLIPPERINESS,
        });
        pos = out.foot_pos;
        vel = out.velocity;
        on_ground = out.on_ground;
        peak_y = peak_y.max(pos[1]);
        if step > 2 && on_ground {
            break;
        }
    }
    assert!(
        (1.22..=1.28).contains(&(peak_y - 1.0)),
        "ClientWorld jump peak expected ~1.252 m, got {}",
        peak_y - 1.0
    );
    assert!(on_ground && (pos[1] - 1.0).abs() < 1e-4);

    // Friction deceleration on stone brings moving velocity down rapidly.
    let mut v = [MC_WALK_SPEED, 0.0, 0.0];
    let mut p = [5.5f32, 1.0, 8.5];
    for _ in 0..18 {
        let out = cw.step_player_kinematics(PlayerKinematicsInput {
            foot_pos: p,
            velocity: v,
            wish_dir_xz: [0.0, 0.0],
            width: 0.7,
            height: 1.75,
            dt,
            base_speed: MC_WALK_SPEED,
            on_ground: true,
            is_sprinting: false,
            is_sneaking: false,
            is_shallow_water: false,
            jump_triggered: false,
            ground_slipperiness: MC_DEFAULT_SLIPPERINESS,
        });
        p = out.foot_pos;
        v = out.velocity;
    }
    assert!(
        v[0] < 0.2,
        "stone slipperiness should decelerate player cleanly, remaining vx={}",
        v[0]
    );
}

#[test]
fn mesher_packs_ao_sky_and_block_light_into_vertex_colors() {
    use voxel_core::{compute_chunk_light_local, ChunkLight};
    use voxel_mesher::{is_translucent_liquid, GreedyMesher};

    let reg = Arc::new(load_registry());
    let stone = reg.block_id("stone").unwrap();
    let torch = reg.block_id("torch").unwrap();
    let water = reg.block_id("water").unwrap();

    assert!(
        !is_translucent_liquid(torch, &reg),
        "torch must render in opaque/cutout pass, not translucent water pass"
    );
    assert!(is_translucent_liquid(water, &reg));

    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    for z in 0..CHUNK_SIZE {
        for x in 0..CHUNK_SIZE {
            chunk.set(x, 0, z, stone);
            chunk.set(x, 12, z, stone); // solid roof blocking sky light inside room
        }
    }
    chunk.set(8, 1, 8, torch);
    compute_chunk_light_local(&mut chunk, &reg);

    let mesh = GreedyMesher::mesh(&chunk, &reg);
    assert!(
        mesh.translucent_indices.is_empty(),
        "torch chunk must not produce translucent liquid indices"
    );
    assert!(
        mesh.colors.iter().any(|c| c[2] >= 13.0 / 15.0 - 1e-3),
        "torch must pack high block light into COLOR.b"
    );
    assert!(
        mesh.colors.iter().any(|c| c[1] < 0.15),
        "under-roof floor must pack shadowed sky light into COLOR.g"
    );
    assert!(
        mesh.colors.iter().any(|c| c[1] > 0.95),
        "top of roof must pack full sky light into COLOR.g"
    );

    // ClientWorld processes ServerPacket::ChunkLightUpdated and triggers remesh.
    let (client_tx, server_tx) = LocalTransport::pair();
    let mut cw = ClientWorld::new(Arc::clone(&reg), Box::new(client_tx));
    let dpos = DimChunkPos::new(DimensionId::overworld(), ChunkPos::new(0, 0, 0));
    server_tx.send(ServerPacket::ChunkLoaded {
        pos: dpos.clone(),
        chunk: Arc::new(chunk),
    });
    for _ in 0..40 {
        cw.poll();
        if !cw.drain_ready_meshes(4).is_empty() {
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(2));
    }
    let mut bright_light = ChunkLight::new_dark();
    bright_light.data.fill(0xFF);
    server_tx.send(ServerPacket::ChunkLightUpdated {
        pos: dpos.clone(),
        light: Arc::new(bright_light),
    });
    let mut remeshed = false;
    for _ in 0..40 {
        cw.poll();
        if !cw.drain_ready_meshes(4).is_empty() {
            remeshed = true;
            break;
        }
        std::thread::sleep(std::time::Duration::from_millis(2));
    }
    assert!(
        remeshed,
        "ChunkLightUpdated must trigger client chunk remesh"
    );
}
