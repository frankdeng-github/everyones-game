extends RefCounted
class_name EntityModelLoader

static var _scene_templates: Dictionary = {}
static var _hurt_material: StandardMaterial3D = null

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

static func load_model_from_path(abs_path: String) -> Node3D:
	if abs_path.is_empty():
		return null
	if _scene_templates.has(abs_path):
		var cached = _scene_templates[abs_path]
		if cached is Node3D:
			return (cached as Node3D).duplicate()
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
	return root.duplicate()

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
		for ch in cur.get_children():
			stack.append(ch)
	root.set_meta("_eg_parts", parts)
	return parts

# Distance covered per step (half a walk cycle). ~0.6x body height matches the
# 0.65 rad leg swing of a hip-pivoted voxel leg, so feet do not skate.
static func stride_for_height(entity_height: float) -> float:
	return clampf(entity_height * 0.6, 0.6, 1.6)

static func advance_walk_phase(walk_phase: float, horiz_dist: float, entity_height: float = 1.8) -> float:
	if horiz_dist <= 0.0001:
		return walk_phase
	var stride := stride_for_height(entity_height)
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
	vertical_velocity: float = 0.0
) -> void:
	if root == null:
		return
	var parts := _collect_parts(root)
	_apply_hurt_flash(root, parts, hurt_flash)

	var anim_player := _find_animation_player(root)
	if anim_player != null:
		var clip_map := _get_clip_map(root, anim_player)
		var target_state := state_override.to_lower() if not state_override.is_empty() else ""
		if target_state == "wade":
			if hurt_flash and clip_map.has("hurt"):
				target_state = "hurt"
			elif is_attacking:
				target_state = "attack"
			elif is_moving or move_weight > 0.05:
				target_state = "walk"
			else:
				target_state = "idle"
		elif target_state.is_empty():
			if hurt_flash and clip_map.has("hurt"):
				target_state = "hurt"
			elif is_attacking:
				target_state = "attack"
			elif is_airborne:
				target_state = "jump"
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
	if override_lower == "swim":
		var stroke := time * 6.5
		var kick := sin(time * 13.0) * 0.44
		root.rotation = Vector3(1.28, 0.0, sin(stroke) * 0.07)
		root.position = Vector3(0.0, 0.72 + sin(stroke) * 0.04, -0.52)
		if torso is Node3D:
			(torso as Node3D).rotation = Vector3(0.0, sin(stroke) * 0.10, 0.0)
		if head is Node3D:
			(head as Node3D).rotation = Vector3(-0.92, -sin(stroke) * 0.08, 0.0)
		if arm_l is Node3D:
			(arm_l as Node3D).rotation = Vector3(-1.45 - sin(stroke) * 1.15, 0.0, 0.55 + cos(stroke) * 0.35)
		if arm_r is Node3D:
			if is_attacking:
				(arm_r as Node3D).rotation = Vector3(-1.35 + sin(time * 18.0) * 0.45, 0.0, 0.0)
			else:
				(arm_r as Node3D).rotation = Vector3(-1.45 + sin(stroke) * 1.15, 0.0, -0.55 + cos(stroke) * 0.35)
		if leg_l is Node3D:
			(leg_l as Node3D).rotation = Vector3(kick, 0.0, 0.06)
		if leg_r is Node3D:
			(leg_r as Node3D).rotation = Vector3(-kick, 0.0, -0.06)
		return

	if override_lower == "tread":
		var bob_t := time * 3.9
		var bob := sin(bob_t)
		var kick := sin(time * 7.8) * 0.34
		root.rotation = Vector3(-0.08, 0.0, bob * 0.04)
		root.position = Vector3(0.0, 0.05 + bob * 0.05, 0.0)
		if torso is Node3D:
			(torso as Node3D).rotation = Vector3(-0.05, 0.0, 0.0)
		if head is Node3D:
			(head as Node3D).rotation = Vector3(0.07, sin(time * 1.5) * 0.09, 0.0)
		if arm_l is Node3D:
			(arm_l as Node3D).rotation = Vector3(-0.48 - cos(bob_t) * 0.18, 0.0, 0.95 + sin(bob_t) * 0.20)
		if arm_r is Node3D:
			if is_attacking:
				(arm_r as Node3D).rotation = Vector3(-1.35 + sin(time * 18.0) * 0.45, 0.0, 0.0)
			else:
				(arm_r as Node3D).rotation = Vector3(-0.48 + sin(bob_t) * 0.18, 0.0, -0.95 - cos(bob_t) * 0.20)
		if leg_l is Node3D:
			(leg_l as Node3D).rotation = Vector3(kick, 0.0, 0.08)
		if leg_r is Node3D:
			(leg_r as Node3D).rotation = Vector3(-kick, 0.0, -0.08)
		return

	root.rotation = Vector3.ZERO
	root.position.x = 0.0
	root.position.z = 0.0

	if (is_airborne or override_lower == "jump") and override_lower != "wade":
		# Iconic Mario-style asymmetric fist-pump jump: right fist punches overhead,
		# left arm sweeps back/out, opposite left leg tucks high forward, right leg trails back.
		var air_blend := clampf(vertical_velocity / 8.5, -1.0, 1.0) if is_airborne else cos(time * 8.6)
		if air_blend >= 0.0:
			var lift := clampf(air_blend, 0.0, 1.0)
			if torso is Node3D:
				(torso as Node3D).rotation.x = -0.16 * lift
				(torso as Node3D).rotation.y = 0.22 * lift
				(torso as Node3D).rotation.z = 0.11 * lift
			if head is Node3D:
				(head as Node3D).rotation.x = -0.22 * lift
				(head as Node3D).rotation.y = -0.16 * lift
			if arm_r is Node3D:
				if is_attacking:
					(arm_r as Node3D).rotation.x = -1.35 + sin(time * 18.0) * 0.45
					(arm_r as Node3D).rotation.z = 0.0
				else:
					(arm_r as Node3D).rotation.x = -0.55 - 2.25 * lift
					(arm_r as Node3D).rotation.z = -0.24 - 0.08 * (1.0 - lift)
			if arm_l is Node3D:
				(arm_l as Node3D).rotation.x = 0.25 + 0.56 * lift
				(arm_l as Node3D).rotation.z = 0.52 + 0.16 * lift
			if leg_l is Node3D:
				(leg_l as Node3D).rotation.x = -0.24 - 0.92 * lift
			if leg_r is Node3D:
				(leg_r as Node3D).rotation.x = 0.20 + 0.56 * lift
		else:
			var fall_t := clampf(-air_blend, 0.0, 1.0)
			if torso is Node3D:
				(torso as Node3D).rotation.x = 0.14 * fall_t
				(torso as Node3D).rotation.y = 0.08 * (1.0 - fall_t)
				(torso as Node3D).rotation.z = 0.04 * (1.0 - fall_t)
			if head is Node3D:
				(head as Node3D).rotation.x = 0.12 * fall_t
				(head as Node3D).rotation.y = -0.05 * (1.0 - fall_t)
			if arm_r is Node3D:
				if is_attacking:
					(arm_r as Node3D).rotation.x = -1.35 + sin(time * 18.0) * 0.45
					(arm_r as Node3D).rotation.z = 0.0
				else:
					(arm_r as Node3D).rotation.x = -1.40 + 0.85 * fall_t
					(arm_r as Node3D).rotation.z = -0.35 - 0.22 * fall_t
			if arm_l is Node3D:
				(arm_l as Node3D).rotation.x = 0.15 - 0.55 * fall_t
				(arm_l as Node3D).rotation.z = 0.56 + 0.18 * fall_t
			if leg_l is Node3D:
				(leg_l as Node3D).rotation.x = -0.42 + 0.24 * fall_t
			if leg_r is Node3D:
				(leg_r as Node3D).rotation.x = 0.34 - 0.16 * fall_t
		root.position.y = 0.0
		return

	var weight := clampf(move_weight, 0.0, 1.0) if move_weight >= 0.0 else (1.0 if is_moving else 0.0)
	var phase := walk_phase if not is_nan(walk_phase) else (time * 8.0)
	var swing := sin(phase) * 0.65 * weight
	var idle_bob := sin(time * 2.5) * 0.025
	# Hips are lowest when the legs are spread (double support) and highest when
	# they pass under the body; dropping the root keeps the feet near the ground.
	var hip_height := 0.0
	if leg_l is Node3D:
		hip_height = clampf((leg_l as Node3D).position.y, 0.0, 2.0)
	var walk_bob := -(1.0 - cos(swing)) * hip_height * 0.55

	if torso is Node3D:
		(torso as Node3D).rotation.x = 0.06 * weight
		(torso as Node3D).rotation.y = 0.0
		(torso as Node3D).rotation.z = 0.0

	if head is Node3D:
		(head as Node3D).rotation.x = 0.0
		(head as Node3D).rotation.y = sin(time * 1.4) * 0.08 * (1.0 - weight)

	if arm_l is Node3D:
		(arm_l as Node3D).rotation.x = -swing * 0.8
		(arm_l as Node3D).rotation.z = 0.0

	if arm_r is Node3D:
		(arm_r as Node3D).rotation.z = 0.0
		if is_attacking:
			(arm_r as Node3D).rotation.x = -1.35 + sin(time * 18.0) * 0.45
		else:
			(arm_r as Node3D).rotation.x = swing * 0.8

	if leg_l is Node3D:
		(leg_l as Node3D).rotation.x = swing
		(leg_l as Node3D).rotation.z = 0.0

	if leg_r is Node3D:
		(leg_r as Node3D).rotation.x = -swing
		(leg_r as Node3D).rotation.z = 0.0

	root.position.y = lerpf(idle_bob, walk_bob, weight)
