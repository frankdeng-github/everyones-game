extends Node
class_name VisualEnvironmentController

## Unified visual profile applier shared across OurWorld, main_runtime, and Studio Viewport.
## Self-contained runtime module with zero editor/studio dependencies.

signal profile_applied(profile: Dictionary)

const GRAPHICS_SETTINGS_PATH: String = "user://graphics_settings.json"
const VoxelSkyShader = preload("res://shaders/voxel_sky.gdshader")

var _profile: Dictionary = {}
var _base_profile: Dictionary = {}
var _project_dir: String = ""
var _world_env: WorldEnvironment = null
var _sun_light: DirectionalLight3D = null
var _scene_host: Node = null
var _terrain_material: ShaderMaterial = null
var _water_material: ShaderMaterial = null
var _bypass_polish: bool = false
var _user_quality_override: String = ""
var _day_time_ticks: int = 1000
var _daylight_factor: float = 1.0
var _texture_layers: PackedStringArray = PackedStringArray()
var _is_headless: bool = false
var _loaded_hdri_path: String = ""
var _last_lut_sig: String = ""
var _sky_colors_initialized: bool = false
var _last_sky_top: Color = Color.BLACK
var _last_sky_horizon: Color = Color.BLACK
var _last_sky_ground_bottom: Color = Color.BLACK
var _last_sun_pitch: float = -999.0
var _last_sun_color: Color = Color.BLACK
var _last_sun_energy: float = -1.0
var _last_sun_shadow_tier: String = ""
var _last_sun_shadow_blur: float = -1.0
var _weather_name: String = "clear"
var _rain_strength: float = 0.0
var _thunder_strength: float = 0.0
var _lightning_flash: float = 0.0
var _moon_phase: int = 0
var _rain_wetness: float = 0.0
var _sky_shader_mat: ShaderMaterial = null


func _ready() -> void:
	_is_headless = DisplayServer.get_name().to_lower().contains("headless")
	_load_user_graphics_settings()


func _process(delta: float) -> void:
	var wcfg: Dictionary = _profile.get("weather", {})
	var wet_on := (not _bypass_polish) and bool(wcfg.get("enabled", true)) and bool(wcfg.get("wet_ground_enabled", true))
	var target_wet := _rain_strength if wet_on else 0.0
	var rate := 0.22 if target_wet > _rain_wetness else 0.075
	if absf(_rain_wetness - target_wet) > 0.001:
		_rain_wetness = move_toward(_rain_wetness, target_wet, delta * rate)
		if _terrain_material != null:
			_terrain_material.set_shader_parameter("rain_wetness", _rain_wetness)


func setup(
	world_env: WorldEnvironment,
	sun_light: DirectionalLight3D,
	terrain_mat: ShaderMaterial,
	water_mat: ShaderMaterial,
	project_dir: String = "",
	world_bridge: Node = null,
	scene_host: Node = null
) -> void:
	_world_env = world_env
	_sun_light = sun_light
	_terrain_material = terrain_mat
	_water_material = water_mat
	_project_dir = project_dir
	_scene_host = scene_host
	_ensure_scene_nodes()
	load_profile_from_sources(world_bridge)
	apply_current_profile()


func set_materials(terrain_mat: ShaderMaterial, water_mat: ShaderMaterial) -> void:
	_terrain_material = terrain_mat
	_water_material = water_mat
	_apply_shader_uniforms()


func set_project_dir(project_dir: String) -> void:
	_project_dir = project_dir


func get_profile() -> Dictionary:
	return _profile.duplicate(true)


func get_effective_quality_tier() -> String:
	if not _user_quality_override.is_empty():
		return _user_quality_override
	return str(_profile.get("quality_tier", "medium")).to_lower()


func set_quality_tier(tier: String, persist_user_pref: bool = false) -> void:
	var norm := tier.strip_edges().to_lower()
	if not (norm in ["low", "medium", "high"]):
		return
	if persist_user_pref:
		_user_quality_override = norm
		_save_user_graphics_settings()
	else:
		_user_quality_override = ""
		_profile["quality_tier"] = norm
	apply_current_profile()


func set_bypass_polish(enabled: bool) -> void:
	_bypass_polish = enabled
	apply_current_profile()


func is_bypass_polish() -> bool:
	return _bypass_polish


func reset_to_defaults() -> Dictionary:
	_user_quality_override = ""
	_profile = _base_profile.duplicate(true)
	if _profile.is_empty():
		_profile = default_profile_dict()
	apply_current_profile()
	return get_profile()


func apply_profile_dict(new_profile: Dictionary) -> void:
	_profile = _deep_merge(default_profile_dict(), new_profile)
	apply_current_profile()


func load_profile_from_sources(world_bridge: Node = null) -> Dictionary:
	var merged := default_profile_dict()
	var base_path := ProjectSettings.globalize_path("res://../data/visual_profile.json")
	var base_doc := _read_json_dict(base_path)
	if not base_doc.is_empty():
		merged = _deep_merge(merged, base_doc)
	_base_profile = merged.duplicate(true)

	if world_bridge != null and world_bridge.has_method("get_visual_profile_json"):
		var raw_json := str(world_bridge.call("get_visual_profile_json"))
		var parsed = JSON.parse_string(raw_json)
		if typeof(parsed) == TYPE_DICTIONARY and not (parsed as Dictionary).is_empty():
			merged = _deep_merge(merged, parsed as Dictionary)

	if not _project_dir.is_empty():
		for rel in ["visual_profile.json", "data/visual_profile.json"]:
			var ov_doc := _read_json_dict(_project_dir.path_join(rel))
			if not ov_doc.is_empty():
				merged = _deep_merge(merged, ov_doc)

	_profile = merged
	return get_profile()


