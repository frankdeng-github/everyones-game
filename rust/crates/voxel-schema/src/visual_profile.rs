use std::collections::BTreeMap;

use schemars::JsonSchema;
use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::registry::DataError;

pub const CURRENT_VISUAL_PROFILE_SCHEMA_VERSION: u32 = 1;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum QualityTier {
    Low,
    #[default]
    Medium,
    High,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum SkyMode {
    #[default]
    Procedural,
    HdriPanorama,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum TonemapMode {
    #[default]
    Agx,
    Aces,
    Filmic,
    Linear,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum GiMode {
    #[default]
    None,
    Ssil,
    Sdfgi,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Deserialize, Serialize, Default, JsonSchema)]
#[serde(rename_all = "snake_case")]
pub enum WeatherKind {
    #[default]
    Clear,
    Rain,
    Thunder,
}

impl WeatherKind {
    pub fn as_str(&self) -> &'static str {
        match self {
            Self::Clear => "clear",
            Self::Rain => "rain",
            Self::Thunder => "thunder",
        }
    }

    pub fn parse_loose(raw: &str) -> Option<Self> {
        match raw.trim().to_ascii_lowercase().as_str() {
            "clear" | "sun" | "sunny" => Some(Self::Clear),
            "rain" | "rainy" => Some(Self::Rain),
            "thunder" | "storm" | "thunderstorm" => Some(Self::Thunder),
            _ => None,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct WeatherProfile {
    #[serde(default = "default_true")]
    pub enabled: bool,
    #[serde(default)]
    pub default_weather: WeatherKind,
    #[serde(default = "default_true")]
    pub auto_cycle_enabled: bool,
    #[serde(default = "default_clear_duration_sec")]
    pub clear_duration_sec: u32,
    #[serde(default = "default_rain_duration_sec")]
    pub rain_duration_sec: u32,
    #[serde(default = "default_thunder_chance")]
    pub thunder_chance: f32,
    #[serde(default = "default_true")]
    pub clouds_enabled: bool,
    #[serde(default = "default_cloud_height")]
    pub cloud_height: f32,
    #[serde(default = "default_cloud_coverage")]
    pub cloud_coverage: f32,
    #[serde(default = "default_cloud_speed")]
    pub cloud_speed: f32,
    #[serde(default = "default_true")]
    pub stars_enabled: bool,
    #[serde(default = "default_star_density")]
    pub star_density: f32,
    #[serde(default = "default_true")]
    pub moon_phases_enabled: bool,
    #[serde(default = "default_one")]
    pub rain_intensity: f32,
    #[serde(default = "default_true")]
    pub wet_ground_enabled: bool,
    #[serde(default = "default_wet_ground_gloss")]
    pub wet_ground_gloss: f32,
    #[serde(default = "default_true")]
    pub lightning_enabled: bool,
}

impl Default for WeatherProfile {
    fn default() -> Self {
        Self {
            enabled: true,
            default_weather: WeatherKind::Clear,
            auto_cycle_enabled: true,
            clear_duration_sec: default_clear_duration_sec(),
            rain_duration_sec: default_rain_duration_sec(),
            thunder_chance: default_thunder_chance(),
            clouds_enabled: true,
            cloud_height: default_cloud_height(),
            cloud_coverage: default_cloud_coverage(),
            cloud_speed: default_cloud_speed(),
            stars_enabled: true,
            star_density: default_star_density(),
            moon_phases_enabled: true,
            rain_intensity: default_one(),
            wet_ground_enabled: true,
            wet_ground_gloss: default_wet_ground_gloss(),
            lightning_enabled: true,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct LightingProfile {
    #[serde(default)]
    pub sky_mode: SkyMode,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub hdri_path: Option<String>,
    #[serde(default = "default_sun_energy_day")]
    pub sun_energy_day: f32,
    #[serde(default = "default_sun_energy_night")]
    pub sun_energy_night: f32,
    #[serde(default = "default_shadow_softness")]
    pub shadow_softness: f32,
    #[serde(default = "default_ambient_sky_contribution")]
    pub ambient_sky_contribution: f32,
    #[serde(default = "default_day_tint")]
    pub day_tint: String,
    #[serde(default = "default_dusk_tint")]
    pub dusk_tint: String,
    #[serde(default = "default_night_tint")]
    pub night_tint: String,
}

impl Default for LightingProfile {
    fn default() -> Self {
        Self {
            sky_mode: SkyMode::Procedural,
            hdri_path: None,
            sun_energy_day: default_sun_energy_day(),
            sun_energy_night: default_sun_energy_night(),
            shadow_softness: default_shadow_softness(),
            ambient_sky_contribution: default_ambient_sky_contribution(),
            day_tint: default_day_tint(),
            dusk_tint: default_dusk_tint(),
            night_tint: default_night_tint(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct PostProcessProfile {
    #[serde(default)]
    pub tonemap_mode: TonemapMode,
    #[serde(default = "default_exposure")]
    pub exposure: f32,
    #[serde(default = "default_one")]
    pub white_point: f32,
    #[serde(default = "default_contrast")]
    pub contrast: f32,
    #[serde(default = "default_saturation")]
    pub saturation: f32,
    #[serde(default = "default_one")]
    pub brightness: f32,
    #[serde(default = "default_color_temperature")]
    pub color_temperature: f32,
    #[serde(default = "default_true")]
    pub bloom_enabled: bool,
    #[serde(default = "default_bloom_intensity")]
    pub bloom_intensity: f32,
    #[serde(default = "default_bloom_threshold")]
    pub bloom_threshold: f32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ssao_enabled: Option<bool>,
    #[serde(default = "default_ssao_radius")]
    pub ssao_radius: f32,
    #[serde(default = "default_ssao_intensity")]
    pub ssao_intensity: f32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub gi_mode: Option<GiMode>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub volumetric_fog_enabled: Option<bool>,
    #[serde(default = "default_volumetric_fog_density")]
    pub volumetric_fog_density: f32,
    #[serde(default = "default_distance_fog_density")]
    pub distance_fog_density: f32,
}

impl Default for PostProcessProfile {
    fn default() -> Self {
        Self {
            tonemap_mode: TonemapMode::Agx,
            exposure: default_exposure(),
            white_point: default_one(),
            contrast: default_contrast(),
            saturation: default_saturation(),
            brightness: default_one(),
            color_temperature: default_color_temperature(),
            bloom_enabled: true,
            bloom_intensity: default_bloom_intensity(),
            bloom_threshold: default_bloom_threshold(),
            ssao_enabled: None,
            ssao_radius: default_ssao_radius(),
            ssao_intensity: default_ssao_intensity(),
            gi_mode: None,
            volumetric_fog_enabled: None,
            volumetric_fog_density: default_volumetric_fog_density(),
            distance_fog_density: default_distance_fog_density(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct BlockSurfaceMaterial {
    #[serde(default = "default_block_roughness")]
    pub roughness: f32,
    #[serde(default)]
    pub metallic: f32,
    #[serde(default = "default_block_specular")]
    pub specular: f32,
    #[serde(default)]
    pub foliage_wind: bool,
    #[serde(default)]
    pub foliage_sss: bool,
    #[serde(default = "default_one")]
    pub noise_scale: f32,
}

impl Default for BlockSurfaceMaterial {
    fn default() -> Self {
        Self {
            roughness: default_block_roughness(),
            metallic: 0.0,
            specular: default_block_specular(),
            foliage_wind: false,
            foliage_sss: false,
            noise_scale: 1.0,
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct TerrainMaterialProfile {
    #[serde(default = "default_true")]
    pub pbr_enabled: bool,
    #[serde(default = "default_micro_normal_strength")]
    pub micro_normal_strength: f32,
    #[serde(default = "default_world_noise_strength")]
    pub world_noise_strength: f32,
    #[serde(default = "default_foliage_wind_strength")]
    pub foliage_wind_strength: f32,
    #[serde(default = "default_foliage_sss_strength")]
    pub foliage_sss_strength: f32,
    #[serde(default)]
    pub material_overrides: BTreeMap<String, BlockSurfaceMaterial>,
}

impl Default for TerrainMaterialProfile {
    fn default() -> Self {
        Self {
            pbr_enabled: true,
            micro_normal_strength: default_micro_normal_strength(),
            world_noise_strength: default_world_noise_strength(),
            foliage_wind_strength: default_foliage_wind_strength(),
            foliage_sss_strength: default_foliage_sss_strength(),
            material_overrides: BTreeMap::new(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct WaterVisualProfile {
    #[serde(default = "default_wave_amplitude")]
    pub wave_amplitude: f32,
    #[serde(default = "default_wave_speed")]
    pub wave_speed: f32,
    #[serde(default = "default_caustics_strength")]
    pub caustics_strength: f32,
    #[serde(default = "default_foam_depth_fade")]
    pub foam_depth_fade: f32,
    #[serde(default = "default_fresnel_strength")]
    pub fresnel_strength: f32,
    #[serde(default = "default_water_shallow")]
    pub tint_shallow: String,
    #[serde(default = "default_water_deep")]
    pub tint_deep: String,
    #[serde(default = "default_water_roughness")]
    pub roughness: f32,
}

impl Default for WaterVisualProfile {
    fn default() -> Self {
        Self {
            wave_amplitude: default_wave_amplitude(),
            wave_speed: default_wave_speed(),
            caustics_strength: default_caustics_strength(),
            foam_depth_fade: default_foam_depth_fade(),
            fresnel_strength: default_fresnel_strength(),
            tint_shallow: default_water_shallow(),
            tint_deep: default_water_deep(),
            roughness: default_water_roughness(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct EcologyVisualProfile {
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub foliage_instancing_enabled: Option<bool>,
    #[serde(default = "default_foliage_density")]
    pub foliage_density: f32,
    #[serde(default = "default_foliage_draw_distance")]
    pub foliage_draw_distance: f32,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub ambient_particles_enabled: Option<bool>,
    #[serde(default = "default_true")]
    pub fireflies_night_only: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub decals_enabled: Option<bool>,
    #[serde(default = "default_max_decals")]
    pub max_decals: u32,
}

impl Default for EcologyVisualProfile {
    fn default() -> Self {
        Self {
            foliage_instancing_enabled: None,
            foliage_density: default_foliage_density(),
            foliage_draw_distance: default_foliage_draw_distance(),
            ambient_particles_enabled: None,
            fireflies_night_only: true,
            decals_enabled: None,
            max_decals: default_max_decals(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct CharacterAndFeelProfile {
    #[serde(default = "default_true")]
    pub fresnel_rim_enabled: bool,
    #[serde(default = "default_fresnel_rim_strength")]
    pub fresnel_rim_strength: f32,
    #[serde(default = "default_fresnel_rim_color")]
    pub fresnel_rim_color: String,
    #[serde(default = "default_hit_stop_ms")]
    pub hit_stop_ms: f32,
    #[serde(default = "default_screen_shake_strength")]
    pub screen_shake_strength: f32,
    #[serde(default = "default_squash_stretch_strength")]
    pub squash_stretch_strength: f32,
    #[serde(default = "default_secondary_motion_strength")]
    pub secondary_motion_strength: f32,
    #[serde(default = "default_camera_damping")]
    pub camera_damping: f32,
    #[serde(default = "default_true")]
    pub dof_in_dialogue_enabled: bool,
    #[serde(default = "default_dof_blur_amount")]
    pub dof_blur_amount: f32,
}

impl Default for CharacterAndFeelProfile {
    fn default() -> Self {
        Self {
            fresnel_rim_enabled: true,
            fresnel_rim_strength: default_fresnel_rim_strength(),
            fresnel_rim_color: default_fresnel_rim_color(),
            hit_stop_ms: default_hit_stop_ms(),
            screen_shake_strength: default_screen_shake_strength(),
            squash_stretch_strength: default_squash_stretch_strength(),
            secondary_motion_strength: default_secondary_motion_strength(),
            camera_damping: default_camera_damping(),
            dof_in_dialogue_enabled: true,
            dof_blur_amount: default_dof_blur_amount(),
        }
    }
}

#[derive(Debug, Clone, PartialEq, Deserialize, Serialize, JsonSchema)]
#[serde(deny_unknown_fields)]
pub struct VisualProfileDef {
    #[serde(default = "default_schema_version")]
    pub schema_version: u32,
    #[serde(default = "default_preset_name")]
    pub preset_name: String,
    #[serde(default)]
    pub quality_tier: QualityTier,
    #[serde(default)]
    pub lighting: LightingProfile,
    #[serde(default)]
    pub post_process: PostProcessProfile,
    #[serde(default)]
    pub terrain_material: TerrainMaterialProfile,
    #[serde(default)]
    pub water: WaterVisualProfile,
    #[serde(default)]
    pub ecology: EcologyVisualProfile,
    #[serde(default)]
    pub character_and_feel: CharacterAndFeelProfile,
    #[serde(default)]
    pub weather: WeatherProfile,
}

impl Default for VisualProfileDef {
    fn default() -> Self {
        Self {
            schema_version: default_schema_version(),
            preset_name: default_preset_name(),
            quality_tier: QualityTier::Medium,
            lighting: LightingProfile::default(),
            post_process: PostProcessProfile::default(),
            terrain_material: TerrainMaterialProfile::default(),
            water: WaterVisualProfile::default(),
            ecology: EcologyVisualProfile::default(),
            character_and_feel: CharacterAndFeelProfile::default(),
            weather: WeatherProfile::default(),
        }
    }
}

impl VisualProfileDef {
    pub fn effective_ssao_enabled(&self) -> bool {
        self.post_process
            .ssao_enabled
            .unwrap_or(!matches!(self.quality_tier, QualityTier::Low))
    }

    pub fn effective_gi_mode(&self) -> GiMode {
        self.post_process
            .gi_mode
            .unwrap_or(match self.quality_tier {
                QualityTier::High => GiMode::Ssil,
                QualityTier::Low | QualityTier::Medium => GiMode::None,
            })
    }

    pub fn effective_volumetric_fog_enabled(&self) -> bool {
        self.post_process
            .volumetric_fog_enabled
            .unwrap_or(matches!(self.quality_tier, QualityTier::High))
    }

    pub fn effective_foliage_instancing_enabled(&self) -> bool {
        self.ecology
            .foliage_instancing_enabled
            .unwrap_or(!matches!(self.quality_tier, QualityTier::Low))
    }

    pub fn effective_ambient_particles_enabled(&self) -> bool {
        self.ecology
            .ambient_particles_enabled
            .unwrap_or(!matches!(self.quality_tier, QualityTier::Low))
    }

    pub fn effective_decals_enabled(&self) -> bool {
        self.ecology
            .decals_enabled
            .unwrap_or(matches!(self.quality_tier, QualityTier::High))
    }

    pub fn validate(&self) -> Result<(), DataError> {
        if self.schema_version == 0 || self.schema_version > CURRENT_VISUAL_PROFILE_SCHEMA_VERSION {
            return Err(DataError::InvalidVisualProfile {
                reason: format!(
                    "unsupported visual_profile schema_version {} (expected 1..={})",
                    self.schema_version, CURRENT_VISUAL_PROFILE_SCHEMA_VERSION
                ),
            });
        }
        check_range(
            "lighting.sun_energy_day",
            self.lighting.sun_energy_day,
            0.0,
            8.0,
        )?;
        check_range(
            "lighting.sun_energy_night",
            self.lighting.sun_energy_night,
            0.0,
            4.0,
        )?;
        check_range(
            "lighting.shadow_softness",
            self.lighting.shadow_softness,
            0.0,
            6.0,
        )?;
        check_range(
            "lighting.ambient_sky_contribution",
            self.lighting.ambient_sky_contribution,
            0.0,
            1.0,
        )?;
        check_range(
            "post_process.exposure",
            self.post_process.exposure,
            0.2,
            4.0,
        )?;
        check_range(
            "post_process.contrast",
            self.post_process.contrast,
            0.5,
            2.0,
        )?;
        check_range(
            "post_process.saturation",
            self.post_process.saturation,
            0.0,
            2.5,
        )?;
        check_range(
            "post_process.brightness",
            self.post_process.brightness,
            0.2,
            2.5,
        )?;
        check_range(
            "post_process.color_temperature",
            self.post_process.color_temperature,
            -1.0,
            1.0,
        )?;
        check_range(
            "post_process.bloom_intensity",
            self.post_process.bloom_intensity,
            0.0,
            3.0,
        )?;
        check_range(
            "post_process.bloom_threshold",
            self.post_process.bloom_threshold,
            0.1,
            4.0,
        )?;
        check_range(
            "post_process.ssao_radius",
            self.post_process.ssao_radius,
            0.1,
            4.0,
        )?;
        check_range(
            "post_process.ssao_intensity",
            self.post_process.ssao_intensity,
            0.0,
            4.0,
        )?;
        check_range(
            "post_process.volumetric_fog_density",
            self.post_process.volumetric_fog_density,
            0.0,
            0.2,
        )?;
        check_range(
            "post_process.distance_fog_density",
            self.post_process.distance_fog_density,
            0.0,
            0.1,
        )?;
        check_range(
            "terrain_material.micro_normal_strength",
            self.terrain_material.micro_normal_strength,
            0.0,
            2.0,
        )?;
        check_range(
            "terrain_material.world_noise_strength",
            self.terrain_material.world_noise_strength,
            0.0,
            0.35,
        )?;
        check_range(
            "terrain_material.foliage_wind_strength",
            self.terrain_material.foliage_wind_strength,
            0.0,
            0.35,
        )?;
        check_range(
            "terrain_material.foliage_sss_strength",
            self.terrain_material.foliage_sss_strength,
            0.0,
            1.5,
        )?;
        for (name, mat) in &self.terrain_material.material_overrides {
            check_range(
                &format!("material_overrides.{name}.roughness"),
                mat.roughness,
                0.0,
                1.0,
            )?;
            check_range(
                &format!("material_overrides.{name}.metallic"),
                mat.metallic,
                0.0,
                1.0,
            )?;
            check_range(
                &format!("material_overrides.{name}.specular"),
                mat.specular,
                0.0,
                1.0,
            )?;
            check_range(
                &format!("material_overrides.{name}.noise_scale"),
                mat.noise_scale,
                0.0,
                3.0,
            )?;
        }
        check_range("water.wave_amplitude", self.water.wave_amplitude, 0.0, 0.3)?;
        check_range("water.wave_speed", self.water.wave_speed, 0.0, 5.0)?;
        check_range(
            "water.caustics_strength",
            self.water.caustics_strength,
            0.0,
            1.5,
        )?;
        check_range(
            "water.foam_depth_fade",
            self.water.foam_depth_fade,
            0.05,
            3.0,
        )?;
        check_range(
            "water.fresnel_strength",
            self.water.fresnel_strength,
            0.0,
            1.5,
        )?;
        check_range("water.roughness", self.water.roughness, 0.02, 1.0)?;
        check_range(
            "ecology.foliage_density",
            self.ecology.foliage_density,
            0.0,
            1.0,
        )?;
        check_range(
            "ecology.foliage_draw_distance",
            self.ecology.foliage_draw_distance,
            4.0,
            96.0,
        )?;
        if self.ecology.max_decals > 256 {
            return Err(DataError::InvalidVisualProfile {
                reason: format!(
                    "ecology.max_decals {} exceeds maximum 256",
                    self.ecology.max_decals
                ),
            });
        }
        check_range(
            "character_and_feel.fresnel_rim_strength",
            self.character_and_feel.fresnel_rim_strength,
            0.0,
            1.5,
        )?;
        check_range(
            "character_and_feel.hit_stop_ms",
            self.character_and_feel.hit_stop_ms,
            0.0,
            150.0,
        )?;
        check_range(
            "character_and_feel.screen_shake_strength",
            self.character_and_feel.screen_shake_strength,
            0.0,
            1.0,
        )?;
        check_range(
            "character_and_feel.squash_stretch_strength",
            self.character_and_feel.squash_stretch_strength,
            0.0,
            2.0,
        )?;
        check_range(
            "character_and_feel.secondary_motion_strength",
            self.character_and_feel.secondary_motion_strength,
            0.0,
            2.0,
        )?;
        check_range(
            "character_and_feel.camera_damping",
            self.character_and_feel.camera_damping,
            2.0,
            40.0,
        )?;
        check_range(
            "character_and_feel.dof_blur_amount",
            self.character_and_feel.dof_blur_amount,
            0.0,
            0.5,
        )?;
        if self.weather.clear_duration_sec < 10 || self.weather.clear_duration_sec > 86_400 {
            return Err(DataError::InvalidVisualProfile {
                reason: format!(
                    "weather.clear_duration_sec ({}) must be within [10, 86400]",
                    self.weather.clear_duration_sec
                ),
            });
        }
        if self.weather.rain_duration_sec < 10 || self.weather.rain_duration_sec > 86_400 {
            return Err(DataError::InvalidVisualProfile {
                reason: format!(
                    "weather.rain_duration_sec ({}) must be within [10, 86400]",
                    self.weather.rain_duration_sec
                ),
            });
        }
        check_range(
            "weather.thunder_chance",
            self.weather.thunder_chance,
            0.0,
            1.0,
        )?;
        check_range(
            "weather.cloud_height",
            self.weather.cloud_height,
            24.0,
            256.0,
        )?;
        check_range(
            "weather.cloud_coverage",
            self.weather.cloud_coverage,
            0.0,
            1.0,
        )?;
        check_range("weather.cloud_speed", self.weather.cloud_speed, 0.0, 5.0)?;
        check_range("weather.star_density", self.weather.star_density, 0.0, 1.5)?;
        check_range(
            "weather.rain_intensity",
            self.weather.rain_intensity,
            0.0,
            2.0,
        )?;
        check_range(
            "weather.wet_ground_gloss",
            self.weather.wet_ground_gloss,
            0.0,
            1.0,
        )?;
        Ok(())
    }

    pub fn merge_overlay_value(&self, patch: &Value, path: &str) -> Result<Self, DataError> {
        let mut merged = serde_json::to_value(self).map_err(|source| DataError::Json {
            path: path.to_string(),
            source,
        })?;
        deep_merge_json(&mut merged, patch);
        let parsed: Self = serde_json::from_value(merged).map_err(|source| DataError::Json {
            path: path.to_string(),
            source,
        })?;
        parsed.validate()?;
        Ok(parsed)
    }
}

fn check_range(field: &str, value: f32, min: f32, max: f32) -> Result<(), DataError> {
    if !value.is_finite() || value < min || value > max {
        return Err(DataError::InvalidVisualProfile {
            reason: format!("{field} ({value}) must be within [{min}, {max}]"),
        });
    }
    Ok(())
}

fn deep_merge_json(base: &mut Value, patch: &Value) {
    match (base, patch) {
        (Value::Object(b_map), Value::Object(p_map)) => {
            for (k, v) in p_map {
                match b_map.get_mut(k) {
                    Some(existing) if existing.is_object() && v.is_object() => {
                        deep_merge_json(existing, v);
                    }
                    _ => {
                        b_map.insert(k.clone(), v.clone());
                    }
                }
            }
        }
        (b, p) => {
            *b = p.clone();
        }
    }
}

fn default_schema_version() -> u32 {
    CURRENT_VISUAL_PROFILE_SCHEMA_VERSION
}
fn default_preset_name() -> String {
    "sunlit_cedar".to_string()
}
fn default_true() -> bool {
    true
}
fn default_one() -> f32 {
    1.0
}
fn default_sun_energy_day() -> f32 {
    1.25
}
fn default_sun_energy_night() -> f32 {
    0.24
}
fn default_shadow_softness() -> f32 {
    1.6
}
fn default_ambient_sky_contribution() -> f32 {
    0.72
}
fn default_day_tint() -> String {
    "#FFF6E3".to_string()
}
fn default_dusk_tint() -> String {
    "#FF9A5A".to_string()
}
fn default_night_tint() -> String {
    "#7FA0E0".to_string()
}
fn default_exposure() -> f32 {
    1.04
}
fn default_contrast() -> f32 {
    1.05
}
fn default_saturation() -> f32 {
    1.08
}
fn default_color_temperature() -> f32 {
    0.06
}
fn default_bloom_intensity() -> f32 {
    0.38
}
fn default_bloom_threshold() -> f32 {
    1.05
}
fn default_ssao_radius() -> f32 {
    0.95
}
fn default_ssao_intensity() -> f32 {
    1.35
}
fn default_volumetric_fog_density() -> f32 {
    0.008
}
fn default_distance_fog_density() -> f32 {
    0.0045
}
fn default_block_roughness() -> f32 {
    0.85
}
fn default_block_specular() -> f32 {
    0.35
}
fn default_micro_normal_strength() -> f32 {
    0.32
}
fn default_world_noise_strength() -> f32 {
    0.075
}
fn default_foliage_wind_strength() -> f32 {
    0.045
}
fn default_foliage_sss_strength() -> f32 {
    0.42
}
fn default_wave_amplitude() -> f32 {
    0.055
}
fn default_wave_speed() -> f32 {
    1.15
}
fn default_caustics_strength() -> f32 {
    0.38
}
fn default_foam_depth_fade() -> f32 {
    0.65
}
fn default_fresnel_strength() -> f32 {
    0.58
}
fn default_water_shallow() -> String {
    "#4CBFA8".to_string()
}
fn default_water_deep() -> String {
    "#1C5E8A".to_string()
}
fn default_water_roughness() -> f32 {
    0.12
}
fn default_foliage_density() -> f32 {
    0.55
}
fn default_foliage_draw_distance() -> f32 {
    28.0
}
fn default_max_decals() -> u32 {
    48
}
fn default_fresnel_rim_strength() -> f32 {
    0.35
}
fn default_fresnel_rim_color() -> String {
    "#FFE5B8".to_string()
}
fn default_hit_stop_ms() -> f32 {
    48.0
}
fn default_screen_shake_strength() -> f32 {
    0.14
}
fn default_squash_stretch_strength() -> f32 {
    0.75
}
fn default_secondary_motion_strength() -> f32 {
    0.65
}
fn default_camera_damping() -> f32 {
    14.0
}
fn default_dof_blur_amount() -> f32 {
    0.08
}
fn default_clear_duration_sec() -> u32 {
    600
}
fn default_rain_duration_sec() -> u32 {
    240
}
fn default_thunder_chance() -> f32 {
    0.25
}
fn default_cloud_height() -> f32 {
    68.0
}
fn default_cloud_coverage() -> f32 {
    0.48
}
fn default_cloud_speed() -> f32 {
    0.55
}
fn default_star_density() -> f32 {
    0.78
}
fn default_wet_ground_gloss() -> f32 {
    0.82
}
