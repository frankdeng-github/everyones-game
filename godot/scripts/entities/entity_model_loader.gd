extends RefCounted
class_name EntityModelLoader

const EntityRimShader = preload("res://shaders/entity_rim.gdshader")

static var _scene_templates: Dictionary = {}
static var _hurt_material: StandardMaterial3D = null
static var _rim_material: ShaderMaterial = null
static var _rim_enabled: bool = true
static var _rim_strength: float = 0.35
static var _rim_color: Color = Color(1.0, 0.898, 0.722)
static var _squash_stretch_strength: float = 0.75
static var _secondary_motion_strength: float = 0.65

const SECONDARY_PART_KEYWORDS: Array[String] = [
	"hat", "cape", "cloak", "tail", "ear", "hair", "scarf", "backpack", "wing", "feather", "ribbon", "plume", "_sec"
]

const ANIM_CLIP_PATTERNS := {
	"idle": ["idle", "stand", "breath", "rest", "t-pose", "tpose"],
	"walk": ["walk", "stride", "patrol"],
	"run": ["run", "sprint", "jog", "dash"],
	"jump": ["jump", "leap", "hop", "air", "fall"],
	"swim": ["swim", "stroke", "paddle", "crawl"],
	"tread": ["tread", "float", "hover_water"],
	"attack": ["attack", "slash", "swing", "punch", "kick", "strike", "shoot", "cast"],
	"hurt": ["hurt", "hit", "damage", "flinch", "stagger", "death", "die"],
}

static func clear_cache() -> void:
	_scene_templates.clear()


static func apply_visual_profile(profile: Dictionary) -> void:
	var cf: Dictionary = profile.get("character_and_feel", {})
	_rim_enabled = bool(cf.get("fresnel_rim_enabled", true))
	_rim_strength = clampf(float(cf.get("fresnel_rim_strength", 0.35)), 0.0, 1.5)
	_rim_color = Color.from_string(str(cf.get("fresnel_rim_color", "#FFE5B8")), Color(1.0, 0.898, 0.722))
	_squash_stretch_strength = clampf(float(cf.get("squash_stretch_strength", 0.75)), 0.0, 2.0)
	_secondary_motion_strength = clampf(float(cf.get("secondary_motion_strength", 0.65)), 0.0, 2.0)
	_sync_rim_material()


static func _get_rim_material() -> ShaderMaterial:
	if _rim_material == null:
		_rim_material = ShaderMaterial.new()
		_rim_material.shader = EntityRimShader
	_sync_rim_material()
	return _rim_material


static func _sync_rim_material() -> void:
	if _rim_material == null:
		return
	_rim_material.set_shader_parameter("rim_strength", _rim_strength if _rim_enabled else 0.0)
	_rim_material.set_shader_parameter("rim_color", _rim_color)


static func _attach_rim_pass(root: Node3D) -> void:
	if root == null or DisplayServer.get_name().to_lower().contains("headless"):
		return
	var rim := _get_rim_material()
	var parts := _collect_parts(root)
	for m in parts["meshes"]:
		if not (m is MeshInstance3D):
			continue
		var mi := m as MeshInstance3D
		if mi.mesh == null:
			continue
		var surf_cnt := mi.mesh.get_surface_count()
		for s in range(surf_cnt):
			var mat := mi.get_active_material(s)
			if mat != null and mat.next_pass == null:
				var dup := mat.duplicate()
				dup.next_pass = rim
				mi.set_surface_override_material(s, dup)

static func load_model_from_path(abs_path: String) -> Node3D:
	if abs_path.is_empty():
		return null
	if _scene_templates.has(abs_path):
		var cached = _scene_templates[abs_path]
		if cached is Node3D:
			var inst := (cached as Node3D).duplicate() as Node3D
			_attach_rim_pass(inst)
			return inst
		return null

	if not FileAccess.file_exists(abs_path):
		return null

	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_file(abs_path, state)
	if err != OK:
		push_warning("[EntityModelLoader] Failed to parse glb: %s (err=%d)" % [abs_path, err])
		return null

	var generated := doc.generate_scene(state)
	if not (generated is Node3D):
		if generated != null:
			generated.queue_free()
		return null

	var root := generated as Node3D
	_scene_templates[abs_path] = root
	var inst := root.duplicate() as Node3D
	_attach_rim_pass(inst)
	return inst

