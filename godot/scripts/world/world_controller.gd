extends Node3D
class_name WorldController

const CHUNK_SIZE: int = 16

@export var world_seed: int = 42
@export var map_preset: String = ""
@export var data_dir: String = "res://../data"
@export var manifest_path: String = "res://../assets/manifest.json"
@export var save_dir: String = "user://saves/default"
@export var use_storage: bool = true
@export var terrain_shader: Shader = preload("res://shaders/voxel_terrain.gdshader")
@export var water_shader: Shader = preload("res://shaders/voxel_water.gdshader")

const CompanionVisualScript = preload("res://scripts/companions/companion_visual.gd")
const EntityVisualScript = preload("res://scripts/entities/entity_visual.gd")
const DroppedItemVisualScript = preload("res://scripts/world/dropped_item_visual.gd")
const BlockBreakFxScript = preload("res://scripts/world/block_break_fx.gd")
const VisualEnvScript = preload("res://runtime/visual_environment_controller.gd")
const FoliageInstancerScript = preload("res://runtime/foliage_instancer.gd")
const AtmosphereParticlesScript = preload("res://runtime/atmosphere_particles.gd")
const SurfaceDecalPoolScript = preload("res://runtime/surface_decal_pool.gd")
const VoxelCloudLayerScript = preload("res://runtime/voxel_cloud_layer.gd")
const WeatherFxControllerScript = preload("res://runtime/weather_fx_controller.gd")
const ModelLoaderScript = preload("res://scripts/entities/entity_model_loader.gd")

var world_node: Node
var _audio_manager: Node
var _sun_light: DirectionalLight3D
var _world_env: WorldEnvironment
var _visual_env: Node
var _foliage_instancer: Node3D
var _atmosphere_particles: Node3D
var _decal_pool: Node3D
var _cloud_layer: Node3D
var _weather_fx: Node3D
var _beacon_lights: Dictionary = {} # Vector3i -> OmniLight3D
var _terrain_material: ShaderMaterial
var _water_material: ShaderMaterial
var _last_texture_layers: PackedStringArray = PackedStringArray()
var _last_block_images: Array[Image] = []
var _companions: Dictionary = {} # int -> CompanionVisual
var _entities: Dictionary = {} # int -> EntityVisual
var _dropped_items: Dictionary = {} # int -> DroppedItemVisual
var _falling_blocks: Dictionary = {} # int -> MeshInstance3D
var _break_fx: Node3D
var _entity_snapshots: Array = []
var _day_time_ticks: int = 1000
var _daylight_factor: float = 1.0

func _ready() -> void:
	_setup_world_node()
	_audio_manager = get_node_or_null("../AudioManager")
	_sun_light = get_node_or_null("../DirectionalLight3D") as DirectionalLight3D
	_world_env = get_node_or_null("../WorldEnvironment") as WorldEnvironment
	_setup_visual_env()
	_setup_material()
	_setup_ecology_layers()
	_break_fx = BlockBreakFxScript.new()
	_break_fx.name = "BlockBreakFx"
	add_child(_break_fx)
	if world_node != null and world_node.has_method("set_chunk_material") and _terrain_material != null:
		world_node.set_chunk_material(_terrain_material)
	if world_node != null and world_node.has_method("set_water_material") and _water_material != null:
		world_node.set_water_material(_water_material)
	call_deferred("_sync_initial_snapshot")

func _setup_visual_env() -> void:
	var host := get_parent()
	_visual_env = get_node_or_null("VisualEnvironmentController")
	if _visual_env == null and host != null:
		_visual_env = host.get_node_or_null("VisualEnvironmentController")
	if _visual_env == null:
		_visual_env = VisualEnvScript.new()
		_visual_env.name = "VisualEnvironmentController"
		add_child(_visual_env)
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	_visual_env.setup(_world_env, _sun_light, _terrain_material, _water_material, env_proj, world_node, host)
	if _visual_env.has_signal("profile_applied"):
		_visual_env.connect("profile_applied", Callable(self, "_on_visual_profile_applied"))
	if _visual_env.has_method("get_profile"):
		ModelLoaderScript.apply_visual_profile(_visual_env.call("get_profile"))