func resolve_save_target_path() -> String:
	if not _project_dir.is_empty() and DirAccess.dir_exists_absolute(_project_dir):
		if FileAccess.file_exists(_project_dir.path_join("project.json")):
			return _project_dir.path_join("visual_profile.json")
	return ProjectSettings.globalize_path("res://../data/visual_profile.json")


func save_profile_to_path(target_path: String = "") -> Dictionary:
	var dst := target_path if not target_path.is_empty() else resolve_save_target_path()
	var parent_dir := dst.get_base_dir()
	if not parent_dir.is_empty():
		DirAccess.make_dir_recursive_absolute(parent_dir)
	var tmp_path := dst + ".tmp"
	var payload := JSON.stringify(_profile, "  ") + "\n"
	var f := FileAccess.open(tmp_path, FileAccess.WRITE)
	if f == null:
		return {"ok": false, "path": dst, "error": "Failed to open temp file for writing"}
	f.store_string(payload)
	f.close()
	var err := DirAccess.rename_absolute(tmp_path, dst)
	if err != OK:
		return {"ok": false, "path": dst, "error": "Failed to rename temp file (err=%d)" % err}
	return {"ok": true, "path": dst}


func update_day_night(day_ticks: int, daylight: float) -> void:
	_day_time_ticks = day_ticks
	_daylight_factor = clampf(daylight, 0.05, 1.0)
	_apply_day_night_lighting()


func update_weather(weather_name: String, rain_strength: float, thunder_strength: float, lightning_flash: float, moon_phase: int) -> void:
	_weather_name = weather_name
	_rain_strength = clampf(rain_strength, 0.0, 1.0)
	_thunder_strength = clampf(thunder_strength, 0.0, 1.0)
	_lightning_flash = clampf(lightning_flash, 0.0, 1.0)
	_moon_phase = moon_phase & 7
	if _rain_strength >= 0.99 and _rain_wetness < 0.05:
		# Snap faster when user explicitly switches weather via command/panel.
		var wcfg: Dictionary = _profile.get("weather", {})
		if bool(wcfg.get("enabled", true)) and bool(wcfg.get("wet_ground_enabled", true)):
			_rain_wetness = maxf(_rain_wetness, 0.35)
	_apply_day_night_lighting()
	_apply_weather_uniforms()


func get_weather_state() -> Dictionary:
	return {
		"weather": _weather_name,
		"rain_strength": _rain_strength,
		"thunder_strength": _thunder_strength,
		"lightning_flash": _lightning_flash,
		"moon_phase": _moon_phase,
		"rain_wetness": _rain_wetness,
	}


func set_rain_wetness_immediate(wetness: float) -> void:
	_rain_wetness = clampf(wetness, 0.0, 1.0)
	if _terrain_material != null:
		_terrain_material.set_shader_parameter("rain_wetness", _rain_wetness)


func rebuild_terrain_support_textures(layers: PackedStringArray, block_images: Array[Image]) -> void:
	_texture_layers = layers
	_last_lut_sig = ""
	if _terrain_material == null:
		return
	var lut := _build_material_lut(layers)
	if lut != null:
		_terrain_material.set_shader_parameter("material_lut", lut)
		_terrain_material.set_shader_parameter("material_lut_size", maxi(layers.size(), 1))
		_last_lut_sig = _compute_material_lut_sig()
	var normals := _build_micro_normal_array(layers, block_images)
	if normals != null:
		_terrain_material.set_shader_parameter("block_normals", normals)


func apply_current_profile() -> void:
	if _profile.is_empty():
		_profile = default_profile_dict()
	_ensure_scene_nodes()
	_apply_environment()
	_apply_day_night_lighting()
	_apply_shader_uniforms()
	if not _texture_layers.is_empty() and _terrain_material != null:
		var lut_sig := _compute_material_lut_sig()
		if lut_sig != _last_lut_sig:
			var lut := _build_material_lut(_texture_layers)
			if lut != null:
				_terrain_material.set_shader_parameter("material_lut", lut)
				_terrain_material.set_shader_parameter("material_lut_size", maxi(_texture_layers.size(), 1))
				_last_lut_sig = lut_sig
	profile_applied.emit(get_profile())


func _compute_material_lut_sig() -> String:
	var tmat: Dictionary = _profile.get("terrain_material", {})
	var overrides: Dictionary = tmat.get("material_overrides", {})
	return str(_texture_layers.size()) + "|" + ",".join(_texture_layers) + "|" + JSON.stringify(overrides)