static func load_model(model_key: String) -> Node3D:
	if model_key.is_empty():
		return null
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	if not env_proj.is_empty():
		var proj_path := env_proj.path_join("assets/models/entities/%s.glb" % model_key)
		if FileAccess.file_exists(proj_path):
			return load_model_from_path(proj_path)
	var abs_path := ProjectSettings.globalize_path("res://../assets/models/entities/%s.glb" % model_key)
	return load_model_from_path(abs_path)

static func _get_hurt_material() -> StandardMaterial3D:
	if _hurt_material == null:
		_hurt_material = StandardMaterial3D.new()
		_hurt_material.albedo_color = Color(1.0, 0.25, 0.25, 1.0)
		_hurt_material.roughness = 0.7
	return _hurt_material

static func _collect_parts(root: Node3D) -> Dictionary:
	if root.has_meta("_eg_parts"):
		return root.get_meta("_eg_parts")
	var parts := {
		"head": null,
		"torso": null,
		"arm_l": null,
		"arm_r": null,
		"leg_l": null,
		"leg_r": null,
		"skeleton": null,
		"meshes": [],
		"secondary": [],
	}
	var stack: Array[Node] = [root]
	while not stack.is_empty():
		var cur: Node = stack.pop_back()
		if cur is MeshInstance3D:
			(parts["meshes"] as Array).append(cur)
		elif cur is Skeleton3D and parts["skeleton"] == null:
			parts["skeleton"] = cur
		var n := cur.name
		if n == "Head":
			parts["head"] = cur
		elif n == "Torso":
			parts["torso"] = cur
		elif n == "ArmL":
			parts["arm_l"] = cur
		elif n == "ArmR":
			parts["arm_r"] = cur
		elif n == "LegL":
			parts["leg_l"] = cur
		elif n == "LegR":
			parts["leg_r"] = cur
		elif cur is Node3D and cur != root:
			var nl := String(n).to_lower()
			for kw in SECONDARY_PART_KEYWORDS:
				if nl.contains(kw):
					(parts["secondary"] as Array).append({
						"node": cur,
						"base_rot": (cur as Node3D).rotation,
					})
					break
		for ch in cur.get_children():
			stack.append(ch)
	root.set_meta("_eg_parts", parts)
	return parts

# Distance covered per step (half a walk cycle). Kept for backwards compatibility.
static func stride_for_height(entity_height: float) -> float:
	return clampf(entity_height * 0.6, 0.6, 1.6)

# Physically matched half-cycle stride from the model's real hip height so feet do not skate.
static func stride_for_model(root: Node3D, entity_height: float = 1.8, swing_amp: float = 0.72) -> float:
	var hip_h := 0.0
	if root != null:
		var parts := _collect_parts(root)
		var leg_l = parts["leg_l"]
		if leg_l is Node3D:
			hip_h = absf((leg_l as Node3D).position.y)
	if hip_h < 0.05:
		hip_h = clampf(entity_height * 0.37, 0.25, 1.1)
	return clampf(2.0 * hip_h * sin(clampf(swing_amp, 0.2, 1.15)), 0.35, 1.5)

static func advance_walk_phase(walk_phase: float, horiz_dist: float, entity_height: float = 1.8) -> float:
	if horiz_dist <= 0.0001:
		return walk_phase
	var stride := stride_for_height(entity_height)
	return wrapf(walk_phase + (horiz_dist / stride) * PI, 0.0, TAU)

static func advance_walk_phase_for_model(
	walk_phase: float,
	horiz_dist: float,
	root: Node3D,
	entity_height: float = 1.8,
	swing_amp: float = 0.72
) -> float:
	if horiz_dist <= 0.0001:
		return walk_phase
	var stride := stride_for_model(root, entity_height, swing_amp)
	return wrapf(walk_phase + (horiz_dist / stride) * PI, 0.0, TAU)

static func _find_animation_player(root: Node3D) -> AnimationPlayer:
	if root.has_meta("_eg_anim_player"):
		var cached = root.get_meta("_eg_anim_player")
		if cached is AnimationPlayer:
			return cached as AnimationPlayer
		return null
	var stack: Array[Node] = [root]
	while not stack.is_empty():
		var cur: Node = stack.pop_back()
		if cur is AnimationPlayer:
			root.set_meta("_eg_anim_player", cur)
			return cur as AnimationPlayer
		for ch in cur.get_children():
			stack.append(ch)
	root.set_meta("_eg_anim_player", null)
	return null