func _on_visual_profile_applied(profile: Dictionary) -> void:
	ModelLoaderScript.apply_visual_profile(profile)
	var bypass := bool(_visual_env.call("is_bypass_polish")) if (_visual_env != null and _visual_env.has_method("is_bypass_polish")) else false
	if _cloud_layer != null and _cloud_layer.has_method("set_bypass_polish"):
		_cloud_layer.call("set_bypass_polish", bypass)
	if _weather_fx != null and _weather_fx.has_method("set_bypass_polish"):
		_weather_fx.call("set_bypass_polish", bypass)

func _setup_ecology_layers() -> void:
	var host := get_parent()
	if host == null:
		return
	var anchor := host.get_node_or_null("PlayerRig") as Node3D
	if _foliage_instancer == null:
		_foliage_instancer = FoliageInstancerScript.new()
		_foliage_instancer.name = "FoliageInstancer"
		add_child(_foliage_instancer)
		_foliage_instancer.setup(world_node, anchor, _visual_env)
	if _atmosphere_particles == null:
		_atmosphere_particles = AtmosphereParticlesScript.new()
		_atmosphere_particles.name = "AtmosphereParticles"
		add_child(_atmosphere_particles)
		_atmosphere_particles.setup(anchor, _visual_env)
	if _decal_pool == null:
		_decal_pool = SurfaceDecalPoolScript.new()
		_decal_pool.name = "SurfaceDecalPool"
		add_child(_decal_pool)
		_decal_pool.setup(_visual_env)
	if _cloud_layer == null:
		_cloud_layer = VoxelCloudLayerScript.new()
		_cloud_layer.name = "VoxelCloudLayer"
		add_child(_cloud_layer)
		_cloud_layer.setup(anchor, _visual_env)
	if _weather_fx == null:
		_weather_fx = WeatherFxControllerScript.new()
		_weather_fx.name = "WeatherFxController"
		add_child(_weather_fx)
		_weather_fx.setup(world_node, anchor, _visual_env, _audio_manager)

func get_visual_env() -> Node:
	return _visual_env

func get_decal_pool() -> Node3D:
	return _decal_pool

func get_foliage_instancer() -> Node3D:
	return _foliage_instancer

func get_cloud_layer() -> Node3D:
	return _cloud_layer

func get_weather_fx() -> Node3D:
	return _weather_fx

func _setup_material() -> void:
	_terrain_material = ShaderMaterial.new()
	_terrain_material.shader = terrain_shader
	_water_material = ShaderMaterial.new()
	_water_material.shader = water_shader
	var tex_array := _build_texture_array()
	if tex_array != null:
		_terrain_material.set_shader_parameter("block_textures", tex_array)
		_water_material.set_shader_parameter("block_textures", tex_array)
	if _visual_env != null:
		_visual_env.set_materials(_terrain_material, _water_material)
		_visual_env.rebuild_terrain_support_textures(_last_texture_layers, _last_block_images)
		_visual_env.apply_current_profile()