func _ensure_scene_nodes() -> void:
	var lookup_host := _scene_host if _scene_host != null else get_parent()
	if _world_env == null:
		if lookup_host != null:
			_world_env = lookup_host.get_node_or_null("WorldEnvironment") as WorldEnvironment
		if _world_env == null:
			_world_env = get_node_or_null("WorldEnvironment") as WorldEnvironment
		if _world_env == null:
			_world_env = WorldEnvironment.new()
			_world_env.name = "WorldEnvironment"
			add_child(_world_env)
	if _world_env != null and _world_env.environment == null:
		_world_env.environment = Environment.new()
	if _sun_light == null:
		if lookup_host != null:
			_sun_light = lookup_host.get_node_or_null("DirectionalLight3D") as DirectionalLight3D
		if _sun_light == null:
			_sun_light = get_node_or_null("DirectionalLight3D") as DirectionalLight3D
		if _sun_light == null:
			_sun_light = DirectionalLight3D.new()
			_sun_light.name = "DirectionalLight3D"
			_sun_light.position = Vector3(0.0, 28.0, 0.0)
			_sun_light.rotation = Vector3(deg_to_rad(-48.0), deg_to_rad(28.0), 0.0)
			add_child(_sun_light)


func _effective_bool(section: Dictionary, key: String, low_val: bool, med_val: bool, high_val: bool) -> bool:
	if _bypass_polish:
		return false
	if section.has(key) and section[key] != null:
		return bool(section[key])
	match get_effective_quality_tier():
		"low":
			return low_val
		"high":
			return high_val
		_:
			return med_val


func _effective_gi_mode(post: Dictionary) -> String:
	if _bypass_polish:
		return "none"
	if post.has("gi_mode") and post["gi_mode"] != null and not str(post["gi_mode"]).is_empty():
		return str(post["gi_mode"]).to_lower()
	return "ssil" if get_effective_quality_tier() == "high" else "none"


func _apply_environment() -> void:
	if _world_env == null or _world_env.environment == null:
		return
	var env := _world_env.environment
	var lighting: Dictionary = _profile.get("lighting", {})
	var post: Dictionary = _profile.get("post_process", {})
	var tier := get_effective_quality_tier()

	# Sky (ProceduralSkyMaterial or optional HDRI PanoramaSkyMaterial).
	var sky_mode := str(lighting.get("sky_mode", "procedural")).to_lower()
	var hdri_path := str(lighting.get("hdri_path", "")).strip_edges()
	env.background_mode = Environment.BG_SKY
	if env.sky == null:
		env.sky = Sky.new()
	# Incremental sky radiance updates avoid full cubemap rebake stalls in Forward+.
	if env.sky.process_mode != Sky.PROCESS_MODE_INCREMENTAL:
		env.sky.process_mode = Sky.PROCESS_MODE_INCREMENTAL
	var want_rad := Sky.RADIANCE_SIZE_256 if tier == "high" else Sky.RADIANCE_SIZE_128
	if env.sky.radiance_size != want_rad:
		env.sky.radiance_size = want_rad
	if sky_mode == "hdri_panorama" and not hdri_path.is_empty() and not _is_headless:
		var resolved := _resolve_asset_path(hdri_path)
		if not resolved.is_empty() and FileAccess.file_exists(resolved):
			if not (env.sky.sky_material is PanoramaSkyMaterial) or _loaded_hdri_path != resolved:
				var img := Image.load_from_file(resolved)
				if img != null:
					var pmat := PanoramaSkyMaterial.new()
					pmat.panorama = ImageTexture.create_from_image(img)
					env.sky.sky_material = pmat
					_loaded_hdri_path = resolved
					_sky_colors_initialized = false
	else:
		if _sky_shader_mat == null:
			_sky_shader_mat = ShaderMaterial.new()
			_sky_shader_mat.shader = VoxelSkyShader
		if env.sky.sky_material != _sky_shader_mat:
			env.sky.sky_material = _sky_shader_mat
			_sky_colors_initialized = false
		_loaded_hdri_path = ""

	env.ambient_light_source = Environment.AMBIENT_SOURCE_SKY
	env.ambient_light_sky_contribution = clampf(float(lighting.get("ambient_sky_contribution", 0.72)), 0.0, 1.0)
	env.reflected_light_source = Environment.REFLECTION_SOURCE_SKY

	if _bypass_polish:
		env.tonemap_mode = Environment.TONE_MAPPER_LINEAR
		env.tonemap_exposure = 1.0
		if env.adjustment_enabled:
			env.adjustment_enabled = false
		if env.glow_enabled:
			env.glow_enabled = false
		if env.ssao_enabled:
			env.ssao_enabled = false
		if env.ssil_enabled:
			env.ssil_enabled = false
		if env.sdfgi_enabled:
			env.sdfgi_enabled = false
		if env.volumetric_fog_enabled:
			env.volumetric_fog_enabled = false
		if not env.fog_enabled:
			env.fog_enabled = true
		env.fog_density = 0.004
		return

	# Tone Mapping.
	var tm := str(post.get("tonemap_mode", "agx")).to_lower()
	var want_tm := Environment.TONE_MAPPER_AGX
	match tm:
		"aces":
			want_tm = Environment.TONE_MAPPER_ACES
		"filmic":
			want_tm = Environment.TONE_MAPPER_FILMIC
		"linear":
			want_tm = Environment.TONE_MAPPER_LINEAR
	if env.tonemap_mode != want_tm:
		env.tonemap_mode = want_tm
	env.tonemap_exposure = clampf(float(post.get("exposure", 1.04)), 0.2, 4.0)
	env.tonemap_white = clampf(float(post.get("white_point", 1.0)), 0.5, 16.0)

	# Color Grading adjustments.
	if not env.adjustment_enabled:
		env.adjustment_enabled = true
	env.adjustment_brightness = clampf(float(post.get("brightness", 1.0)), 0.2, 2.5)
	env.adjustment_contrast = clampf(float(post.get("contrast", 1.05)), 0.5, 2.0)
	env.adjustment_saturation = clampf(float(post.get("saturation", 1.08)), 0.0, 2.5)

	# Emissive Bloom.
	var bloom_on := bool(post.get("bloom_enabled", true)) and tier != "low" and not _is_headless
	if env.glow_enabled != bloom_on:
		env.glow_enabled = bloom_on
	if bloom_on:
		env.glow_intensity = clampf(float(post.get("bloom_intensity", 0.38)), 0.0, 3.0)
		env.glow_bloom = clampf(float(post.get("bloom_intensity", 0.38)) * 0.45, 0.0, 1.0)
		env.glow_hdr_threshold = clampf(float(post.get("bloom_threshold", 1.05)), 0.1, 4.0)
		env.glow_blend_mode = Environment.GLOW_BLEND_MODE_SOFTLIGHT

	# SSAO.
	var ssao_on := _effective_bool(post, "ssao_enabled", false, true, true) and not _is_headless
	if env.ssao_enabled != ssao_on:
		env.ssao_enabled = ssao_on
	if ssao_on:
		env.ssao_radius = clampf(float(post.get("ssao_radius", 0.95)), 0.1, 4.0)
		env.ssao_intensity = clampf(float(post.get("ssao_intensity", 1.35)), 0.0, 4.0)

	# Global Illumination (SSIL / SDFGI).
	var gi := _effective_gi_mode(post)
	var want_ssil := (gi == "ssil") and not _is_headless
	var want_sdfgi := (gi == "sdfgi") and not _is_headless
	if env.ssil_enabled != want_ssil:
		env.ssil_enabled = want_ssil
	if env.sdfgi_enabled != want_sdfgi:
		env.sdfgi_enabled = want_sdfgi
	if want_ssil:
		env.ssil_intensity = 0.85
		env.ssil_radius = 4.0

	# Distance Fog + Optional Volumetric Fog (thickens organically during rain/thunder).
	var dist_fog := clampf(float(post.get("distance_fog_density", 0.0045)), 0.0, 0.1)
	var eff_fog := dist_fog + _rain_strength * 0.0045 + _thunder_strength * 0.0035
	var want_fog := eff_fog > 0.0001
	if env.fog_enabled != want_fog:
		env.fog_enabled = want_fog
	env.fog_density = eff_fog
	env.fog_sky_affect = lerpf(0.35, 0.65, _rain_strength)

	var vfog_on := _effective_bool(post, "volumetric_fog_enabled", false, false, true) and not _is_headless
	if env.volumetric_fog_enabled != vfog_on:
		env.volumetric_fog_enabled = vfog_on
	if vfog_on:
		env.volumetric_fog_density = clampf(float(post.get("volumetric_fog_density", 0.008)), 0.0, 0.2)
		env.volumetric_fog_anisotropy = 0.55
		env.volumetric_fog_length = 48.0


