extends Node3D
class_name WeatherFxController

## GPU rainfall streaks, roof-occluded ground rain splashes, and thunderstorm lightning bolts.
## Queries already-loaded client chunks (read-only) so caves and roofed cabins stay dry.

var _world_bridge: Node = null
var _anchor: Node3D = null
var _audio_manager: Node = null
var _rain_particles: GPUParticles3D = null
var _rain_proc: ParticleProcessMaterial = null
var _splash_particles: GPUParticles3D = null
var _lightning_mesh_node: MeshInstance3D = null

var _enabled: bool = true
var _rain_intensity_cfg: float = 1.0
var _lightning_enabled: bool = true
var _cloud_height: float = 68.0
var _rain_strength: float = 0.0
var _thunder_strength: float = 0.0
var _is_sheltered: bool = false
var _shelter_timer: float = 0.0
var _splash_timer: float = 0.0
var _lightning_timer: float = 0.0
var _last_lightning_flash: float = 0.0
var _is_headless: bool = false
var _bypass: bool = false
var _rng := RandomNumberGenerator.new()


func _ready() -> void:
	_is_headless = DisplayServer.get_name().to_lower().contains("headless")
	_rng.seed = 20261231
	_build_fx_nodes()


func setup(world_bridge: Node, anchor: Node3D, visual_env: Node = null, audio_manager: Node = null) -> void:
	_world_bridge = world_bridge
	_anchor = anchor
	_audio_manager = audio_manager
	if visual_env != null:
		if visual_env.has_signal("profile_applied"):
			var cb := Callable(self, "apply_visual_profile")
			if not visual_env.is_connected("profile_applied", cb):
				visual_env.connect("profile_applied", cb)
		if visual_env.has_method("get_profile"):
			apply_visual_profile(visual_env.call("get_profile"))


func apply_visual_profile(profile: Dictionary) -> void:
	var wcfg: Dictionary = profile.get("weather", {})
	var tier := str(profile.get("quality_tier", "medium")).to_lower()
	_enabled = bool(wcfg.get("enabled", true))
	_rain_intensity_cfg = clampf(float(wcfg.get("rain_intensity", 1.0)), 0.0, 2.0)
	_lightning_enabled = bool(wcfg.get("lightning_enabled", true))
	_cloud_height = clampf(float(wcfg.get("cloud_height", 68.0)), 24.0, 256.0)
	if _rain_particles != null:
		var tier_mult := 0.55 if tier == "low" else (1.0 if tier == "medium" else 1.45)
		_rain_particles.amount = clampi(int(round(420.0 * maxf(_rain_intensity_cfg, 0.2) * tier_mult)), 64, 1100)
	_sync_emitters()


func set_bypass_polish(bypass: bool) -> void:
	_bypass = bypass
	_sync_emitters()


func update_weather(rain_strength: float, thunder_strength: float, lightning_flash: float, lightning_pos: Variant) -> void:
	_rain_strength = clampf(rain_strength, 0.0, 1.0)
	_thunder_strength = clampf(thunder_strength, 0.0, 1.0)
	_sync_emitters()

	if _audio_manager != null and _audio_manager.has_method("set_weather_audio"):
		_audio_manager.call("set_weather_audio", _rain_strength if (_enabled and not _bypass) else 0.0, _is_sheltered)

	if _lightning_enabled and _enabled and not _bypass and lightning_flash >= 0.75 and _last_lightning_flash < 0.75:
		var target := Vector3.ZERO
		if typeof(lightning_pos) == TYPE_ARRAY and (lightning_pos as Array).size() >= 3:
			var arr := lightning_pos as Array
			target = Vector3(float(arr[0]), float(arr[1]), float(arr[2]))
		elif _anchor != null and is_instance_valid(_anchor):
			var ang := _rng.randf() * TAU
			target = _anchor.global_position + Vector3(cos(ang) * 32.0, 0.0, sin(ang) * 32.0)
		_trigger_lightning_bolt(target)
	_last_lightning_flash = lightning_flash


func is_player_sheltered() -> bool:
	return _is_sheltered