func _build_texture_array() -> Texture2DArray:
	var images: Array[Image] = []
	var layer_paths: Array[String] = []

	var layer_names: PackedStringArray = PackedStringArray()
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	if world_node != null and world_node.has_method("get_texture_layers"):
		var layers: PackedStringArray = world_node.get_texture_layers()
		for l in layers:
			layer_names.append(l)
			var chosen := "res://../assets/textures/blocks/" + l + ".png"
			if not env_proj.is_empty():
				var proj_tex := env_proj.path_join("assets/textures/blocks/" + l + ".png")
				if FileAccess.file_exists(proj_tex):
					chosen = proj_tex
			layer_paths.append(chosen)
	elif FileAccess.file_exists(manifest_path):
		var f := FileAccess.open(manifest_path, FileAccess.READ)
		if f != null:
			var parsed = JSON.parse_string(f.get_as_text())
			if typeof(parsed) == TYPE_DICTIONARY and parsed.has("textures"):
				for entry in parsed["textures"]:
					if typeof(entry) == TYPE_DICTIONARY and entry.has("path"):
						layer_names.append(str(entry.get("name", "")))
						var rel_p := str(entry["path"])
						var chosen := "res://../" + rel_p
						if not env_proj.is_empty():
							var proj_p := env_proj.path_join(rel_p)
							if FileAccess.file_exists(proj_p):
								chosen = proj_p
						layer_paths.append(chosen)

	for p in layer_paths:
		var img: Image = null
		if FileAccess.file_exists(p):
			img = Image.load_from_file(ProjectSettings.globalize_path(p))
		if img == null:
			img = Image.create(16, 16, false, Image.FORMAT_RGBA8)
			img.fill(Color(0.8, 0.2, 0.8, 1.0))
		if img.get_format() != Image.FORMAT_RGBA8:
			img.convert(Image.FORMAT_RGBA8)
		if img.get_width() != 16 or img.get_height() != 16:
			img.resize(16, 16, Image.INTERPOLATE_NEAREST)
		images.append(img)

	if images.is_empty():
		var fallback := Image.create(16, 16, false, Image.FORMAT_RGBA8)
		fallback.fill(Color(0.5, 0.5, 0.5, 1.0))
		images.append(fallback)

	_last_texture_layers = layer_names
	_last_block_images = images

	var tex_array := Texture2DArray.new()
	var err := tex_array.create_from_images(images)
	if err != OK:
		# Graceful fallback in --headless Dummy renderer
		return null
	return tex_array

func _resolve_active_preset() -> String:
	var env_preset := OS.get_environment("EVERYONES_GAME_MAP_PRESET").strip_edges()
	if not env_preset.is_empty():
		return env_preset
	if not map_preset.strip_edges().is_empty():
		return map_preset.strip_edges()
	var wb_path := data_dir.path_join("workbench.json")
	if FileAccess.file_exists(wb_path):
		var f := FileAccess.open(wb_path, FileAccess.READ)
		if f != null:
			var parsed = JSON.parse_string(f.get_as_text())
			if typeof(parsed) == TYPE_DICTIONARY:
				var active := str(parsed.get("active_map", "")).strip_edges()
				if not active.is_empty():
					return active
	return "sunlit_grove"

func _delete_dir_recursive(dir_path: String) -> void:
	var dir := DirAccess.open(dir_path)
	if dir == null:
		return
	dir.list_dir_begin()
	var fname := dir.get_next()
	while fname != "":
		if fname != "." and fname != "..":
			var full := dir_path.path_join(fname)
			if dir.current_is_dir():
				_delete_dir_recursive(full)
			else:
				dir.remove(fname)
		fname = dir.get_next()
	dir.list_dir_end()
	DirAccess.remove_absolute(dir_path)

func _setup_world_node() -> void:
	world_node = get_node_or_null("../OurWorld")
	if world_node == null:
		return
	if world_node.has_signal("snapshot_updated"):
		world_node.connect("snapshot_updated", Callable(self, "_on_snapshot_updated"))
	if world_node.has_signal("sim_error"):
		world_node.connect("sim_error", Callable(self, "_on_sim_error"))
	if world_node.has_signal("project_reloaded"):
		world_node.connect("project_reloaded", Callable(self, "_on_project_reloaded"))

	var active_preset := _resolve_active_preset()
	var env_project := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	var env_save := OS.get_environment("EVERYONES_GAME_SAVE_DIR").strip_edges()
	var has_custom_save := not env_save.is_empty() or (not save_dir.is_empty() and save_dir != "user://saves/default")
	var target_save := env_save if not env_save.is_empty() else (save_dir if has_custom_save else ("user://saves/project_" + env_project.get_file() + "_" + active_preset if not env_project.is_empty() else "user://saves/" + active_preset))
	var is_default_headless := DisplayServer.get_name() == "headless" and not has_custom_save
	var abs_save := ""
	if use_storage and not target_save.is_empty() and not is_default_headless:
		abs_save = ProjectSettings.globalize_path(target_save)
		if OS.get_environment("EVERYONES_GAME_RESET_SAVE") == "1":
			_delete_dir_recursive(abs_save)
		DirAccess.make_dir_recursive_absolute(abs_save)

	if not env_project.is_empty() and world_node.has_method("init_project_with_preset"):
		world_node.init_project_with_preset(ProjectSettings.globalize_path(data_dir), env_project, active_preset, abs_save)
	elif not env_project.is_empty() and world_node.has_method("init_project"):
		world_node.init_project(ProjectSettings.globalize_path(data_dir), env_project, abs_save)
	elif world_node.has_method("init_world_with_preset"):
		world_node.init_world_with_preset(ProjectSettings.globalize_path(data_dir), active_preset, abs_save)
	elif not abs_save.is_empty() and world_node.has_method("init_world_with_storage"):
		world_node.init_world_with_storage(ProjectSettings.globalize_path(data_dir), world_seed, abs_save)
	elif world_node.has_method("init_world"):
		world_node.init_world(ProjectSettings.globalize_path(data_dir), world_seed)