func _apply_day_night_lighting() -> void:
	var lighting: Dictionary = _profile.get("lighting", {})
	var post: Dictionary = _profile.get("post_process", {})
	var day_frac := fmod(float(_day_time_ticks), 24000.0) / 24000.0
	var sun_angle := day_frac * TAU
	var t_day := clampf((_daylight_factor - 0.16) / 0.84, 0.0, 1.0)
	var dusk := clampf(1.0 - absf(day_frac - 0.5) * 10.0, 0.0, 1.0) + clampf(1.0 - minf(day_frac, 1.0 - day_frac) * 10.0, 0.0, 1.0)
	dusk = clampf(dusk, 0.0, 1.0)

	var day_col := Color.from_string(str(lighting.get("day_tint", "#FFF6E3")), Color(1.0, 0.965, 0.89))
	var dusk_col := Color.from_string(str(lighting.get("dusk_tint", "#FF9A5A")), Color(1.0, 0.60, 0.35))
	var night_col := Color.from_string(str(lighting.get("night_tint", "#7FA0E0")), Color(0.50, 0.63, 0.88))

	# Subtle global color temperature shift (+warm amber, -cool sky).
	var temp := 0.0 if _bypass_polish else clampf(float(post.get("color_temperature", 0.06)), -1.0, 1.0)
	var temp_mult := Color(
		1.0 + maxf(temp, 0.0) * 0.12 - maxf(-temp, 0.0) * 0.08,
		1.0 + temp * 0.02,
		1.0 - maxf(temp, 0.0) * 0.10 + maxf(-temp, 0.0) * 0.14
	)

	if _sun_light != null:
		var pitch := -sin(sun_angle) * deg_to_rad(75.0) - deg_to_rad(12.0)
		if day_frac >= 0.5:
			pitch = -sin((day_frac - 0.5) * TAU) * deg_to_rad(55.0) - deg_to_rad(18.0)
		if absf(pitch - _last_sun_pitch) > 0.0015:
			_last_sun_pitch = pitch
			_sun_light.rotation = Vector3(pitch, deg_to_rad(28.0), 0.0)
		var base_sun := night_col.lerp(day_col, t_day).lerp(dusk_col, dusk * 0.65)
		var final_sun := Color(
			clampf(base_sun.r * temp_mult.r, 0.0, 1.0),
			clampf(base_sun.g * temp_mult.g, 0.0, 1.0),
			clampf(base_sun.b * temp_mult.b, 0.0, 1.0)
		)
		if _color_delta(final_sun, _last_sun_color) > 0.002:
			_last_sun_color = final_sun
			_sun_light.light_color = final_sun
		var e_day := clampf(float(lighting.get("sun_energy_day", 1.25)), 0.0, 8.0)
		var e_night := clampf(float(lighting.get("sun_energy_night", 0.24)), 0.0, 4.0)
		var rain_atten := 1.0 - _rain_strength * 0.42 - _thunder_strength * 0.25
		var energy := lerpf(e_night, e_day, t_day) * maxf(rain_atten, 0.25) + _lightning_flash * 1.15
		if absf(energy - _last_sun_energy) > 0.002:
			_last_sun_energy = energy
			_sun_light.light_energy = energy
		var tier := get_effective_quality_tier()
		var blur := 1.0 if tier == "low" else clampf(float(lighting.get("shadow_softness", 1.6)), 0.0, 6.0)
		if tier != _last_sun_shadow_tier or absf(blur - _last_sun_shadow_blur) > 0.002:
			_last_sun_shadow_tier = tier
			_last_sun_shadow_blur = blur
			_sun_light.shadow_enabled = true
			_sun_light.shadow_blur = blur
			_sun_light.directional_shadow_blend_splits = (tier != "low")
			_sun_light.directional_shadow_max_distance = 72.0 if tier == "low" else (110.0 if tier == "medium" else 150.0)

	var clear_top := Color(0.025, 0.045, 0.115).lerp(Color(0.24, 0.54, 0.86), t_day)
	var clear_hor := Color(0.065, 0.095, 0.185).lerp(Color(0.75, 0.85, 0.94), t_day).lerp(dusk_col, dusk * 0.68)
	var rain_top := Color(0.04, 0.055, 0.09).lerp(Color(0.32, 0.39, 0.47), t_day)
	var rain_hor := Color(0.07, 0.09, 0.13).lerp(Color(0.52, 0.58, 0.64), t_day)
	var thunder_top := Color(0.02, 0.03, 0.06).lerp(Color(0.18, 0.22, 0.29), t_day)
	var thunder_hor := Color(0.04, 0.05, 0.09).lerp(Color(0.32, 0.36, 0.43), t_day)
	var top_col := clear_top.lerp(rain_top, _rain_strength).lerp(thunder_top, _thunder_strength * 0.85)
	var hor_col := clear_hor.lerp(rain_hor, _rain_strength).lerp(thunder_hor, _thunder_strength * 0.85)
	var ground_bot := Color(0.14, 0.13, 0.12).lerp(Color(0.30, 0.27, 0.22), t_day).lerp(Color(0.16, 0.18, 0.21), _rain_strength * 0.6)
	var sun_dir_vec := Vector3(cos(sun_angle) * 0.86, sin(sun_angle), cos(sun_angle) * 0.51).normalized()
	if _world_env != null and _world_env.environment != null:
		var env := _world_env.environment
		# Deadband sky material writes to avoid triggering 20Hz Forward+ sky radiance cubemap rebakes.
		var sky_changed := (
			not _sky_colors_initialized
			or _color_delta(top_col, _last_sky_top) > 0.004
			or _color_delta(hor_col, _last_sky_horizon) > 0.004
			or _color_delta(ground_bot, _last_sky_ground_bottom) > 0.004
			or _lightning_flash > 0.01
		)
		if sky_changed:
			_sky_colors_initialized = true
			_last_sky_top = top_col
			_last_sky_horizon = hor_col
			_last_sky_ground_bottom = ground_bot
			if env.sky != null and env.sky.sky_material == _sky_shader_mat and _sky_shader_mat != null:
				_sky_shader_mat.set_shader_parameter("sky_top_color", top_col)
				_sky_shader_mat.set_shader_parameter("sky_horizon_color", hor_col)
				_sky_shader_mat.set_shader_parameter("ground_horizon_color", hor_col.darkened(0.22))
				_sky_shader_mat.set_shader_parameter("ground_bottom_color", ground_bot)
				_sky_shader_mat.set_shader_parameter("sun_dir", sun_dir_vec)
				_sky_shader_mat.set_shader_parameter("daylight_factor", _daylight_factor)
			elif env.sky != null and env.sky.sky_material is ProceduralSkyMaterial:
				var psky := env.sky.sky_material as ProceduralSkyMaterial
				psky.sky_top_color = top_col
				psky.sky_horizon_color = hor_col
				psky.ground_horizon_color = hor_col.darkened(0.22)
				psky.ground_bottom_color = ground_bot
			env.fog_light_color = hor_col
			env.volumetric_fog_albedo = hor_col.lerp(Color.WHITE, 0.25)
		elif env.sky != null and env.sky.sky_material == _sky_shader_mat and _sky_shader_mat != null:
			_sky_shader_mat.set_shader_parameter("sun_dir", sun_dir_vec)
			_sky_shader_mat.set_shader_parameter("daylight_factor", _daylight_factor)

		var dist_fog := clampf(float(post.get("distance_fog_density", 0.0045)), 0.0, 0.1)
		if not _bypass_polish:
			env.fog_density = dist_fog + _rain_strength * 0.0045 + _thunder_strength * 0.0035

	if _terrain_material != null:
		_terrain_material.set_shader_parameter("daylight_factor", _daylight_factor)
	if _water_material != null:
		_water_material.set_shader_parameter("daylight_factor", _daylight_factor)
		_water_material.set_shader_parameter("sky_reflect_color", hor_col)