func _process(delta: float) -> void:
	if _lightning_timer > 0.0:
		_lightning_timer -= delta
		if _lightning_timer <= 0.0 and _lightning_mesh_node != null:
			_lightning_mesh_node.visible = false

	if _is_headless or not _enabled or _bypass:
		return

	if _anchor != null and is_instance_valid(_anchor):
		var ap := _anchor.global_position
		if _rain_particles != null:
			_rain_particles.global_position = ap + Vector3(0.0, 13.5, 0.0)
		_shelter_timer -= delta
		if _shelter_timer <= 0.0:
			_shelter_timer = 0.18
			_refresh_shelter_state(ap)

		if _rain_strength > 0.08 and _rain_intensity_cfg > 0.05 and _splash_particles != null:
			_splash_timer -= delta
			if _splash_timer <= 0.0:
				_splash_timer = 0.055
				_emit_ground_splashes(ap)


func _refresh_shelter_state(ap: Vector3) -> void:
	var was_sheltered := _is_sheltered
	_is_sheltered = false
	if _world_bridge != null and _world_bridge.has_method("get_loaded_column_top_y"):
		var top_y := int(_world_bridge.call("get_loaded_column_top_y", int(floor(ap.x)), int(floor(ap.z))))
		_is_sheltered = (top_y > -9000 and float(top_y) >= ap.y + 1.8)
	if was_sheltered != _is_sheltered:
		_sync_emitters()
		if _audio_manager != null and _audio_manager.has_method("set_weather_audio"):
			_audio_manager.call("set_weather_audio", _rain_strength if (_enabled and not _bypass) else 0.0, _is_sheltered)


func _emit_ground_splashes(ap: Vector3) -> void:
	if _world_bridge == null or not _world_bridge.has_method("get_loaded_column_top_y"):
		return
	var bursts := clampi(int(round(6.0 * _rain_strength * _rain_intensity_cfg)), 1, 14)
	for _i in range(bursts):
		var rx := int(floor(ap.x + _rng.randf_range(-13.0, 13.0)))
		var rz := int(floor(ap.z + _rng.randf_range(-13.0, 13.0)))
		var top_y := int(_world_bridge.call("get_loaded_column_top_y", rx, rz))
		if top_y <= -9000 or absf(float(top_y) - ap.y) > 12.0:
			continue
		var xf := Transform3D(Basis.IDENTITY, Vector3(float(rx) + _rng.randf(), float(top_y) + 1.04, float(rz) + _rng.randf()))
		_splash_particles.emit_particle(xf, Vector3(0.0, 1.35, 0.0), Color(0.84, 0.92, 1.0, 0.65), Color.WHITE, GPUParticles3D.EMIT_FLAG_POSITION | GPUParticles3D.EMIT_FLAG_VELOCITY)


func _sync_emitters() -> void:
	if _rain_particles == null:
		return
	var active := _enabled and not _bypass and not _is_headless and _rain_strength > 0.04 and _rain_intensity_cfg > 0.02
	_rain_particles.emitting = active
	if active:
		var ratio := clampf(_rain_strength * (0.45 if _is_sheltered else 1.0), 0.08, 1.0)
		_rain_particles.amount_ratio = ratio
		if _rain_proc != null:
			# Wind slant increases naturally in thunderstorms; when sheltered push ring outward slightly.
			_rain_proc.gravity = Vector3(-1.4 - _thunder_strength * 2.8, -24.0 - _thunder_strength * 4.5, 0.8 + _thunder_strength * 1.4)
			_rain_proc.emission_box_extents = Vector3(17.5, 2.5, 17.5) if _is_sheltered else Vector3(15.0, 2.5, 15.0)