static func resolve_clip_name(anim_list: PackedStringArray, state_name: String) -> String:
	var key := state_name.to_lower()
	var patterns: Array = ANIM_CLIP_PATTERNS.get(key, [key])
	for pat in patterns:
		var pat_s := String(pat)
		for clip in anim_list:
			if String(clip).to_lower().contains(pat_s):
				return String(clip)
	return ""

static func _get_clip_map(root: Node3D, anim_player: AnimationPlayer) -> Dictionary:
	if root.has_meta("_eg_clip_map"):
		return root.get_meta("_eg_clip_map")
	var clip_map: Dictionary = {}
	var anim_list: PackedStringArray = anim_player.get_animation_list()
	for state_name in ANIM_CLIP_PATTERNS.keys():
		var resolved := resolve_clip_name(anim_list, String(state_name))
		if not resolved.is_empty():
			clip_map[String(state_name)] = resolved
	root.set_meta("_eg_clip_map", clip_map)
	return clip_map

static func _apply_hurt_flash(root: Node3D, parts: Dictionary, hurt_flash: bool) -> void:
	var prev_hurt: bool = bool(root.get_meta("_eg_hurt", false))
	if hurt_flash != prev_hurt:
		root.set_meta("_eg_hurt", hurt_flash)
		var mat := _get_hurt_material() if hurt_flash else null
		for m in parts["meshes"]:
			if m is MeshInstance3D:
				(m as MeshInstance3D).material_override = mat

static func _blend_pose(root: Node3D, target: Dictionary, blend_delta: float, rate: float) -> Dictionary:
	if blend_delta <= 0.0 or not root.has_meta("_eg_pose"):
		root.set_meta("_eg_pose", target.duplicate())
		return target
	var prev: Dictionary = root.get_meta("_eg_pose")
	var alpha := 1.0 - exp(-rate * clampf(blend_delta, 0.0, 0.1))
	var blended := {}
	for key in target.keys():
		var tv: Vector3 = target[key]
		var pv: Vector3 = prev.get(key, tv)
		blended[key] = pv.lerp(tv, alpha)
	root.set_meta("_eg_pose", blended)
	return blended