func _apply_weather_uniforms() -> void:
	var wcfg: Dictionary = _profile.get("weather", {})
	var weather_on := (not _bypass_polish) and bool(wcfg.get("enabled", true))
	var stars_on := 1.0 if (not _bypass_polish and bool(wcfg.get("stars_enabled", true))) else 0.0
	var star_dens := clampf(float(wcfg.get("star_density", 0.78)), 0.0, 1.5)
	var moon_ph_on := 1.0 if bool(wcfg.get("moon_phases_enabled", true)) else 0.0
	var wet_gloss := clampf(float(wcfg.get("wet_ground_gloss", 0.82)), 0.0, 1.0) if (weather_on and bool(wcfg.get("wet_ground_enabled", true))) else 0.0
	var eff_rain := _rain_strength if weather_on else 0.0
	var eff_thunder := _thunder_strength if weather_on else 0.0
	var eff_flash := _lightning_flash if (weather_on and bool(wcfg.get("lightning_enabled", true))) else 0.0

	if _sky_shader_mat != null:
		_sky_shader_mat.set_shader_parameter("rain_strength", eff_rain)
		_sky_shader_mat.set_shader_parameter("thunder_strength", eff_thunder)
		_sky_shader_mat.set_shader_parameter("lightning_flash", eff_flash)
		_sky_shader_mat.set_shader_parameter("stars_enabled", stars_on)
		_sky_shader_mat.set_shader_parameter("star_density", star_dens)
		_sky_shader_mat.set_shader_parameter("moon_phases_enabled", moon_ph_on)
		_sky_shader_mat.set_shader_parameter("moon_phase", _moon_phase)
	if _terrain_material != null:
		_terrain_material.set_shader_parameter("rain_wetness", _rain_wetness if weather_on else 0.0)
		_terrain_material.set_shader_parameter("wet_ground_gloss", wet_gloss)
	if _water_material != null:
		_water_material.set_shader_parameter("rain_strength", eff_rain)