func _sync_initial_snapshot() -> void:
	if world_node != null and world_node.has_method("get_snapshot_json"):
		_on_snapshot_updated(world_node.get_snapshot_json())

func _on_snapshot_updated(snapshot_json: String) -> void:
	var parsed = JSON.parse_string(snapshot_json)
	if typeof(parsed) != TYPE_DICTIONARY:
		return
	if parsed.has("companions") and typeof(parsed["companions"]) == TYPE_ARRAY:
		var active_ids: Dictionary = {}
		for c in parsed["companions"]:
			if typeof(c) != TYPE_DICTIONARY:
				continue
			var cid := int(c.get("id", 0))
			active_ids[cid] = true
			var pos := Vector3(float(c.get("x", 0.0)), float(c.get("y", 0.0)), float(c.get("z", 0.0)))
			var mode := str(c.get("state", c.get("mode", "idle")))
			var vis: Node3D
			if _companions.has(cid):
				vis = _companions[cid]
			else:
				vis = CompanionVisualScript.new()
				vis.name = "CompanionVisual_%d" % cid
				add_child(vis)
				_companions[cid] = vis
			if vis.has_method("apply_visual"):
				vis.apply_visual(str(parsed.get("companion_visual_type", "sprite_2d")), str(parsed.get("companion_model", "companion")))
			vis.apply_state(pos, mode)
		for existing_id in _companions.keys():
			if not active_ids.has(existing_id):
				_companions[existing_id].queue_free()
				_companions.erase(existing_id)

	if parsed.has("entities") and typeof(parsed["entities"]) == TYPE_ARRAY:
		_entity_snapshots = parsed["entities"]
		var active_entity_ids: Dictionary = {}
		for e in _entity_snapshots:
			if typeof(e) != TYPE_DICTIONARY:
				continue
			if str(e.get("category", "")) == "player":
				continue
			var eid := int(e.get("id", 0))
			active_entity_ids[eid] = true
			var evis: Node3D
			if _entities.has(eid):
				evis = _entities[eid]
			else:
				evis = EntityVisualScript.new()
				evis.name = "EntityVisual_%d" % eid
				add_child(evis)
				_entities[eid] = evis
			evis.apply_snapshot(e)
		for existing_eid in _entities.keys():
			if not active_entity_ids.has(existing_eid):
				_entities[existing_eid].queue_free()
				_entities.erase(existing_eid)

	if parsed.has("beacons") and typeof(parsed["beacons"]) == TYPE_ARRAY:
		var active_keys: Dictionary = {}
		for b in parsed["beacons"]:
			if typeof(b) == TYPE_DICTIONARY:
				var bp := Vector3i(int(b.get("x", 0)), int(b.get("y", 0)), int(b.get("z", 0)))
				active_keys[bp] = true
				if not _beacon_lights.has(bp):
					var light := OmniLight3D.new()
					light.light_color = Color(1.0, 0.72, 0.32)
					light.light_energy = 2.4
					light.omni_range = 10.0
					light.position = Vector3(bp.x + 0.5, bp.y + 0.8, bp.z + 0.5)
					add_child(light)
					_beacon_lights[bp] = light
		for existing_key in _beacon_lights.keys():
			if not active_keys.has(existing_key):
				_beacon_lights[existing_key].queue_free()
				_beacon_lights.erase(existing_key)

	if _break_fx != null and _break_fx.has_method("set_mining_state"):
		var mining_data = parsed.get("mining", null)
		if typeof(mining_data) == TYPE_DICTIONARY and bool(mining_data.get("active", false)):
			var mp := Vector3i(int(mining_data.get("x", 0)), int(mining_data.get("y", 0)), int(mining_data.get("z", 0)))
			_break_fx.set_mining_state(true, mp, int(mining_data.get("stage", 0)))
		else:
			_break_fx.set_mining_state(false, Vector3i.ZERO, -1)

	if parsed.has("recent_break_events") and typeof(parsed["recent_break_events"]) == TYPE_ARRAY:
		for bev in parsed["recent_break_events"]:
			if typeof(bev) != TYPE_DICTIONARY:
				continue
			var bp := Vector3i(int(bev.get("x", 0)), int(bev.get("y", 0)), int(bev.get("z", 0)))
			var bkey := str(bev.get("block_key", "stone"))
			if _break_fx != null and _break_fx.has_method("emit_break_burst"):
				_break_fx.emit_break_burst(bp, bkey)
			var bcenter := Vector3(float(bp.x) + 0.5, float(bp.y) + 0.5, float(bp.z) + 0.5)
			if _foliage_instancer != null and _foliage_instancer.has_method("mark_dirty"):
				_foliage_instancer.mark_dirty()
			if _decal_pool != null and _decal_pool.has_method("spawn_impact_mark"):
				_decal_pool.spawn_impact_mark(Vector3(float(bp.x) + 0.5, float(bp.y), float(bp.z) + 0.5), 0.72)
			if _audio_manager != null and _audio_manager.has_method("play_block_sfx_3d"):
				_audio_manager.play_block_sfx_3d(bkey, "break", bcenter)
			elif _audio_manager != null and _audio_manager.has_method("play_sfx_3d"):
				_audio_manager.play_sfx_3d("block_break", bcenter)

	if parsed.has("dropped_items") and typeof(parsed["dropped_items"]) == TYPE_ARRAY:
		var active_drop_ids: Dictionary = {}
		for d in parsed["dropped_items"]:
			if typeof(d) != TYPE_DICTIONARY:
				continue
			var did := int(d.get("id", 0))
			active_drop_ids[did] = true
			var dvis: Node3D
			if _dropped_items.has(did):
				dvis = _dropped_items[did]
			else:
				dvis = DroppedItemVisualScript.new()
				dvis.name = "DroppedItem_%d" % did
				add_child(dvis)
				_dropped_items[did] = dvis
			dvis.apply_snapshot(d)
		for existing_did in _dropped_items.keys():
			if not active_drop_ids.has(existing_did):
				_dropped_items[existing_did].queue_free()
				_dropped_items.erase(existing_did)

	if parsed.has("recent_combat_events") and typeof(parsed["recent_combat_events"]) == TYPE_ARRAY:
		for cev in parsed["recent_combat_events"]:
			if typeof(cev) != TYPE_DICTIONARY:
				continue
			if str(cev.get("kind", "")) == "player_crit_entity":
				var tp = cev.get("target_pos", [])
				if typeof(tp) == TYPE_ARRAY and tp.size() >= 3:
					var cpos := Vector3(float(tp[0]), float(tp[1]), float(tp[2]))
					if _break_fx != null and _break_fx.has_method("emit_crit_burst"):
						_break_fx.emit_crit_burst(cpos)
					if _decal_pool != null and _decal_pool.has_method("spawn_impact_mark"):
						_decal_pool.spawn_impact_mark(cpos, 0.92)
					var player_node := get_node_or_null("../PlayerRig")
					if player_node != null and player_node.has_method("trigger_hit_stop"):
						player_node.trigger_hit_stop(1.0)
					if _audio_manager != null and _audio_manager.has_method("play_sfx_3d"):
						_audio_manager.play_sfx_3d("combat_hit", cpos, 1.5)

	if int(parsed.get("recent_pickup_count", 0)) > 0:
		if _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.play_sfx("ui_click", -2.0)

	if parsed.has("day_time_ticks") or parsed.has("daylight_factor"):
		_apply_day_night(
			int(parsed.get("day_time_ticks", _day_time_ticks)),
			float(parsed.get("daylight_factor", _daylight_factor))
		)
	if parsed.has("weather") or parsed.has("rain_strength"):
		var wname := str(parsed.get("weather", "clear"))
		var rstr := float(parsed.get("rain_strength", 0.0))
		var tstr := float(parsed.get("thunder_strength", 0.0))
		var lflash := float(parsed.get("lightning_flash", 0.0))
		var lpos: Variant = parsed.get("lightning_pos", null)
		var mphase := int(parsed.get("moon_phase", 0))
		if _visual_env != null and _visual_env.has_method("update_weather"):
			_visual_env.call("update_weather", wname, rstr, tstr, lflash, mphase)
		if _cloud_layer != null and _cloud_layer.has_method("update_state"):
			_cloud_layer.call("update_state", _day_time_ticks, _daylight_factor, rstr, tstr, lflash)
		if _weather_fx != null and _weather_fx.has_method("update_weather"):
			_weather_fx.call("update_weather", rstr, tstr, lflash, lpos)
	if _audio_manager != null and _audio_manager.has_method("update_world_music_state"):
		var combat_arr: Array = parsed.get("recent_combat_events", []) if typeof(parsed.get("recent_combat_events", null)) == TYPE_ARRAY else []
		var in_combat := false
		for cev2 in combat_arr:
			if typeof(cev2) == TYPE_DICTIONARY and str(cev2.get("kind", "")) in ["entity_hit_player", "player_crit_entity", "player_hit_entity"]:
				in_combat = true
				break
		_audio_manager.update_world_music_state(_daylight_factor, in_combat)

	if parsed.has("falling_blocks") and typeof(parsed["falling_blocks"]) == TYPE_ARRAY:
		_sync_falling_blocks(parsed["falling_blocks"])