func _trigger_lightning_bolt(target: Vector3) -> void:
	if _is_headless or _lightning_mesh_node == null:
		return
	var ground_y := target.y
	if _world_bridge != null and _world_bridge.has_method("get_loaded_column_top_y"):
		var ty := int(_world_bridge.call("get_loaded_column_top_y", int(floor(target.x)), int(floor(target.z))))
		if ty > -9000:
			ground_y = float(ty + 1)
	var top_y := maxf(_cloud_height, ground_y + 38.0)
	var st := SurfaceTool.new()
	st.begin(Mesh.PRIMITIVE_TRIANGLES)
	var segs := 10
	var cur := Vector3(target.x, top_y, target.z)
	var half_w := 0.28
	for s in range(segs):
		var t_next := float(s + 1) / float(segs)
		var jitter := (1.0 - t_next) * 2.6
		var nxt := Vector3(
			target.x + _rng.randf_range(-jitter, jitter),
			lerpf(top_y, ground_y, t_next),
			target.z + _rng.randf_range(-jitter, jitter)
		)
		# Crossed billboards so bolt reads crisply from every camera angle.
		for axis in [Vector3(half_w, 0.0, 0.0), Vector3(0.0, 0.0, half_w)]:
			st.add_vertex(cur - axis)
			st.add_vertex(cur + axis)
			st.add_vertex(nxt + axis)
			st.add_vertex(cur - axis)
			st.add_vertex(nxt + axis)
			st.add_vertex(nxt - axis)
		cur = nxt
	_lightning_mesh_node.mesh = st.commit()
	_lightning_mesh_node.visible = true
	_lightning_timer = 0.24
	if _audio_manager != null and _audio_manager.has_method("play_thunder"):
		_audio_manager.call("play_thunder")


func _build_fx_nodes() -> void:
	# 1. Rainfall streak particles
	_rain_particles = GPUParticles3D.new()
	_rain_particles.name = "RainStreaks"
	_rain_particles.amount = 420
	_rain_particles.lifetime = 0.92
	_rain_particles.preprocess = 0.4
	_rain_particles.visibility_aabb = AABB(Vector3(-24, -26, -24), Vector3(48, 32, 48))

	_rain_proc = ParticleProcessMaterial.new()
	_rain_proc.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
	_rain_proc.emission_box_extents = Vector3(15.0, 2.5, 15.0)
	_rain_proc.gravity = Vector3(-1.4, -24.0, 0.8)
	_rain_proc.initial_velocity_min = 0.2
	_rain_proc.initial_velocity_max = 0.8
	_rain_proc.color = Color(0.76, 0.86, 0.98, 0.56)
	_rain_particles.process_material = _rain_proc

	var streak_mesh := BoxMesh.new()
	streak_mesh.size = Vector3(0.024, 0.88, 0.024)
	var streak_mat := StandardMaterial3D.new()
	streak_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	streak_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	streak_mat.albedo_color = Color(0.78, 0.88, 1.0, 0.52)
	streak_mesh.material = streak_mat
	_rain_particles.draw_pass_1 = streak_mesh
	_rain_particles.emitting = false
	add_child(_rain_particles)

	# 2. Ground splash burst particles (emitted explicitly at sky-exposed voxel tops)
	_splash_particles = GPUParticles3D.new()
	_splash_particles.name = "RainGroundSplashes"
	_splash_particles.amount = 140
	_splash_particles.lifetime = 0.26
	_splash_particles.emitting = false
	_splash_particles.visibility_aabb = AABB(Vector3(-24, -16, -24), Vector3(48, 32, 48))

	var sp_proc := ParticleProcessMaterial.new()
	sp_proc.gravity = Vector3(0.0, -9.5, 0.0)
	sp_proc.spread = 48.0
	sp_proc.scale_min = 0.5
	sp_proc.scale_max = 1.1
	sp_proc.color = Color(0.86, 0.93, 1.0, 0.65)
	_splash_particles.process_material = sp_proc

	var sp_mesh := BoxMesh.new()
	sp_mesh.size = Vector3(0.06, 0.06, 0.06)
	var sp_mat := StandardMaterial3D.new()
	sp_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	sp_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	sp_mat.albedo_color = Color(0.86, 0.94, 1.0, 0.62)
	sp_mesh.material = sp_mat
	_splash_particles.draw_pass_1 = sp_mesh
	add_child(_splash_particles)

	# 3. Thunderstorm emissive lightning bolt node
	_lightning_mesh_node = MeshInstance3D.new()
	_lightning_mesh_node.name = "LightningBolt"
	var lmat := StandardMaterial3D.new()
	lmat.albedo_color = Color(0.92, 0.96, 1.0, 1.0)
	lmat.emission_enabled = true
	lmat.emission = Color(0.82, 0.90, 1.0)
	lmat.emission_energy_multiplier = 4.2
	lmat.cull_mode = BaseMaterial3D.CULL_DISABLED
	_lightning_mesh_node.material_override = lmat
	_lightning_mesh_node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_lightning_mesh_node.visible = false
	add_child(_lightning_mesh_node)