static func _color_delta(a: Color, b: Color) -> float:
	return maxf(absf(a.r - b.r), maxf(absf(a.g - b.g), absf(a.b - b.b)))


func _apply_shader_uniforms() -> void:
	var tmat: Dictionary = _profile.get("terrain_material", {})
	var wcfg: Dictionary = _profile.get("water", {})
	var tier := get_effective_quality_tier()

	if _terrain_material != null:
		var pbr_on := (not _bypass_polish) and bool(tmat.get("pbr_enabled", true))
		_terrain_material.set_shader_parameter("pbr_enabled", 1.0 if pbr_on else 0.0)
		var norm_scale := 0.0 if (_bypass_polish or tier == "low") else float(tmat.get("micro_normal_strength", 0.32))
		var noise_scale := 0.0 if _bypass_polish else float(tmat.get("world_noise_strength", 0.075))
		var wind_scale := 0.0 if (_bypass_polish or tier == "low") else float(tmat.get("foliage_wind_strength", 0.045))
		var sss_scale := 0.0 if (_bypass_polish or tier == "low") else float(tmat.get("foliage_sss_strength", 0.42))
		_terrain_material.set_shader_parameter("micro_normal_strength", norm_scale)
		_terrain_material.set_shader_parameter("world_noise_strength", noise_scale)
		_terrain_material.set_shader_parameter("foliage_wind_strength", wind_scale)
		_terrain_material.set_shader_parameter("foliage_sss_strength", sss_scale)

	if _water_material != null:
		var wave_amp := 0.0 if _bypass_polish else float(wcfg.get("wave_amplitude", 0.055))
		var caustics := 0.0 if (_bypass_polish or tier == "low") else float(wcfg.get("caustics_strength", 0.38))
		var foam := 0.05 if _bypass_polish else float(wcfg.get("foam_depth_fade", 0.65))
		var fresnel := 0.0 if _bypass_polish else float(wcfg.get("fresnel_strength", 0.58))
		_water_material.set_shader_parameter("wave_amplitude", wave_amp)
		_water_material.set_shader_parameter("wave_speed", float(wcfg.get("wave_speed", 1.15)))
		_water_material.set_shader_parameter("caustics_strength", caustics)
		_water_material.set_shader_parameter("foam_depth_fade", foam)
		_water_material.set_shader_parameter("fresnel_strength", fresnel)
		_water_material.set_shader_parameter("water_roughness", float(wcfg.get("roughness", 0.12)))
		_water_material.set_shader_parameter(
			"tint_shallow",
			Color.from_string(str(wcfg.get("tint_shallow", "#4CBFA8")), Color(0.298, 0.749, 0.659))
		)
		_water_material.set_shader_parameter(
			"tint_deep",
			Color.from_string(str(wcfg.get("tint_deep", "#1C5E8A")), Color(0.110, 0.369, 0.541))
		)
	_apply_weather_uniforms()