func _apply_day_night(day_ticks: int, daylight: float) -> void:
	_day_time_ticks = day_ticks
	_daylight_factor = clampf(daylight, 0.05, 1.0)
	if _foliage_instancer != null and _foliage_instancer.has_method("update_daylight"):
		_foliage_instancer.update_daylight(_daylight_factor)
	if _atmosphere_particles != null and _atmosphere_particles.has_method("update_daylight"):
		_atmosphere_particles.update_daylight(_daylight_factor)
	if _visual_env != null and _visual_env.has_method("update_day_night"):
		_visual_env.update_day_night(_day_time_ticks, _daylight_factor)
		return
	if _terrain_material != null:
		_terrain_material.set_shader_parameter("daylight_factor", _daylight_factor)
	if _water_material != null:
		_water_material.set_shader_parameter("daylight_factor", _daylight_factor)

	var day_frac := fmod(float(day_ticks), 24000.0) / 24000.0
	var sun_angle := day_frac * TAU
	var t_day := clampf((_daylight_factor - 0.16) / 0.84, 0.0, 1.0)
	var dusk := clampf(1.0 - absf(day_frac - 0.5) * 10.0, 0.0, 1.0) + clampf(1.0 - minf(day_frac, 1.0 - day_frac) * 10.0, 0.0, 1.0)
	dusk = clampf(dusk, 0.0, 1.0)

	if _sun_light != null:
		var pitch := -sin(sun_angle) * deg_to_rad(75.0) - deg_to_rad(12.0)
		if day_frac >= 0.5:
			pitch = -sin((day_frac - 0.5) * TAU) * deg_to_rad(55.0) - deg_to_rad(18.0)
		_sun_light.rotation = Vector3(pitch, deg_to_rad(28.0), 0.0)
		var base_col := Color(0.56, 0.68, 0.92).lerp(Color(1.0, 0.96, 0.88), t_day)
		_sun_light.light_color = base_col.lerp(Color(1.0, 0.62, 0.36), dusk * 0.65)
		_sun_light.light_energy = lerpf(0.28, 1.15, t_day)

	if _world_env != null and _world_env.environment != null:
		var env := _world_env.environment
		var top_col := Color(0.03, 0.05, 0.12).lerp(Color(0.28, 0.56, 0.88), t_day)
		var hor_col := Color(0.08, 0.11, 0.20).lerp(Color(0.72, 0.84, 0.96), t_day).lerp(Color(0.95, 0.54, 0.34), dusk * 0.65)
		if env.sky != null and env.sky.sky_material is ProceduralSkyMaterial:
			var psky := env.sky.sky_material as ProceduralSkyMaterial
			psky.sky_top_color = top_col
			psky.sky_horizon_color = hor_col
		env.fog_light_color = hor_col

