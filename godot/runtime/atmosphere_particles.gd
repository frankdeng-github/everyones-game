extends Node3D
class_name AtmosphereParticles

## GPU ambient atmosphere particles (sunlit cedar dust motes by day, warm glowing fireflies by night).
## Automatically follows anchor node and degrades cleanly in headless Dummy renderer.

var _anchor: Node3D = null
var _day_motes: GPUParticles3D = null
var _night_fireflies: GPUParticles3D = null
var _enabled: bool = true
var _fireflies_night_only: bool = true
var _daylight: float = 1.0
var _is_headless: bool = false


func _ready() -> void:
	_is_headless = DisplayServer.get_name().to_lower().contains("headless")
	_build_emitters()


func setup(anchor: Node3D, visual_env: Node = null) -> void:
	_anchor = anchor
	if visual_env != null:
		if visual_env.has_signal("profile_applied"):
			var cb := Callable(self, "apply_visual_profile")
			if not visual_env.is_connected("profile_applied", cb):
				visual_env.connect("profile_applied", cb)
		if visual_env.has_method("get_profile"):
			apply_visual_profile(visual_env.call("get_profile"))


func apply_visual_profile(profile: Dictionary) -> void:
	var eco: Dictionary = profile.get("ecology", {})
	var tier := str(profile.get("quality_tier", "medium")).to_lower()
	if eco.has("ambient_particles_enabled") and eco["ambient_particles_enabled"] != null:
		_enabled = bool(eco["ambient_particles_enabled"])
	else:
		_enabled = (tier != "low")
	_fireflies_night_only = bool(eco.get("fireflies_night_only", true))
	var scale_amt := 1.0 if tier == "medium" else (1.5 if tier == "high" else 0.0)
	if _day_motes != null:
		_day_motes.amount = maxi(8, int(round(36.0 * maxf(scale_amt, 0.25))))
	if _night_fireflies != null:
		_night_fireflies.amount = maxi(8, int(round(28.0 * maxf(scale_amt, 0.25))))
	_sync_emitting()


func update_daylight(daylight: float) -> void:
	_daylight = clampf(daylight, 0.05, 1.0)
	_sync_emitting()


func _process(_delta: float) -> void:
	if _anchor != null and is_instance_valid(_anchor):
		global_position = _anchor.global_position + Vector3(0.0, 2.2, 0.0)


func _sync_emitting() -> void:
	var active := _enabled and not _is_headless
	if _day_motes != null:
		_day_motes.emitting = active and _daylight >= 0.42
	if _night_fireflies != null:
		var night_ok := (not _fireflies_night_only) or (_daylight <= 0.58)
		_night_fireflies.emitting = active and night_ok


func _build_emitters() -> void:
	# Daytime sunlit golden dust motes
	_day_motes = GPUParticles3D.new()
	_day_motes.name = "SunlitDustMotes"
	_day_motes.amount = 36
	_day_motes.lifetime = 6.0
	_day_motes.preprocess = 1.5
	_day_motes.visibility_aabb = AABB(Vector3(-18, -6, -18), Vector3(36, 14, 36))
	var d_proc := ParticleProcessMaterial.new()
	d_proc.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
	d_proc.emission_box_extents = Vector3(14.0, 4.5, 14.0)
	d_proc.gravity = Vector3(0.18, -0.06, 0.12)
	d_proc.initial_velocity_min = 0.08
	d_proc.initial_velocity_max = 0.25
	d_proc.scale_min = 0.5
	d_proc.scale_max = 1.15
	d_proc.color = Color(1.0, 0.93, 0.72, 0.58)
	_day_motes.process_material = d_proc

	var d_mesh := BoxMesh.new()
	d_mesh.size = Vector3(0.055, 0.055, 0.055)
	var d_mat := StandardMaterial3D.new()
	d_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	d_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	d_mat.albedo_color = Color(1.0, 0.93, 0.72, 0.55)
	d_mesh.material = d_mat
	_day_motes.draw_pass_1 = d_mesh
	_day_motes.emitting = false
	add_child(_day_motes)

	# Nighttime warm glowing fireflies (feeds Phase 1 Emissive Bloom)
	_night_fireflies = GPUParticles3D.new()
	_night_fireflies.name = "CampFireflies"
	_night_fireflies.amount = 28
	_night_fireflies.lifetime = 5.2
	_night_fireflies.preprocess = 1.2
	_night_fireflies.visibility_aabb = AABB(Vector3(-18, -6, -18), Vector3(36, 14, 36))
	var f_proc := ParticleProcessMaterial.new()
	f_proc.emission_shape = ParticleProcessMaterial.EMISSION_SHAPE_BOX
	f_proc.emission_box_extents = Vector3(13.0, 3.2, 13.0)
	f_proc.gravity = Vector3(0.0, 0.05, 0.0)
	f_proc.initial_velocity_min = 0.15
	f_proc.initial_velocity_max = 0.45
	f_proc.turbulence_enabled = true
	f_proc.turbulence_noise_strength = 0.75
	f_proc.scale_min = 0.65
	f_proc.scale_max = 1.25
	f_proc.color = Color(1.0, 0.84, 0.34, 0.92)
	_night_fireflies.process_material = f_proc

	var f_mesh := BoxMesh.new()
	f_mesh.size = Vector3(0.075, 0.075, 0.075)
	var f_mat := StandardMaterial3D.new()
	f_mat.albedo_color = Color(1.0, 0.86, 0.38, 1.0)
	f_mat.emission_enabled = true
	f_mat.emission = Color(1.0, 0.78, 0.28)
	f_mat.emission_energy_multiplier = 2.4
	f_mesh.material = f_mat
	_night_fireflies.draw_pass_1 = f_mesh
	_night_fireflies.emitting = false
	add_child(_night_fireflies)