func _build_material_lut(layers: PackedStringArray) -> ImageTexture:
	var width := maxi(layers.size(), 1)
	var img := Image.create(width, 2, false, Image.FORMAT_RGBA8)
	var tmat: Dictionary = _profile.get("terrain_material", {})
	var overrides: Dictionary = tmat.get("material_overrides", {})

	for i in range(width):
		var layer_name := str(layers[i]) if i < layers.size() else ""
		var props := _resolve_layer_material(layer_name, overrides)
		var r := clampf(float(props.get("roughness", 0.85)), 0.0, 1.0)
		var m := clampf(float(props.get("metallic", 0.0)), 0.0, 1.0)
		var s := clampf(float(props.get("specular", 0.35)), 0.0, 1.0)
		var ns := clampf(float(props.get("noise_scale", 1.0)) / 3.0, 0.0, 1.0)
		var wind := 1.0 if bool(props.get("foliage_wind", false)) else 0.0
		var sss := 1.0 if bool(props.get("foliage_sss", false)) else 0.0
		img.set_pixel(i, 0, Color(r, m, s, ns))
		img.set_pixel(i, 1, Color(wind, sss, 0.0, 1.0))

	return ImageTexture.create_from_image(img)


func _resolve_layer_material(layer_name: String, overrides: Dictionary) -> Dictionary:
	if overrides.has(layer_name) and typeof(overrides[layer_name]) == TYPE_DICTIONARY:
		return overrides[layer_name]
	var low := layer_name.to_lower()
	if low.contains("leaf") or low.contains("leaves") or low.contains("foliage"):
		return {"roughness": 0.86, "metallic": 0.0, "specular": 0.25, "foliage_wind": true, "foliage_sss": true, "noise_scale": 1.15}
	if low.contains("ore") or low.contains("iron") or low.contains("gold") or low.contains("metal"):
		return {"roughness": 0.50, "metallic": 0.32, "specular": 0.65, "foliage_wind": false, "foliage_sss": false, "noise_scale": 0.55}
	if low.contains("stone") or low.contains("cobble") or low.contains("brick"):
		return {"roughness": 0.78, "metallic": 0.04, "specular": 0.44, "foliage_wind": false, "foliage_sss": false, "noise_scale": 0.90}
	if low.contains("sand"):
		return {"roughness": 0.88, "metallic": 0.0, "specular": 0.32, "foliage_wind": false, "foliage_sss": false, "noise_scale": 1.05}
	if low.contains("grass") or low.contains("dirt"):
		return {"roughness": 0.93, "metallic": 0.0, "specular": 0.20, "foliage_wind": false, "foliage_sss": false, "noise_scale": 1.05}
	if low.contains("plank") or low.contains("log") or low.contains("wood"):
		return {"roughness": 0.82, "metallic": 0.0, "specular": 0.30, "foliage_wind": false, "foliage_sss": false, "noise_scale": 0.45}
	return {"roughness": 0.85, "metallic": 0.0, "specular": 0.35, "foliage_wind": false, "foliage_sss": false, "noise_scale": 0.8}


func _build_micro_normal_array(layers: PackedStringArray, block_images: Array[Image]) -> Texture2DArray:
	var normals: Array[Image] = []
	var count := maxi(block_images.size(), 1)
	for i in range(count):
		var layer_name := str(layers[i]) if i < layers.size() else ""
		var explicit_img := _try_load_explicit_normal(layer_name)
		if explicit_img != null:
			normals.append(explicit_img)
			continue
		var src: Image = block_images[i] if i < block_images.size() else null
		normals.append(_derive_sobel_normal(src))

	var tex_array := Texture2DArray.new()
	if tex_array.create_from_images(normals) != OK:
		return null
	return tex_array


func _try_load_explicit_normal(layer_name: String) -> Image:
	if layer_name.is_empty():
		return null
	var candidates: Array[String] = []
	if not _project_dir.is_empty():
		candidates.append(_project_dir.path_join("assets/textures/blocks/" + layer_name + "_n.png"))
	candidates.append(ProjectSettings.globalize_path("res://../assets/textures/blocks/" + layer_name + "_n.png"))
	for p in candidates:
		if FileAccess.file_exists(p):
			var img := Image.load_from_file(p)
			if img != null:
				if img.get_format() != Image.FORMAT_RGBA8:
					img.convert(Image.FORMAT_RGBA8)
				if img.get_width() != 16 or img.get_height() != 16:
					img.resize(16, 16, Image.INTERPOLATE_NEAREST)
				return img
	return null


static func _derive_sobel_normal(src: Image) -> Image:
	var out := Image.create(16, 16, false, Image.FORMAT_RGBA8)
	if src == null or src.get_width() <= 0 or src.get_height() <= 0:
		out.fill(Color(0.5, 0.5, 1.0, 1.0))
		return out
	var w := src.get_width()
	var h := src.get_height()
	var luma: PackedFloat32Array = PackedFloat32Array()
	luma.resize(16 * 16)
	for y in range(16):
		var sy := clampi(int(floor(float(y) * float(h) / 16.0)), 0, h - 1)
		for x in range(16):
			var sx := clampi(int(floor(float(x) * float(w) / 16.0)), 0, w - 1)
			var c := src.get_pixel(sx, sy)
			luma[y * 16 + x] = c.r * 0.299 + c.g * 0.587 + c.b * 0.114
	for y in range(16):
		var ym := (y + 15) % 16
		var yp := (y + 1) % 16
		for x in range(16):
			var xm := (x + 15) % 16
			var xp := (x + 1) % 16
			var tl := luma[ym * 16 + xm]
			var tc := luma[ym * 16 + x]
			var tr := luma[ym * 16 + xp]
			var ml := luma[y * 16 + xm]
			var mr := luma[y * 16 + xp]
			var bl := luma[yp * 16 + xm]
			var bc := luma[yp * 16 + x]
			var br := luma[yp * 16 + xp]
			var dx := (tr + 2.0 * mr + br) - (tl + 2.0 * ml + bl)
			var dy := (bl + 2.0 * bc + br) - (tl + 2.0 * tc + tr)
			var n := Vector3(-dx * 1.4, -dy * 1.4, 1.0).normalized()
			out.set_pixel(x, y, Color(n.x * 0.5 + 0.5, n.y * 0.5 + 0.5, n.z * 0.5 + 0.5, 1.0))
	return out