func _sync_falling_blocks(entries: Array) -> void:
	var active_ids: Dictionary = {}
	for fb in entries:
		if typeof(fb) != TYPE_DICTIONARY:
			continue
		var fid := int(fb.get("id", 0))
		active_ids[fid] = true
		var mesh_node: MeshInstance3D
		if _falling_blocks.has(fid):
			mesh_node = _falling_blocks[fid]
		else:
			mesh_node = MeshInstance3D.new()
			mesh_node.name = "FallingBlock_%d" % fid
			var box := BoxMesh.new()
			box.size = Vector3(0.99, 0.99, 0.99)
			var mat := StandardMaterial3D.new()
			mat.texture_filter = BaseMaterial3D.TEXTURE_FILTER_NEAREST
			var tex := UiCatalog.get_item_texture(str(fb.get("block_key", "sand")))
			if tex != null:
				mat.albedo_texture = tex
			else:
				mat.albedo_color = Color(0.86, 0.78, 0.54)
			box.material = mat
			mesh_node.mesh = box
			add_child(mesh_node)
			_falling_blocks[fid] = mesh_node
		mesh_node.position = Vector3(
			float(fb.get("x", 0.0)),
			float(fb.get("y", 0.0)) + 0.5,
			float(fb.get("z", 0.0))
		)
	for existing_fid in _falling_blocks.keys():
		if not active_ids.has(existing_fid):
			_falling_blocks[existing_fid].queue_free()
			_falling_blocks.erase(existing_fid)