static func animate_model(
	root: Node3D,
	time: float,
	is_moving: bool,
	is_attacking: bool,
	hurt_flash: bool,
	walk_phase: float = NAN,
	move_weight: float = -1.0,
	state_override: String = "",
	is_airborne: bool = false,
	vertical_velocity: float = 0.0,
	blend_delta: float = 0.0,
	extra: Dictionary = {}
) -> void:
	if root == null:
		return
	var parts := _collect_parts(root)
	_apply_hurt_flash(root, parts, hurt_flash)

	var is_sprinting := bool(extra.get("is_sprinting", false))
	var is_sneaking := bool(extra.get("is_sneaking", false))
	var swing_progress := clampf(float(extra.get("swing_progress", 0.0)), 0.0, 1.0)
	var land_impact := clampf(float(extra.get("land_impact", 0.0)), 0.0, 1.0)
	var jump_stretch := clampf(float(extra.get("jump_stretch", 0.0)), 0.0, 1.0)
	var squash_gain := clampf(float(extra.get("squash_stretch_strength", _squash_stretch_strength)), 0.0, 2.0)
	var sec_gain := clampf(float(extra.get("secondary_motion_strength", _secondary_motion_strength)), 0.0, 2.0)
	var has_head_aim := extra.has("head_yaw") or extra.has("head_pitch")
	var aim_head_yaw := clampf(float(extra.get("head_yaw", 0.0)), -0.95, 0.95)
	var aim_head_pitch := clampf(float(extra.get("head_pitch", 0.0)), -0.60, 0.60)

	# Volume-preserving Squash & Stretch applied cleanly to root scale (works for both rigged and procedural models).
	var sy := 1.0
	if squash_gain > 0.001:
		sy += jump_stretch * 0.14 * squash_gain
		sy -= land_impact * 0.16 * squash_gain
		if hurt_flash:
			sy -= 0.08 * squash_gain
		sy = clampf(sy, 0.74, 1.28)
	var sxz := 1.0 / sqrt(maxf(sy, 0.25))
	root.scale = Vector3(sxz, sy, sxz)

	# Spring-damper secondary motion on accessory nodes (Hat, Cape, Tail, Ears, _sec).
	_update_secondary_motion(root, parts, blend_delta, time, move_weight, vertical_velocity, swing_progress, sec_gain)

	var anim_player := _find_animation_player(root)
	if anim_player != null:
		var clip_map := _get_clip_map(root, anim_player)
		var target_state := state_override.to_lower() if not state_override.is_empty() else ""
		if target_state == "wade":
			if hurt_flash and clip_map.has("hurt"):
				target_state = "hurt"
			elif is_attacking or swing_progress > 0.01:
				target_state = "attack"
			elif is_moving or move_weight > 0.05:
				target_state = "walk"
			else:
				target_state = "idle"
		elif target_state.is_empty():
			if hurt_flash and clip_map.has("hurt"):
				target_state = "hurt"
			elif is_attacking or swing_progress > 0.01:
				target_state = "attack"
			elif is_airborne:
				target_state = "jump"
			elif is_sprinting and (is_moving or move_weight > 0.05):
				target_state = "run"
			elif is_moving or move_weight > 0.05:
				target_state = "walk"
			else:
				target_state = "idle"
		if target_state == "run" and not clip_map.has("run") and clip_map.has("walk"):
			target_state = "walk"
		elif target_state == "walk" and not clip_map.has("walk") and clip_map.has("run"):
			target_state = "run"
		var clip_name := ""
		if clip_map.has(target_state):
			clip_name = clip_map[target_state]
		elif not state_override.is_empty() and anim_player.has_animation(state_override):
			clip_name = state_override
		elif anim_player.has_animation(target_state):
			clip_name = target_state
		if not clip_name.is_empty():
			if anim_player.current_animation != clip_name or not anim_player.is_playing():
				anim_player.play(clip_name, 0.15)
			return
		# Model has partial baked clips (e.g. only custom jump/emote); stop player before procedural fallback.
		if anim_player.is_playing():
			anim_player.stop()

	var torso = parts["torso"]
	var head = parts["head"]
	var arm_l = parts["arm_l"]
	var arm_r = parts["arm_r"]
	var leg_l = parts["leg_l"]
	var leg_r = parts["leg_r"]

	var override_lower := state_override.to_lower()
	var weight := clampf(move_weight, 0.0, 1.0) if move_weight >= 0.0 else (1.0 if is_moving else 0.0)
	var phase := walk_phase if not is_nan(walk_phase) else (time * 8.0)

	var target := {
		"root_pos": Vector3.ZERO,
		"root_rot": Vector3.ZERO,
		"torso": Vector3.ZERO,
		"head": Vector3.ZERO,
		"arm_l": Vector3.ZERO,
		"arm_r": Vector3.ZERO,
		"leg_l": Vector3.ZERO,
		"leg_r": Vector3.ZERO,
	}
	var blend_rate := 16.0

	if override_lower == "swim":
		var stroke := time * 6.5
		var kick := sin(time * 13.0) * 0.44
		blend_rate = 12.0
		target["root_rot"] = Vector3(1.28, 0.0, sin(stroke) * 0.07)
		target["root_pos"] = Vector3(0.0, 0.72 + sin(stroke) * 0.04, -0.52)
		target["torso"] = Vector3(0.0, sin(stroke) * 0.10, 0.0)
		target["head"] = Vector3(-0.92 + (aim_head_pitch * 0.3 if has_head_aim else 0.0), -sin(stroke) * 0.08 + (aim_head_yaw * 0.35 if has_head_aim else 0.0), 0.0)
		target["arm_l"] = Vector3(-1.45 - sin(stroke) * 1.15, 0.0, 0.55 + cos(stroke) * 0.35)
		target["arm_r"] = Vector3(-1.45 + sin(stroke) * 1.15, 0.0, -0.55 + cos(stroke) * 0.35)
		target["leg_l"] = Vector3(kick, 0.0, 0.06)
		target["leg_r"] = Vector3(-kick, 0.0, -0.06)
	elif override_lower == "tread":
		var bob_t := time * 3.9
		var bob := sin(bob_t)
		var kick := sin(time * 7.8) * 0.34
		blend_rate = 12.0
		target["root_rot"] = Vector3(-0.08, 0.0, bob * 0.04)
		target["root_pos"] = Vector3(0.0, 0.05 + bob * 0.05, 0.0)
		target["torso"] = Vector3(-0.05, 0.0, 0.0)
		target["head"] = Vector3(0.07 + (aim_head_pitch * 0.5 if has_head_aim else 0.0), aim_head_yaw if has_head_aim else sin(time * 1.5) * 0.09, 0.0)
		target["arm_l"] = Vector3(-0.48 - cos(bob_t) * 0.18, 0.0, 0.95 + sin(bob_t) * 0.20)
		target["arm_r"] = Vector3(-0.48 + sin(bob_t) * 0.18, 0.0, -0.95 - cos(bob_t) * 0.20)
		target["leg_l"] = Vector3(kick, 0.0, 0.08)
		target["leg_r"] = Vector3(-kick, 0.0, -0.08)
	elif (is_airborne or override_lower == "jump") and override_lower != "wade":
		# Restrained Minecraft-like jump/fall: mild athletic balance & momentum stride,
		# smoothly blended via blend_delta so 1-block hops never jerk.
		blend_rate = 14.0
		var air_v := clampf(vertical_velocity / 7.5, -1.0, 1.0) if is_airborne else cos(time * 6.0)
		var air_stride := sin(phase) * 0.30 * weight
		if air_v >= 0.0:
			target["torso"] = Vector3(0.05 * weight + 0.04 * air_v, -air_stride * 0.18, 0.0)
			target["head"] = Vector3(
				aim_head_pitch if has_head_aim else -0.06 * air_v,
				aim_head_yaw if has_head_aim else 0.0,
				0.0
			)
			target["arm_l"] = Vector3(-0.18 * air_v - air_stride * 0.75, 0.0, 0.12 + 0.10 * air_v)
			target["arm_r"] = Vector3(-0.18 * air_v + air_stride * 0.75, 0.0, -(0.12 + 0.10 * air_v))
			target["leg_l"] = Vector3(-0.26 * air_v + air_stride, 0.0, 0.02)
			target["leg_r"] = Vector3(0.20 * air_v - air_stride, 0.0, -0.02)
		else:
			var fall := clampf(-air_v, 0.0, 1.0)
			target["torso"] = Vector3(0.09 * fall + 0.05 * weight, -air_stride * 0.10, 0.0)
			target["head"] = Vector3(
				aim_head_pitch if has_head_aim else 0.06 * fall,
				aim_head_yaw if has_head_aim else 0.0,
				0.0
			)
			target["arm_l"] = Vector3(-0.14 * fall - air_stride * 0.50, 0.0, 0.16 + 0.18 * fall)
			target["arm_r"] = Vector3(-0.14 * fall + air_stride * 0.50, 0.0, -(0.16 + 0.18 * fall))
			target["leg_l"] = Vector3(-0.14 * fall + air_stride * 0.55, 0.0, 0.03)
			target["leg_r"] = Vector3(0.14 * fall - air_stride * 0.55, 0.0, -0.03)
	else:
		blend_rate = 18.0
		var swing_amp := 0.42 if is_sneaking else (0.92 if is_sprinting else 0.72)
		var arm_amp := 0.34 if is_sneaking else (0.88 if is_sprinting else 0.62)
		var leg_swing := sin(phase) * swing_amp * weight
		var arm_swing := sin(phase) * arm_amp * weight
		var idle_w := 1.0 - weight
		var idle_breath := sin(time * 2.1) * 0.014 * idle_w
		var idle_arm_z := (0.055 + sin(time * 1.9) * 0.022) * idle_w
		var idle_arm_x := sin(time * 1.3) * 0.03 * idle_w
		var hip_height := 0.67
		if leg_l is Node3D:
			var ly := absf((leg_l as Node3D).position.y)
			if ly > 0.05:
				hip_height = clampf(ly, 0.05, 2.0)
		var walk_bob := -(1.0 - cos(leg_swing)) * hip_height * 0.42
		var crouch_drop := -0.18 if is_sneaking else 0.0
		var crouch_z := -0.05 if is_sneaking else 0.0
		var torso_lean := 0.42 if is_sneaking else ((0.15 if is_sprinting else 0.05) * weight)
		var torso_twist := -sin(phase) * (0.11 if is_sprinting else 0.065) * weight
		var torso_sway := cos(phase) * (0.035 if is_sprinting else 0.02) * weight
		var arm_flare := (0.08 if is_sprinting else 0.05) * weight + idle_arm_z
		var sneak_arm_x := 0.18 if is_sneaking else 0.0

		target["root_pos"] = Vector3(0.0, lerpf(idle_breath, walk_bob, weight) + crouch_drop, crouch_z)
		target["torso"] = Vector3(torso_lean, torso_twist, torso_sway)
		target["head"] = Vector3(
			(aim_head_pitch if has_head_aim else 0.0) - (0.16 if is_sneaking else 0.0),
			aim_head_yaw if has_head_aim else sin(time * 1.4) * 0.08 * idle_w,
			0.0
		)
		target["arm_l"] = Vector3(-arm_swing + idle_arm_x + sneak_arm_x, 0.0, arm_flare)
		target["arm_r"] = Vector3(arm_swing - idle_arm_x + sneak_arm_x, 0.0, -arm_flare)
		target["leg_l"] = Vector3(leg_swing, 0.0, 0.0)
		target["leg_r"] = Vector3(-leg_swing, 0.0, 0.0)

	var pose := _blend_pose(root, target, blend_delta, blend_rate)

	var root_pos: Vector3 = pose["root_pos"]
	var root_rot: Vector3 = pose["root_rot"]
	var torso_rot: Vector3 = pose["torso"]
	var head_rot: Vector3 = pose["head"]
	var arm_l_rot: Vector3 = pose["arm_l"]
	var arm_r_rot: Vector3 = pose["arm_r"]
	var leg_l_rot: Vector3 = pose["leg_l"]
	var leg_r_rot: Vector3 = pose["leg_r"]

	# Landing cushion overlay (soft squat absorb when touching down from a jump).
	if land_impact > 0.001 and override_lower != "swim" and override_lower != "tread":
		root_pos.y -= 0.085 * land_impact
		torso_rot.x += 0.10 * land_impact
		arm_l_rot.z += 0.12 * land_impact
		arm_r_rot.z -= 0.12 * land_impact

	# Crisp Minecraft-style right-arm swing overlay (shared by dig, attack, place, interact).
	if swing_progress > 0.001:
		var s := sin(sqrt(swing_progress) * PI)
		arm_r_rot.x += -1.45 * s
		arm_r_rot.y += 0.30 * s
		arm_r_rot.z += -0.16 * s
		torso_rot.y += -0.14 * s
	elif is_attacking:
		var s := 0.5 + 0.5 * sin(time * 16.0)
		arm_r_rot.x = -0.75 - 0.85 * s
		arm_r_rot.y += 0.25 * s

	root.position = root_pos
	root.rotation = root_rot
	if torso is Node3D:
		(torso as Node3D).rotation = torso_rot
	if head is Node3D:
		(head as Node3D).rotation = head_rot
	if arm_l is Node3D:
		(arm_l as Node3D).rotation = arm_l_rot
	if arm_r is Node3D:
		(arm_r as Node3D).rotation = arm_r_rot
	if leg_l is Node3D:
		(leg_l as Node3D).rotation = leg_l_rot
	if leg_r is Node3D:
		(leg_r as Node3D).rotation = leg_r_rot