func _resolve_asset_path(rel_or_abs: String) -> String:
	if rel_or_abs.is_absolute_path() and FileAccess.file_exists(rel_or_abs):
		return rel_or_abs
	if not _project_dir.is_empty():
		var p := _project_dir.path_join(rel_or_abs)
		if FileAccess.file_exists(p):
			return p
	var repo_p := ProjectSettings.globalize_path("res://../" + rel_or_abs)
	if FileAccess.file_exists(repo_p):
		return repo_p
	return ""


func _load_user_graphics_settings() -> void:
	if _is_headless:
		return
	var doc := _read_json_dict(GRAPHICS_SETTINGS_PATH)
	var qt := str(doc.get("quality_tier", "")).strip_edges().to_lower()
	if qt in ["low", "medium", "high"]:
		_user_quality_override = qt


func _save_user_graphics_settings() -> void:
	if _is_headless:
		return
	var f := FileAccess.open(GRAPHICS_SETTINGS_PATH, FileAccess.WRITE)
	if f == null:
		return
	f.store_string(JSON.stringify({"quality_tier": _user_quality_override}, "  "))
	f.close()


static func _read_json_dict(path: String) -> Dictionary:
	if path.is_empty() or not FileAccess.file_exists(path):
		return {}
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return {}
	var parsed = JSON.parse_string(f.get_as_text())
	return parsed if typeof(parsed) == TYPE_DICTIONARY else {}


static func _deep_merge(base: Dictionary, patch: Dictionary) -> Dictionary:
	var out := base.duplicate(true)
	for k in patch.keys():
		var v = patch[k]
		if out.has(k) and typeof(out[k]) == TYPE_DICTIONARY and typeof(v) == TYPE_DICTIONARY:
			out[k] = _deep_merge(out[k] as Dictionary, v as Dictionary)
		else:
			out[k] = v.duplicate(true) if (typeof(v) == TYPE_DICTIONARY or typeof(v) == TYPE_ARRAY) else v
	return out


static func default_profile_dict() -> Dictionary:
	return {
		"schema_version": 1,
		"preset_name": "sunlit_cedar",
		"quality_tier": "medium",
		"lighting": {
			"sky_mode": "procedural",
			"sun_energy_day": 1.25,
			"sun_energy_night": 0.24,
			"shadow_softness": 1.6,
			"ambient_sky_contribution": 0.72,
			"day_tint": "#FFF6E3",
			"dusk_tint": "#FF9A5A",
			"night_tint": "#7FA0E0",
		},
		"post_process": {
			"tonemap_mode": "agx",
			"exposure": 1.04,
			"white_point": 1.0,
			"contrast": 1.05,
			"saturation": 1.08,
			"brightness": 1.0,
			"color_temperature": 0.06,
			"bloom_enabled": true,
			"bloom_intensity": 0.38,
			"bloom_threshold": 1.05,
			"ssao_radius": 0.95,
			"ssao_intensity": 1.35,
			"volumetric_fog_density": 0.008,
			"distance_fog_density": 0.0045,
		},
		"terrain_material": {
			"pbr_enabled": true,
			"micro_normal_strength": 0.32,
			"world_noise_strength": 0.075,
			"foliage_wind_strength": 0.045,
			"foliage_sss_strength": 0.42,
			"material_overrides": {},
		},
		"water": {
			"wave_amplitude": 0.055,
			"wave_speed": 1.15,
			"caustics_strength": 0.38,
			"foam_depth_fade": 0.65,
			"fresnel_strength": 0.58,
			"tint_shallow": "#4CBFA8",
			"tint_deep": "#1C5E8A",
			"roughness": 0.12,
		},
		"ecology": {
			"foliage_density": 0.55,
			"foliage_draw_distance": 28.0,
			"fireflies_night_only": true,
			"max_decals": 48,
		},
		"character_and_feel": {
			"fresnel_rim_enabled": true,
			"fresnel_rim_strength": 0.35,
			"fresnel_rim_color": "#FFE5B8",
			"hit_stop_ms": 48.0,
			"screen_shake_strength": 0.14,
			"squash_stretch_strength": 0.75,
			"secondary_motion_strength": 0.65,
			"camera_damping": 14.0,
			"dof_in_dialogue_enabled": true,
			"dof_blur_amount": 0.08,
		},
		"weather": {
			"enabled": true,
			"default_weather": "clear",
			"auto_cycle_enabled": true,
			"clear_duration_sec": 600,
			"rain_duration_sec": 240,
			"thunder_chance": 0.25,
			"clouds_enabled": true,
			"cloud_height": 68.0,
			"cloud_coverage": 0.48,
			"cloud_speed": 0.55,
			"stars_enabled": true,
			"star_density": 0.78,
			"moon_phases_enabled": true,
			"rain_intensity": 1.0,
			"wet_ground_enabled": true,
			"wet_ground_gloss": 0.82,
			"lightning_enabled": true,
		},
	}