func _on_sim_error(message: String) -> void:
	push_warning("[OurWorldSim] " + message)

func _on_project_reloaded(_layers: PackedStringArray = PackedStringArray()) -> void:
	if _terrain_material == null:
		return
	if _visual_env != null and _visual_env.has_method("load_profile_from_sources"):
		_visual_env.load_profile_from_sources(world_node)
	var tex_array := _build_texture_array()
	if tex_array != null:
		_terrain_material.set_shader_parameter("block_textures", tex_array)
		if _water_material != null:
			_water_material.set_shader_parameter("block_textures", tex_array)
	if _visual_env != null:
		_visual_env.rebuild_terrain_support_textures(_last_texture_layers, _last_block_images)
		_visual_env.apply_current_profile()

func get_translucent_chunk_count() -> int:
	if world_node != null and world_node.has_method("get_translucent_chunk_count"):
		return world_node.get_translucent_chunk_count()
	return 0

func get_chunk_count() -> int:
	if world_node != null and world_node.has_method("get_chunk_count"):
		return world_node.get_chunk_count()
	return 0

func get_total_vertices() -> int:
	if world_node != null and world_node.has_method("get_total_vertices"):
		return world_node.get_total_vertices()
	return 0

func get_beacon_light_count() -> int:
	return _beacon_lights.size()

func get_dropped_item_count() -> int:
	return _dropped_items.size()

func get_daylight_factor() -> float:
	return _daylight_factor

func get_falling_block_count() -> int:
	return _falling_blocks.size()

func emit_mining_chips(voxel_pos: Vector3i, block_key: String) -> void:
	if _break_fx != null and _break_fx.has_method("emit_mine_chips"):
		_break_fx.emit_mine_chips(voxel_pos, block_key)
