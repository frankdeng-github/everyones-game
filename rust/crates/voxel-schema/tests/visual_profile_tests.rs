use std::fs;
use std::path::{Path, PathBuf};
use std::time::{SystemTime, UNIX_EPOCH};

use serde_json::json;
use voxel_schema::{
    export_all_schemas, DataPackLoader, GameDataRegistry, GiMode, ProjectLoader, QualityTier,
    TonemapMode, VisualProfileDef,
};

struct TempTestDir(PathBuf);

impl TempTestDir {
    fn new(prefix: &str) -> Self {
        let nanos = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos();
        let dir = std::env::temp_dir().join(format!("{prefix}_{}_{nanos}", std::process::id()));
        fs::create_dir_all(&dir).expect("create temp test dir");
        Self(dir)
    }

    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for TempTestDir {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

#[test]
fn loads_default_repo_visual_profile_and_exports_schema() {
    let data_dir = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .join("data");
    let reg = GameDataRegistry::load_from_dir(&data_dir).expect("load data dir");
    assert_eq!(reg.visual_profile.preset_name, "sunlit_cedar");
    assert_eq!(reg.visual_profile.quality_tier, QualityTier::Medium);
    assert_eq!(
        reg.visual_profile.post_process.tonemap_mode,
        TonemapMode::Agx
    );
    assert!(reg.visual_profile.effective_ssao_enabled());
    assert_eq!(reg.visual_profile.effective_gi_mode(), GiMode::None);
    assert!(!reg.visual_profile.effective_volumetric_fog_enabled());
    assert!(reg.visual_profile.effective_foliage_instancing_enabled());
    assert!(reg.visual_profile.effective_ambient_particles_enabled());
    assert!(!reg.visual_profile.effective_decals_enabled());
    assert!(reg
        .visual_profile
        .terrain_material
        .material_overrides
        .contains_key("oak_leaves"));

    let schemas = export_all_schemas();
    assert!(schemas.get("visual_profile").is_some());
}

#[test]
fn quality_tier_inheritance_and_explicit_overrides_work() {
    let low = VisualProfileDef {
        quality_tier: QualityTier::Low,
        ..Default::default()
    };
    assert!(!low.effective_ssao_enabled());
    assert!(!low.effective_foliage_instancing_enabled());
    assert!(!low.effective_ambient_particles_enabled());
    assert!(!low.effective_decals_enabled());
    assert!(!low.effective_volumetric_fog_enabled());
    assert_eq!(low.effective_gi_mode(), GiMode::None);

    let mut high = VisualProfileDef {
        quality_tier: QualityTier::High,
        ..Default::default()
    };
    assert!(high.effective_ssao_enabled());
    assert!(high.effective_foliage_instancing_enabled());
    assert!(high.effective_ambient_particles_enabled());
    assert!(high.effective_decals_enabled());
    assert!(high.effective_volumetric_fog_enabled());
    assert_eq!(high.effective_gi_mode(), GiMode::Ssil);

    high.post_process.volumetric_fog_enabled = Some(false);
    high.post_process.gi_mode = Some(GiMode::Sdfgi);
    assert!(!high.effective_volumetric_fog_enabled());
    assert_eq!(high.effective_gi_mode(), GiMode::Sdfgi);
}

#[test]
fn visual_profile_rejects_unknown_fields_and_out_of_range_values() {
    let base = VisualProfileDef::default();
    let bad_field = json!({
        "post_process": {
            "nonexistent_shader_knob": 42
        }
    });
    assert!(base.merge_overlay_value(&bad_field, "test.json").is_err());

    let bad_range = json!({
        "character_and_feel": {
            "hit_stop_ms": 999.0
        }
    });
    assert!(base.merge_overlay_value(&bad_range, "test.json").is_err());
}

#[test]
fn overlay_and_project_loader_merge_partial_visual_profile() {
    let data_dir = Path::new(env!("CARGO_MANIFEST_DIR"))
        .join("../../..")
        .join("data");
    let tmp = TempTestDir::new("eg_visual_profile_test");

    let overlay_dir = tmp.path().join("overlay");
    fs::create_dir_all(&overlay_dir).unwrap();
    fs::write(
        overlay_dir.join("visual_profile.json"),
        serde_json::to_string_pretty(&json!({
            "quality_tier": "high",
            "water": {
                "caustics_strength": 0.72
            }
        }))
        .unwrap(),
    )
    .unwrap();

    let reg = DataPackLoader::load(&data_dir, &[overlay_dir]).expect("load with overlay");
    assert_eq!(reg.visual_profile.quality_tier, QualityTier::High);
    assert!((reg.visual_profile.water.caustics_strength - 0.72).abs() < 1e-5);
    assert_eq!(reg.visual_profile.preset_name, "sunlit_cedar");
    assert!(reg
        .visual_profile
        .terrain_material
        .material_overrides
        .contains_key("grass_top"));

    let proj_dir = tmp.path().join("proj");
    fs::create_dir_all(&proj_dir).unwrap();
    fs::write(
        proj_dir.join("project.json"),
        serde_json::to_string_pretty(&json!({
            "schema_version": 3,
            "id": "visual_test_proj",
            "name": "Visual Test Project",
            "extends_base_pack": true
        }))
        .unwrap(),
    )
    .unwrap();
    fs::write(
        proj_dir.join("visual_profile.json"),
        serde_json::to_string_pretty(&json!({
            "preset_name": "moonlit_terracotta",
            "post_process": {
                "tonemap_mode": "aces",
                "exposure": 1.18
            }
        }))
        .unwrap(),
    )
    .unwrap();

    let loaded = ProjectLoader::load(Some(&data_dir), &proj_dir).expect("load project");
    assert_eq!(
        loaded.registry.visual_profile.preset_name,
        "moonlit_terracotta"
    );
    assert_eq!(
        loaded.registry.visual_profile.post_process.tonemap_mode,
        TonemapMode::Aces
    );
    assert!((loaded.registry.visual_profile.post_process.exposure - 1.18).abs() < 1e-5);
}

#[test]
fn weather_profile_defaults_validation_and_overlay_merge() {
    let base = VisualProfileDef::default();
    assert!(base.weather.enabled);
    assert!(base.weather.clouds_enabled);
    assert!(base.weather.stars_enabled);
    assert!(base.weather.wet_ground_enabled);
    assert!(base.validate().is_ok());

    let patched = base
        .merge_overlay_value(
            &json!({
                "weather": {
                    "default_weather": "thunder",
                    "cloud_height": 84.0,
                    "star_density": 1.1,
                    "wet_ground_gloss": 0.95
                }
            }),
            "weather_overlay.json",
        )
        .expect("merge weather overlay");
    assert_eq!(patched.weather.default_weather.as_str(), "thunder");
    assert!((patched.weather.cloud_height - 84.0).abs() < 1e-4);
    assert!((patched.weather.wet_ground_gloss - 0.95).abs() < 1e-4);

    let bad = base.merge_overlay_value(
        &json!({
            "weather": {
                "clear_duration_sec": 2
            }
        }),
        "bad_weather.json",
    );
    assert!(bad.is_err());
}