static func _update_secondary_motion(
	root: Node3D,
	parts: Dictionary,
	delta: float,
	time: float,
	move_weight: float,
	vertical_velocity: float,
	swing_progress: float,
	strength: float
) -> void:
	var sec_list: Array = parts.get("secondary", [])
	if sec_list.is_empty():
		return
	var dt := clampf(delta, 0.0, 0.08)
	var lag_vel := clampf(-vertical_velocity * 0.045, -0.45, 0.45)
	var target_pitch := (move_weight * 0.28 + lag_vel + sin(swing_progress * PI) * 0.22) * strength
	var target_roll := sin(time * 4.5) * (0.04 + move_weight * 0.12) * strength
	var cur_vec: Vector2 = root.get_meta("_eg_sec_spring", Vector2.ZERO)
	var vel_vec: Vector2 = root.get_meta("_eg_sec_vel", Vector2.ZERO)
	var target_vec := Vector2(target_pitch, target_roll)
	if dt > 0.0001:
		var stiffness := 38.0
		var damping := 7.5
		var accel := (target_vec - cur_vec) * stiffness - vel_vec * damping
		vel_vec += accel * dt
		cur_vec += vel_vec * dt
	else:
		cur_vec = target_vec
	root.set_meta("_eg_sec_spring", cur_vec)
	root.set_meta("_eg_sec_vel", vel_vec)
	for entry in sec_list:
		var node = entry.get("node", null)
		if node is Node3D and is_instance_valid(node):
			var base_rot: Vector3 = entry.get("base_rot", Vector3.ZERO)
			(node as Node3D).rotation = Vector3(
				base_rot.x + cur_vec.x,
				base_rot.y,
				base_rot.z + cur_vec.y
			)
