use voxel_world::{
    chunk_and_local_to_world, raycast_voxel, sweep_aabb, world_to_chunk_and_local, Aabb, ChunkData,
    ChunkPos, DimChunkPos, DimensionId, WorldVoxelPos, CHUNK_SIZE,
};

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
fn palette_round_trip_and_reserved_slots() {
    let mut chunk = ChunkData::new(ChunkPos::new(0, 0, 0));
    assert!(chunk.is_uniform());
    assert!(chunk.light().is_none());
    assert_eq!(chunk.state_meta(0), None);

    chunk.light_mut().set_sky(0, 15);
    chunk.light_mut().set_block(0, 12);
    assert_eq!(chunk.light().unwrap().get_sky(0), 15);
    assert_eq!(chunk.light().unwrap().get_block(0), 12);

    chunk.set_state_meta(42, 7);
    assert_eq!(chunk.state_meta(42), Some(7));

    chunk.set(1, 2, 3, 5);
    assert!(!chunk.is_uniform());
    assert_eq!(chunk.palette_len(), 2);
    assert_eq!(chunk.get(1, 2, 3), 5);

    for i in 0..300u16 {
        let x = (i as usize) % CHUNK_SIZE;
        let y = ((i as usize) / CHUNK_SIZE) % CHUNK_SIZE;
        let z = (i as usize) / (CHUNK_SIZE * CHUNK_SIZE);
        chunk.set(x, y, z, i + 10);
    }
    assert_eq!(chunk.palette_len(), 302);

    for y in 0..CHUNK_SIZE {
        for z in 0..CHUNK_SIZE {
            for x in 0..CHUNK_SIZE {
                chunk.set(x, y, z, 7);
            }
        }
    }
    assert!(chunk.is_uniform());
    assert_eq!(chunk.get(8, 8, 8), 7);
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
fn dimension_id_and_aabb_sweep_collision() {
    let ov = DimensionId::overworld();
    assert_eq!(ov.as_str(), "everyones_game:overworld");
    let dpos = DimChunkPos::new(ov, ChunkPos::new(1, 0, -2));
    assert_eq!(dpos.pos.z, -2);

    let aabb = Aabb::from_foot_center(1.5, 1.0, 1.5, 0.6, 1.6);
    // Floor at y=0, wall at x=2
    let is_solid = |x: i32, y: i32, _z: i32| y == 0 || (x == 2 && y >= 1);

    let res = sweep_aabb(aabb, [0.4, -0.2, 0.1], is_solid);
    assert!(res.collided_y);
    assert!(res.on_ground);
    assert!(res.collided_x);
    assert!(!res.collided_z);
    assert!((res.delta_applied[2] - 0.1).abs() < 1e-5);
}
