use voxel_core::{
    aabb_intersects_voxel, chunk_and_local_to_world, depenetrate_aabb, is_aabb_colliding,
    raycast_voxel, step_player_kinematics, sweep_aabb, sweep_aabb_ex, world_to_chunk_and_local,
    Aabb, ChunkData, ChunkPos, DimChunkPos, DimensionId, PlayerKinematicsInput, WorldVoxelPos,
    CHUNK_SIZE, MC_DEFAULT_SLIPPERINESS, MC_WALK_SPEED, PLAYER_COLLIDER_HEIGHT,
    PLAYER_COLLIDER_WIDTH,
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

#[test]
fn preview_is_deterministic_and_fast_128x128() {
    use std::time::Instant;
    use voxel_core::preview::generate_map_preview;
    use voxel_schema::{GameDataRegistry, WorldPresetDef};

    let data_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data");
    let registry = GameDataRegistry::load_from_dir(&data_dir).expect("load data");
    let preset: Option<&WorldPresetDef> = registry.active_map_preset();

    let t0 = Instant::now();
    let a = generate_map_preview(&registry, preset, 0, 0, 128, 2);
    let elapsed = t0.elapsed();
    let b = generate_map_preview(&registry, preset, 0, 0, 128, 2);

    assert_eq!(a.size, 128);
    assert_eq!(a.step, 2);
    assert_eq!(a.cells.len(), 128 * 128);
    assert_eq!(a.heights.len(), 128 * 128);
    assert_eq!(a.water_mask.len(), 128 * 128);
    assert_eq!(a.cells, b.cells);
    assert_eq!(a.heights, b.heights);
    assert_eq!(a.water_mask, b.water_mask);
    assert!(
        elapsed.as_millis() < 120,
        "128x128 preview took {:?}, expected < 120ms",
        elapsed
    );
}

#[test]
fn preview_region_overrides_apply_biome_and_flatten() {
    use voxel_core::noise::GradientNoise;
    use voxel_core::preview::sample_column;
    use voxel_schema::{
        GameDataRegistry, MapRegionOverride, MapRegionShape, WorldGenParams, WorldPresetDef,
    };

    let data_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data");
    let registry = GameDataRegistry::load_from_dir(&data_dir).expect("load data");
    let target_biome_idx = registry.biomes.len().saturating_sub(1);
    let target_biome_key = registry.biomes[target_biome_idx].key.clone();

    let preset = WorldPresetDef {
        key: "test_override".to_string(),
        name: "Test Override".to_string(),
        description: String::new(),
        seed: 42,
        spawn: [0, 8, 0],
        gen: WorldGenParams::default(),
        enabled_biomes: vec![],
        region_overrides: vec![MapRegionOverride {
            id: "flat_circle".to_string(),
            name: "Flat Circle".to_string(),
            shape: MapRegionShape::Circle,
            center_x: 0,
            center_z: 0,
            radius_x: 20,
            radius_z: 20,
            biome: Some(target_biome_key),
            height_offset: 0,
            flatten_height: Some(25),
        }],
        markers: vec![],
    };

    let h_noise = GradientNoise::new(preset.seed);
    let b_noise = GradientNoise::new(preset.seed.wrapping_add(0x1234_5678_9ABC_DEF0));
    let center = sample_column(0, 0, &registry, Some(&preset), &h_noise, &b_noise);
    assert_eq!(center.biome_index, target_biome_idx);
    assert_eq!(center.height, 25);
}

#[test]
fn different_presets_produce_different_terrain_and_sea_levels() {
    use voxel_core::TerrainGenerator;
    use voxel_schema::{GameDataRegistry, WorldGenParams, WorldPresetDef};

    let data_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data");
    let registry = GameDataRegistry::load_from_dir(&data_dir).unwrap();
    let preset_low = WorldPresetDef {
        key: "low_sea".to_string(),
        name: "Low Sea".to_string(),
        description: String::new(),
        seed: 77,
        spawn: [0, 10, 0],
        gen: WorldGenParams {
            sea_level: -10,
            enable_caves: false,
            enable_trees: false,
            enable_structures: false,
            ..WorldGenParams::default()
        },
        enabled_biomes: vec!["plains".to_string()],
        region_overrides: vec![],
        markers: vec![],
    };
    let mut preset_high = preset_low.clone();
    preset_high.key = "high_sea".to_string();
    preset_high.gen.sea_level = 24;
    preset_high.enabled_biomes = vec!["plains".to_string()];

    let c_low = TerrainGenerator::generate_chunk_with_preset(
        preset_low.seed,
        ChunkPos::new(0, 1, 0),
        &registry,
        Some(&preset_low),
    );
    let c_high = TerrainGenerator::generate_chunk_with_preset(
        preset_high.seed,
        ChunkPos::new(0, 1, 0),
        &registry,
        Some(&preset_high),
    );

    let water_id = registry.block_id("water").unwrap();
    let mut low_water = 0usize;
    let mut high_water = 0usize;
    let mut diffs = 0usize;
    for x in 0..16 {
        for y in 0..16 {
            for z in 0..16 {
                let a = c_low.get(x, y, z);
                let b = c_high.get(x, y, z);
                if a == water_id {
                    low_water += 1;
                }
                if b == water_id {
                    high_water += 1;
                }
                if a != b {
                    diffs += 1;
                }
            }
        }
    }
    assert!(diffs > 0);
    assert!(high_water > low_water);
}

#[test]
fn sunlit_grove_flattens_origin_and_stamps_starter_camp_across_negative_chunks() {
    use voxel_core::TerrainGenerator;
    use voxel_schema::GameDataRegistry;

    let data_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data");
    let registry = GameDataRegistry::load_from_dir(&data_dir).unwrap();
    let sunlit = registry
        .map_by_id("sunlit_grove")
        .expect("sunlit_grove preset must exist");
    let air_id = registry.block_id("air").unwrap();

    // Chunk (0, 1, 0) covers x: 0..16, y: 16..32, z: 0..16
    let c_origin = TerrainGenerator::generate_chunk_with_preset(
        sunlit.seed,
        ChunkPos::new(0, 1, 0),
        &registry,
        Some(sunlit),
    );
    // (0, 18, 0) is solid surface, (0, 19, 0) is air
    assert_ne!(c_origin.get(0, 18 - 16, 0), air_id);
    assert_eq!(c_origin.get(0, 19 - 16, 0), air_id);

    // starter_camp is at (-6, 19, -6) which is in negative chunk (-1, 1, -1)
    let starter_camp = registry
        .structure_by_id("starter_camp")
        .expect("starter_camp structure must exist");
    let expected_writes = voxel_core::plan_structure_blocks(starter_camp, [-6, 19, -6], &registry);
    assert!(!expected_writes.is_empty());

    let c_neg = TerrainGenerator::generate_chunk_with_preset(
        sunlit.seed,
        ChunkPos::new(-1, 1, -1),
        &registry,
        Some(sunlit),
    );
    let mut verified = 0usize;
    for w in expected_writes {
        if (-16..0).contains(&w.x) && (16..32).contains(&w.y) && (-16..0).contains(&w.z) {
            let lx = (w.x + 16) as usize;
            let ly = (w.y - 16) as usize;
            let lz = (w.z + 16) as usize;
            assert_eq!(c_neg.get(lx, ly, lz), w.block_id);
            verified += 1;
        }
    }
    assert!(verified > 0);
}

#[test]
fn extract_and_plan_structure_round_trip() {
    use voxel_schema::GameDataRegistry;

    let data_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data");
    let registry = GameDataRegistry::load_from_dir(&data_dir).unwrap();
    let air = registry.block_id("air").unwrap();
    let stone = registry.block_id("stone").unwrap();
    let oak_log = registry.block_id("oak_log").unwrap();

    let extracted = voxel_core::extract_structure_from_voxels(
        "mini_pillar",
        "Mini Pillar",
        [10, 5, 20],
        [12, 7, 22],
        &registry,
        |x, y, z| {
            if x == 11 && z == 21 {
                oak_log
            } else if y == 5 {
                stone
            } else {
                air
            }
        },
    )
    .expect("extract should succeed");

    assert_eq!(extracted.size, [3, 3, 3]);
    assert_eq!(extracted.anchor, [1, 0, 1]);

    let planned = voxel_core::plan_structure_blocks(&extracted, [11, 5, 21], &registry);
    // 9 stone at y=5 (center is oak_log) + 2 oak_log at y=6,7 = 11 non-air blocks
    assert_eq!(planned.len(), 11);
    for w in planned {
        let expected = if w.x == 11 && w.z == 21 {
            oak_log
        } else if w.y == 5 {
            stone
        } else {
            air
        };
        assert_eq!(w.block_id, expected);
    }
}

#[test]
fn terrain_generation_is_deterministic_for_default_and_preset() {
    use voxel_core::{generate_chunk, TerrainGenerator};
    use voxel_schema::GameDataRegistry;

    let data_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data");
    let registry = GameDataRegistry::load_from_dir(&data_dir).unwrap();
    let sunlit = registry
        .map_by_id("sunlit_grove")
        .expect("sunlit_grove preset must exist");

    let assert_chunks_eq = |lhs: &voxel_core::ChunkData, rhs: &voxel_core::ChunkData| {
        for x in 0..16 {
            for y in 0..16 {
                for z in 0..16 {
                    assert_eq!(lhs.get(x, y, z), rhs.get(x, y, z));
                }
            }
        }
    };

    for pos in [
        ChunkPos::new(0, 0, 0),
        ChunkPos::new(-1, 1, -1),
        ChunkPos::new(2, 0, -2),
    ] {
        let a = TerrainGenerator::generate_chunk(42, pos, &registry);
        let b = TerrainGenerator::generate_chunk(42, pos, &registry);
        let c = generate_chunk(pos, 42, &registry);
        let d = TerrainGenerator::generate_chunk_with_preset(42, pos, &registry, None);
        assert_chunks_eq(&a, &b);
        assert_chunks_eq(&a, &c);
        assert_chunks_eq(&a, &d);

        let p1 =
            TerrainGenerator::generate_chunk_with_preset(sunlit.seed, pos, &registry, Some(sunlit));
        let p2 =
            TerrainGenerator::generate_chunk_with_preset(sunlit.seed, pos, &registry, Some(sunlit));
        assert_chunks_eq(&p1, &p2);
    }
}

#[test]
fn biome_transitions_and_mountain_overrides_have_no_sheer_cliffs() {
    use voxel_core::noise::GradientNoise;
    use voxel_core::preview::sample_column;
    use voxel_schema::ProjectLoader;

    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../..");
    let loaded =
        ProjectLoader::load(Some(&root.join("data")), &root.join("sample_project")).unwrap();
    let registry = &loaded.registry;
    let sunlit = registry
        .map_by_id("sunlit_grove")
        .expect("sunlit_grove preset must exist");

    let h_noise = GradientNoise::new(sunlit.seed);
    let b_noise = GradientNoise::new(
        sunlit
            .seed
            .wrapping_add(voxel_core::BIOME_NOISE_SEED_OFFSET),
    );

    let min_c = -80i32;
    let max_c = 80i32;
    let span = (max_c - min_c + 1) as usize;
    let mut grid = vec![0i32; span * span];
    for ix in 0..span {
        let wx = min_c + ix as i32;
        for iz in 0..span {
            let wz = min_c + iz as i32;
            grid[ix * span + iz] =
                sample_column(wx, wz, registry, Some(sunlit), &h_noise, &b_noise).height;
        }
    }

    let mut max_step = 0i32;
    for ix in 0..span {
        for iz in 0..span {
            let h = grid[ix * span + iz];
            if ix + 1 < span {
                max_step = max_step.max((h - grid[(ix + 1) * span + iz]).abs());
            }
            if iz + 1 < span {
                max_step = max_step.max((h - grid[ix * span + iz + 1]).abs());
            }
        }
    }
    assert!(
        max_step <= 4,
        "terrain should slope naturally across biome and region borders, got 1-block jump of {max_step}"
    );

    let camp_h = sample_column(0, 0, registry, Some(sunlit), &h_noise, &b_noise).height;
    let ridge_h = sample_column(38, -30, registry, Some(sunlit), &h_noise, &b_noise).height;
    let pool_h = sample_column(-22, 18, registry, Some(sunlit), &h_noise, &b_noise).height;
    assert_eq!(camp_h, 18);
    assert!(
        ridge_h >= camp_h + 12,
        "cedar_mountain_ridge peak ({ridge_h}) should rise well above camp ({camp_h})"
    );
    assert!(
        pool_h < sunlit.gen.sea_level,
        "sunlit_spring_pool ({pool_h}) should dip below sea_level ({})",
        sunlit.gen.sea_level
    );
}

#[test]
fn aabb_voxel_intersection_and_depenetration_prevent_jump_place_trap() {
    let grounded = Aabb::from_foot_center(
        8.5,
        10.0,
        8.5,
        PLAYER_COLLIDER_WIDTH,
        PLAYER_COLLIDER_HEIGHT,
    );
    assert!(!aabb_intersects_voxel(grounded, 8, 9, 8));
    assert!(aabb_intersects_voxel(grounded, 8, 10, 8));
    assert!(aabb_intersects_voxel(grounded, 8, 11, 8));
    assert!(!aabb_intersects_voxel(grounded, 8, 12, 8));

    let flush_beside = Aabb::from_foot_center(
        8.0 - PLAYER_COLLIDER_WIDTH * 0.5,
        10.0,
        8.5,
        PLAYER_COLLIDER_WIDTH,
        PLAYER_COLLIDER_HEIGHT,
    );
    assert!(!aabb_intersects_voxel(flush_beside, 8, 10, 8));

    let mid_jump_overlap = Aabb::from_foot_center(
        7.80,
        10.35,
        8.40,
        PLAYER_COLLIDER_WIDTH,
        PLAYER_COLLIDER_HEIGHT,
    );
    assert!(aabb_intersects_voxel(mid_jump_overlap, 8, 10, 8));

    let jump_apex = Aabb::from_foot_center(
        8.5,
        11.02,
        8.5,
        PLAYER_COLLIDER_WIDTH,
        PLAYER_COLLIDER_HEIGHT,
    );
    assert!(!aabb_intersects_voxel(jump_apex, 8, 10, 8));

    let is_solid = |x: i32, y: i32, z: i32| y == 9 || (x == 8 && y == 10 && z == 8);
    let unstuck_side = depenetrate_aabb(mid_jump_overlap, is_solid);
    assert!(!is_aabb_colliding(unstuck_side, is_solid));
    assert!(
        unstuck_side.max[0] <= 8.0,
        "expected sideways depenetration to x <= 8.0, got {:?}",
        unstuck_side
    );

    let late_landing = Aabb::from_foot_center(
        8.5,
        10.93,
        8.5,
        PLAYER_COLLIDER_WIDTH,
        PLAYER_COLLIDER_HEIGHT,
    );
    let unstuck_top = depenetrate_aabb(late_landing, is_solid);
    assert!(!is_aabb_colliding(unstuck_top, is_solid));
    assert!(
        unstuck_top.min[1] >= 11.0,
        "expected upward depenetration to y >= 11.0, got {:?}",
        unstuck_top
    );
}

#[test]
fn sweep_aabb_clamps_landing_surface_and_guards_sneak_ledge() {
    let single_block = |x: i32, y: i32, z: i32| x == 5 && y == 0 && z == 5;

    // Falling onto y=0 from y=1.07 must clamp flush to y=1.0 instead of hovering.
    let falling = Aabb::from_foot_center(
        5.5,
        1.07,
        5.5,
        PLAYER_COLLIDER_WIDTH,
        PLAYER_COLLIDER_HEIGHT,
    );
    let land = sweep_aabb(falling, [0.0, -0.20, 0.0], single_block);
    assert!(land.on_ground);
    assert!(land.collided_y);
    assert!(
        (land.min[1] - 1.0).abs() < 1e-4,
        "expected flush landing at y=1.0, got {}",
        land.min[1]
    );

    // Sneaking diagonally off a single block must keep the player supported on the ledge.
    let mut cur =
        Aabb::from_foot_center(5.5, 1.0, 5.5, PLAYER_COLLIDER_WIDTH, PLAYER_COLLIDER_HEIGHT);
    for _ in 0..30 {
        let step = sweep_aabb_ex(cur, [0.06, -0.05, 0.04], true, single_block);
        cur = Aabb::new(
            step.min,
            [
                step.min[0] + PLAYER_COLLIDER_WIDTH,
                step.min[1] + PLAYER_COLLIDER_HEIGHT,
                step.min[2] + PLAYER_COLLIDER_WIDTH,
            ],
        );
        assert!(step.on_ground);
        assert!(
            is_aabb_colliding(cur.translate([0.0, -0.08, 0.0]), single_block),
            "sneak edge guard allowed AABB {:?} to lose ground support",
            cur
        );
    }
    // Should still reach near the lip of x=6.0 (min_x close to 6.0) rather than dead-stopping at 5.5.
    assert!(
        cur.min[0] > 5.9,
        "expected sneak to reach near edge, got {}",
        cur.min[0]
    );
}

#[test]
fn mc_kinematics_jump_arc_sprint_burst_and_step_height() {
    let dt = 1.0f32 / 60.0;
    let flat_floor = |_x: i32, y: i32, _z: i32| y <= 0;

    // 1. Standing jump at 60 Hz matches MC Java 1.252 m peak and ~0.58-0.60 s airtime.
    let mut pos = [5.5f32, 1.0, 5.5];
    let mut vel = [0.0f32; 3];
    let mut on_ground = true;
    let mut peak_y = pos[1];
    let mut airtime = 0.0f32;
    for step in 0..80 {
        let out = step_player_kinematics(
            PlayerKinematicsInput {
                foot_pos: pos,
                velocity: vel,
                wish_dir_xz: [0.0, 0.0],
                width: PLAYER_COLLIDER_WIDTH,
                height: PLAYER_COLLIDER_HEIGHT,
                dt,
                base_speed: MC_WALK_SPEED,
                on_ground,
                is_sprinting: false,
                is_sneaking: false,
                is_shallow_water: false,
                jump_triggered: step == 0,
                ground_slipperiness: MC_DEFAULT_SLIPPERINESS,
            },
            flat_floor,
        );
        pos = out.foot_pos;
        vel = out.velocity;
        on_ground = out.on_ground;
        peak_y = peak_y.max(pos[1]);
        airtime += dt;
        if step > 2 && on_ground {
            break;
        }
    }
    let jump_height = peak_y - 1.0;
    assert!(
        (1.22..=1.28).contains(&jump_height),
        "MC jump height expected ~1.252 m, got {jump_height:.4} m"
    );
    assert!(
        (0.54..=0.64).contains(&airtime),
        "MC jump airtime expected ~0.58-0.60 s, got {airtime:.4} s"
    );
    assert!((pos[1] - 1.0).abs() < 1e-4);

    // 2. Sprint-jump surge travels substantially farther horizontally than a walk-jump.
    let sim_jump_distance = |sprinting: bool| -> f32 {
        let mut p = [0.5f32, 1.0, 0.5];
        let mut v = [MC_WALK_SPEED * if sprinting { 1.3 } else { 1.0 }, 0.0, 0.0];
        let mut g = true;
        for step in 0..42 {
            let out = step_player_kinematics(
                PlayerKinematicsInput {
                    foot_pos: p,
                    velocity: v,
                    wish_dir_xz: [1.0, 0.0],
                    width: PLAYER_COLLIDER_WIDTH,
                    height: PLAYER_COLLIDER_HEIGHT,
                    dt,
                    base_speed: MC_WALK_SPEED,
                    on_ground: g,
                    is_sprinting: sprinting,
                    is_sneaking: false,
                    is_shallow_water: false,
                    jump_triggered: step == 0,
                    ground_slipperiness: MC_DEFAULT_SLIPPERINESS,
                },
                flat_floor,
            );
            p = out.foot_pos;
            v = out.velocity;
            g = out.on_ground;
            if step > 2 && g {
                break;
            }
        }
        p[0] - 0.5
    };
    let walk_dx = sim_jump_distance(false);
    let sprint_dx = sim_jump_distance(true);
    assert!(
        sprint_dx > walk_dx + 0.9,
        "sprint-jump ({sprint_dx:.3} m) should outdistance walk-jump ({walk_dx:.3} m) by >0.9 m"
    );

    // 3. Auto step-height (0.6 m): 0.5 m ledge auto-steps up, 1.0 m full block blocks horizontal travel.
    let low_ledge = |x: i32, y: i32, _z: i32| y < 0 || (x == 6 && y == 0);
    let step_up = step_player_kinematics(
        PlayerKinematicsInput {
            foot_pos: [5.63, 0.5, 5.5],
            velocity: [MC_WALK_SPEED, 0.0, 0.0],
            wish_dir_xz: [1.0, 0.0],
            width: PLAYER_COLLIDER_WIDTH,
            height: PLAYER_COLLIDER_HEIGHT,
            dt,
            base_speed: MC_WALK_SPEED,
            on_ground: true,
            is_sprinting: false,
            is_sneaking: false,
            is_shallow_water: false,
            jump_triggered: false,
            ground_slipperiness: MC_DEFAULT_SLIPPERINESS,
        },
        low_ledge,
    );
    assert!(step_up.stepped_up, "expected 0.5 m ledge to auto step-up");
    assert!((step_up.foot_pos[1] - 1.0).abs() < 1e-4);

    let full_block_wall = |x: i32, y: i32, _z: i32| y <= 0 || (x == 6 && y == 1);
    let blocked = step_player_kinematics(
        PlayerKinematicsInput {
            foot_pos: [5.63, 1.0, 5.5],
            velocity: [MC_WALK_SPEED, 0.0, 0.0],
            wish_dir_xz: [1.0, 0.0],
            width: PLAYER_COLLIDER_WIDTH,
            height: PLAYER_COLLIDER_HEIGHT,
            dt,
            base_speed: MC_WALK_SPEED,
            on_ground: true,
            is_sprinting: false,
            is_sneaking: false,
            is_shallow_water: false,
            jump_triggered: false,
            ground_slipperiness: MC_DEFAULT_SLIPPERINESS,
        },
        full_block_wall,
    );
    assert!(
        !blocked.stepped_up && blocked.collided_x,
        "1.0 m full block must not auto step-up"
    );
}

#[test]
fn sky_and_block_light_bfs_propagates_across_chunk_boundaries_and_attenuates() {
    use std::collections::HashMap;
    use std::sync::Arc;
    use voxel_core::{compute_chunk_light_local, recompute_world_lighting, ChunkData, ChunkPos};
    use voxel_schema::GameDataRegistry;

    let data_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data");
    let reg = GameDataRegistry::load_from_dir(&data_dir).unwrap();
    let stone = reg.block_id("stone").unwrap();
    let torch = reg.block_id("torch").unwrap();

    // Chunk (0, 0, 0): solid stone roof at y=10 covering all of chunk 0; Chunk (1, 0, 0): open sky.
    let mut c0 = ChunkData::new(ChunkPos::new(0, 0, 0));
    for z in 0..16 {
        for x in 0..16 {
            c0.set(x, 10, z, stone);
        }
    }
    let mut c1 = ChunkData::new(ChunkPos::new(1, 0, 0));
    compute_chunk_light_local(&mut c0, &reg);
    compute_chunk_light_local(&mut c1, &reg);

    let mut chunks = HashMap::new();
    chunks.insert(ChunkPos::new(0, 0, 0), Arc::new(c0));
    chunks.insert(ChunkPos::new(1, 0, 0), Arc::new(c1));

    recompute_world_lighting(
        &mut chunks,
        &[ChunkPos::new(0, 0, 0), ChunkPos::new(1, 0, 0)],
        &reg,
    );

    let l0 = chunks[&ChunkPos::new(0, 0, 0)].light().unwrap();
    let l1 = chunks[&ChunkPos::new(1, 0, 0)].light().unwrap();
    assert_eq!(l1.get_sky(ChunkData::voxel_index(0, 5, 8)), 15);
    assert_eq!(
        l0.get_sky(ChunkData::voxel_index(15, 5, 8)),
        14,
        "sky light must spill horizontally across chunk boundary x=16 -> x=15"
    );
    assert_eq!(l0.get_sky(ChunkData::voxel_index(14, 5, 8)), 13);
    assert_eq!(
        l0.get_sky(ChunkData::voxel_index(0, 5, 8)),
        0,
        "deep under opaque roof must drop to sky=0"
    );

    // Place a torch at chunk 0 edge (15, 5, 8) and verify block light 14 -> 13 -> ... -> 0 across chunk 1.
    Arc::make_mut(chunks.get_mut(&ChunkPos::new(0, 0, 0)).unwrap()).set(15, 5, 8, torch);
    let changed = recompute_world_lighting(&mut chunks, &[ChunkPos::new(0, 0, 0)], &reg);
    assert!(changed.contains(&ChunkPos::new(0, 0, 0)));
    assert!(changed.contains(&ChunkPos::new(1, 0, 0)));

    let l0 = chunks[&ChunkPos::new(0, 0, 0)].light().unwrap();
    let l1 = chunks[&ChunkPos::new(1, 0, 0)].light().unwrap();
    assert_eq!(l0.get_block(ChunkData::voxel_index(15, 5, 8)), 14);
    assert_eq!(l1.get_block(ChunkData::voxel_index(0, 5, 8)), 13);
    assert_eq!(l1.get_block(ChunkData::voxel_index(1, 5, 8)), 12);
    assert_eq!(l1.get_block(ChunkData::voxel_index(12, 5, 8)), 1);
    assert_eq!(l1.get_block(ChunkData::voxel_index(13, 5, 8)), 0);

    // Remove the torch and verify block light clears cleanly across both chunks.
    Arc::make_mut(chunks.get_mut(&ChunkPos::new(0, 0, 0)).unwrap()).set(15, 5, 8, 0);
    recompute_world_lighting(&mut chunks, &[ChunkPos::new(0, 0, 0)], &reg);
    let l0 = chunks[&ChunkPos::new(0, 0, 0)].light().unwrap();
    let l1 = chunks[&ChunkPos::new(1, 0, 0)].light().unwrap();
    assert_eq!(l0.get_block(ChunkData::voxel_index(15, 5, 8)), 0);
    assert_eq!(l1.get_block(ChunkData::voxel_index(0, 5, 8)), 0);
}

#[test]
fn random_ticks_defer_leaf_decay_when_neighbor_chunk_unloaded() {
    use std::collections::{HashMap, HashSet};
    use std::sync::Arc;
    use voxel_core::{run_random_ticks, ChunkData, ChunkPos, SplitMix64, TerrainGenerator};
    use voxel_schema::GameDataRegistry;

    let data_dir = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("../../../data");
    let reg = GameDataRegistry::load_from_dir(&data_dir).unwrap();
    let leaves = reg.block_id("oak_leaves").unwrap();
    let log = reg.block_id("oak_log").unwrap();

    // Place a border oak_leaves voxel at (0, 5, 5) whose 4-block support radius crosses into (-1, 0, 0).
    let mut c0 = ChunkData::new(ChunkPos::new(0, 0, 0));
    c0.set(0, 5, 5, leaves);
    let mut chunks: HashMap<ChunkPos, Arc<ChunkData>> = HashMap::new();
    chunks.insert(ChunkPos::new(0, 0, 0), Arc::new(c0));
    let mut dirty = HashSet::new();
    let mut rng = SplitMix64::new(42);

    // 1. Neighbor chunk (-1, 0, 0) is unloaded -> decay must defer and drop nothing.
    for _ in 0..8 {
        let res = run_random_ticks(
            &mut chunks,
            &mut dirty,
            ChunkPos::new(0, 0, 0),
            1.0,
            &mut rng,
            &reg,
            4096,
        );
        assert!(
            res.drops.is_empty(),
            "border leaves must not decay/drop while neighbor chunk is unloaded"
        );
    }
    assert_eq!(
        chunks[&ChunkPos::new(0, 0, 0)].get(0, 5, 5),
        leaves,
        "border oak_leaves must remain intact while neighbor chunk (-1, 0, 0) is unloaded"
    );

    // 2. Load (-1, 0, 0) with a supporting oak_log at (-1, 5, 5) -> leaf stays intact.
    let mut c_neg = ChunkData::new(ChunkPos::new(-1, 0, 0));
    c_neg.set(15, 5, 5, log);
    chunks.insert(ChunkPos::new(-1, 0, 0), Arc::new(c_neg));
    for _ in 0..4 {
        let res = run_random_ticks(
            &mut chunks,
            &mut dirty,
            ChunkPos::new(0, 0, 0),
            1.0,
            &mut rng,
            &reg,
            4096,
        );
        assert!(res.drops.is_empty());
    }
    assert_eq!(chunks[&ChunkPos::new(0, 0, 0)].get(0, 5, 5), leaves);

    // 3. Remove supporting oak_log (with all neighbor chunks around (0, 5, 5) loaded) -> leaf decays.
    Arc::make_mut(chunks.get_mut(&ChunkPos::new(-1, 0, 0)).unwrap()).set(15, 5, 5, 0);
    for _ in 0..16 {
        run_random_ticks(
            &mut chunks,
            &mut dirty,
            ChunkPos::new(0, 0, 0),
            1.0,
            &mut rng,
            &reg,
            4096,
        );
    }
    assert_eq!(
        chunks[&ChunkPos::new(0, 0, 0)].get(0, 5, 5),
        0,
        "unsupported oak_leaves must decay once neighbor chunk is loaded without oak_log"
    );

    // 4. Intact naturally generated seed-42 terrain must never decay border leaves or spawn stray drops.
    let mut world_chunks: HashMap<ChunkPos, Arc<ChunkData>> = HashMap::new();
    for cx in -2..=2 {
        for cy in -1..=3 {
            for cz in -2..=2 {
                let cp = ChunkPos::new(cx, cy, cz);
                world_chunks.insert(cp, Arc::new(TerrainGenerator::generate_chunk(42, cp, &reg)));
            }
        }
    }
    let mut world_dirty = HashSet::new();
    let mut world_rng = SplitMix64::new(42 ^ 0x94d0_49bb_1331_11eb);
    for _ in 0..20 {
        let res = run_random_ticks(
            &mut world_chunks,
            &mut world_dirty,
            ChunkPos::new(0, 1, 0),
            1.0,
            &mut world_rng,
            &reg,
            256,
        );
        assert!(
            res.drops.is_empty(),
            "intact natural terrain must not spuriously decay leaves into drops: {:?}",
            res.drops
        );
    }
}
