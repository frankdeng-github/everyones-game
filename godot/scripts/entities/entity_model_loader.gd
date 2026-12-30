extends RefCounted
class_name EntityModelLoader

static var _scene_templates: Dictionary = {}
static var _hurt_material: StandardMaterial3D = null

static func clear_cache() -> void:
	_scene_templates.clear()

static func load_model(model_key: String) -> Node3D:
	if model_key.is_empty():
		return null
	if _scene_templates.has(model_key):
		var cached = _scene_templates[model_key]
		if cached is Node3D:
			return (cached as Node3D).duplicate()
		return null

	var abs_path := ProjectSettings.globalize_path("res://../assets/models/entities/%s.glb" % model_key)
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
	_scene_templates[model_key] = root
	return root.duplicate()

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
		"meshes": [],
	}
	var stack: Array[Node] = [root]
	while not stack.is_empty():
		var cur: Node = stack.pop_back()
		if cur is MeshInstance3D:
			(parts["meshes"] as Array).append(cur)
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

static func stride_for_height(entity_height: float) -> float:
	return clampf(entity_height, 0.9, 2.4)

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

static func _get_clip_map(root: Node3D, anim_player: AnimationPlayer) -> Dictionary:
	if root.has_meta("_eg_clip_map"):
		return root.get_meta("_eg_clip_map")
	var canonical_states := ["idle", "walk", "run", "jump", "attack", "hurt"]
	var clip_map: Dictionary = {}
	var anim_list: PackedStringArray = anim_player.get_animation_list()
	for state_name in canonical_states:
		for clip in anim_list:
			if String(clip).to_lower().contains(state_name):
				clip_map[state_name] = String(clip)
				break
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
	state_override: String = ""
) -> void:
	if root == null:
		return
	var parts := _collect_parts(root)
	_apply_hurt_flash(root, parts, hurt_flash)

	var anim_player := _find_animation_player(root)
	if anim_player != null:
		var clip_map := _get_clip_map(root, anim_player)
		var target_state := state_override.to_lower() if not state_override.is_empty() else ""
		if target_state.is_empty():
			if hurt_flash and clip_map.has("hurt"):
				target_state = "hurt"
			elif is_attacking:
				target_state = "attack"
			elif is_moving or move_weight > 0.05:
				target_state = "walk"
			else:
				target_state = "idle"
		if target_state == "run" and not clip_map.has("run") and clip_map.has("walk"):
			target_state = "walk"
		if clip_map.has(target_state):
			var clip_name: String = clip_map[target_state]
			if anim_player.current_animation != clip_name or not anim_player.is_playing():
				anim_player.play(clip_name)
			return

	var weight := clampf(move_weight, 0.0, 1.0) if move_weight >= 0.0 else (1.0 if is_moving else 0.0)
	var phase := walk_phase if not is_nan(walk_phase) else (time * 8.0)
	var swing := sin(phase) * 0.65 * weight
	var idle_bob := sin(time * 2.5) * 0.025
	var walk_bob := absf(sin(phase)) * 0.045

	var torso = parts["torso"]
	if torso is Node3D:
		(torso as Node3D).rotation.x = 0.06 * weight

	var head = parts["head"]
	if head is Node3D:
		(head as Node3D).rotation.y = sin(time * 1.4) * 0.08 * (1.0 - weight)

	var arm_l = parts["arm_l"]
	if arm_l is Node3D:
		(arm_l as Node3D).rotation.x = -swing

	var arm_r = parts["arm_r"]
	if arm_r is Node3D:
		if is_attacking:
			(arm_r as Node3D).rotation.x = -1.35 + sin(time * 18.0) * 0.45
		else:
			(arm_r as Node3D).rotation.x = swing

	var leg_l = parts["leg_l"]
	if leg_l is Node3D:
		(leg_l as Node3D).rotation.x = swing

	var leg_r = parts["leg_r"]
	if leg_r is Node3D:
		(leg_r as Node3D).rotation.x = -swing

	root.position.y = lerpf(idle_bob, walk_bob, weight)
