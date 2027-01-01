extends CharacterBody3D
class_name PlayerController

signal camera_mode_changed(is_first_person: bool)
signal hotbar_selected(slot_index: int)
signal craft_toggled
signal world_saved
signal underwater_changed(is_underwater: bool)

const ModelLoader = preload("res://scripts/entities/entity_model_loader.gd")
const ControlBindings = preload("res://runtime/control_bindings.gd")
const FirstPersonHandScript = preload("res://runtime/first_person_hand.gd")

const MOVE_SPEED: float = 4.32
const SPRINT_SPEED_FACTOR: float = 1.3
const SNEAK_SPEED_FACTOR: float = 0.3
const GROUND_ACCEL: float = 42.0
const GROUND_DECEL: float = 38.0
const AIR_ACCEL: float = 16.0
const AIR_DRAG: float = 6.0
const DOUBLE_TAP_SPRINT_WINDOW: float = 0.28
const DOUBLE_TAP_FLY_WINDOW: float = 0.30
const CREATIVE_FLY_SPEED: float = 10.8
const CREATIVE_FLY_VERT_SPEED: float = 7.5
const BASE_FOV: float = 75.0
const SPRINT_FOV: float = 83.0
const BASE_EYE_HEIGHT: float = 1.35
const FIRST_PERSON_EYE_HEIGHT: float = 1.58
const SNEAK_EYE_DROP: float = 0.24
const ACTION_SWING_DURATION: float = 0.24
const HOLD_PLACE_INTERVAL: float = 0.20
const MINING_FX_INTERVAL: float = 0.20
const MINING_SWING_INTERVAL: float = 0.24
# Fallback constants when step_player_kinematics is unavailable (authoritative 1:1 MC math runs in voxel-core).
const JUMP_VELOCITY: float = 9.28
const GRAVITY: float = 32.0
const WADE_SPEED_FACTOR: float = 0.65
const WADE_HOP_VELOCITY: float = 8.6
const SWIM_SPEED_FACTOR: float = 0.55
const SWIM_UP_SPEED: float = 3.6
const SWIM_DOWN_SPEED: float = 3.4
const SHORE_MANTLE_VELOCITY: float = 9.1
const SWIM_HORIZ_ACCEL: float = 16.0
const SWIM_HORIZ_DRAG: float = 10.0
const SWIM_FLOAT_DEPTH: float = 1.15
const SWIM_SURFACE_CAP_DEPTH: float = 0.98
# Jump forgiveness: a press shortly before landing, or shortly after walking off
# an edge, still jumps.
const JUMP_BUFFER_TIME: float = 0.15
const COYOTE_TIME: float = 0.1
const MOUSE_SENSITIVITY: float = 0.0025
const THIRD_PERSON_PITCH_DEG: float = -38.0
const THIRD_PERSON_DISTANCE: float = 7.5
# Terrain has no physics colliders (RID renderer), so the SpringArm3D cannot see it;
# the arm length is driven by a voxel raycast instead.
const CAMERA_COLLISION_MARGIN: float = 0.3
const CAMERA_HIDE_BODY_DISTANCE: float = 0.9
const MODEL_TURN_SPEED: float = 14.0
const REACH_DISTANCE: float = 6.5
const ORBIT_DRAG_THRESHOLD_PX: float = 5.0
const PLAYER_COLLIDER_WIDTH: float = 0.7
const PLAYER_COLLIDER_HEIGHT: float = 1.75

var is_first_person: bool = false
var selected_hotbar_index: int = 0
var hotbar_items: Array[String] = ["", "", "", "", "", "", "", "", ""]

var _yaw: float = 0.0
var _pitch: float = deg_to_rad(THIRD_PERSON_PITCH_DEG)
var _third_person_pitch: float = deg_to_rad(THIRD_PERSON_PITCH_DEG)
var _first_person_pitch: float = 0.0
var _spring_arm: SpringArm3D
var _camera: Camera3D
var _fp_hand: Node3D
var _hero_sprite: Sprite3D
var _hero_model_holder: Node3D
var _hero_model_root: Node3D
var _voxel_cursor: Node3D
var _world_node: Node
var _world_controller: Node
var _walk_phase: float = 0.0
var _idle_time: float = 0.0
var _move_weight: float = 0.0
var _player_height: float = 1.8
var _footstep_dist: float = 0.0
var _footstep_cooldown: float = 0.0
var _attack_anim_timer: float = 0.0
var _action_swing_timer: float = 0.0
var _land_impact: float = 0.0
var _jump_stretch: float = 0.0
var _hit_stop_timer: float = 0.0
var _hit_stop_ms: float = 48.0
var _screen_shake_strength: float = 0.14
var _shake_trauma: float = 0.0
var _camera_damping: float = 14.0
var _dof_in_dialogue_enabled: bool = true
var _dof_blur_amount: float = 0.08
var _dialogue_dof_active: bool = false
var _dof_current_blur: float = 0.0
var _cam_attrs: CameraAttributesPractical = null
var _step_right_foot: bool = false
var _on_ground: bool = false
var _last_synced_pos: Vector3 = Vector3.INF
var _prev_physics_pos: Vector3 = Vector3.ZERO
var _curr_physics_pos: Vector3 = Vector3.ZERO
var _cam_follow_y: float = 0.0
var _cam_follow_initialized: bool = false
var _eye_height: float = BASE_EYE_HEIGHT
var _is_sprinting: bool = false
var _is_sneaking: bool = false
var _double_tap_sprinting: bool = false
var _last_forward_tap_time: float = -10.0
var _actual_horiz_speed: float = 0.0
var _last_move_input: Vector2 = Vector2.ZERO
var _last_wants_jump_held: bool = false
var _last_wants_swim_down: bool = false
var _head_target_yaw: float = 0.0
var _head_target_pitch: float = 0.0
var _ui_blocking: bool = false
var _move_speed: float = MOVE_SPEED
var _current_player_sprite: String = "hero"
var _current_player_visual_type: String = "sprite_2d"
var _current_player_model: String = "hero"
var _latest_entities: Array = []
var _audio_manager: Node
var _jump_buffer: float = 0.0
var _coyote_timer: float = 0.0
var _camera_distance: float = THIRD_PERSON_DISTANCE
var _camera_too_close: bool = false
var _model_world_yaw: float = PI
var _model_target_yaw: float = PI
var _rmb_down: bool = false
var _rmb_dragging: bool = false
var _rmb_drag_accum: float = 0.0
var _rmb_held_fp: bool = false
var _rmb_hold_time: float = 0.0
var _rmb_place_cooldown: float = 0.0
var _rmb_hold_placed: bool = false
var _lmb_held: bool = false
var _mining_active: bool = false
var _mining_target: Vector3i = Vector3i.ZERO
var _mining_prev_grounded: bool = true
var _mining_prev_underwater: bool = false
var _mining_fx_timer: float = 0.0
var _mining_swing_timer: float = 0.0
var _eyes_underwater: bool = false
var _mmb_down: bool = false
var _water_mode: String = "dry"
var _camera_underwater: bool = false
var _swim_stroke_timer: float = 0.0
var _shore_mantle_timer: float = 0.0
var _shore_mantle_cooldown: float = 0.0
var _last_horiz_collided: bool = false
var _game_mode: String = "survival"
var _player_hunger: int = 20
var _is_flying: bool = false
var _last_jump_tap_time: float = -10.0
var _eating_active: bool = false
var _eat_fx_timer: float = 0.0
var _hurt_tilt: float = 0.0
var _last_synced_grounded: bool = true
var _last_synced_flying: bool = false

func _ready() -> void:
	ControlBindings.load_bindings()
	_load_player_config()
	_setup_collision()
	_setup_hero_sprite()
	_setup_camera_rig()
	_audio_manager = get_node_or_null("../AudioManager")
	_voxel_cursor = get_node_or_null("../VoxelCursor")
	_build_cursor_wireframe()
	_world_node = get_node_or_null("../OurWorld")
	_world_controller = get_node_or_null("../WorldController")
	if _world_node != null and _world_node.has_signal("snapshot_updated"):
		_world_node.connect("snapshot_updated", Callable(self, "_on_snapshot_updated"))
	var hud := get_node_or_null("../HudLayer")
	if hud != null:
		if hud.has_signal("command_bar_toggled"):
			hud.connect("command_bar_toggled", Callable(self, "_on_command_bar_toggled"))
		if hud.has_signal("ui_blocking_changed"):
			hud.connect("ui_blocking_changed", Callable(self, "_on_command_bar_toggled"))
		if hud.has_signal("dialogue_focus_changed"):
			hud.connect("dialogue_focus_changed", Callable(self, "_on_dialogue_focus_changed"))
	call_deferred("_bind_visual_feel_profile")
	_apply_camera_mode()
	_reset_visual_interpolation()
	call_deferred("_snap_to_surface")

func _reset_visual_interpolation() -> void:
	_prev_physics_pos = global_position
	_curr_physics_pos = global_position
	_cam_follow_y = global_position.y + _eye_height
	_cam_follow_initialized = true
	if _hero_model_holder != null:
		_hero_model_holder.position = Vector3.ZERO
	if _spring_arm != null:
		_spring_arm.position = Vector3(0.0, _eye_height, 0.0)

func _snap_to_surface() -> void:
	if _world_node != null and _world_node.has_method("get_surface_height"):
		var sy: int = _world_node.get_surface_height(int(floor(global_position.x)), int(floor(global_position.z)))
		global_position.y = float(sy) + 1.5
	_reset_visual_interpolation()
	_sync_player_pos_to_sim(true)
	_sync_hotbar_from_snapshot()

func _sync_hotbar_from_snapshot() -> void:
	if _world_node == null or not _world_node.has_method("get_snapshot_json"):
		return
	var parsed = JSON.parse_string(_world_node.get_snapshot_json())
	if typeof(parsed) == TYPE_DICTIONARY:
		_apply_hotbar_from_dict(parsed)

func _apply_player_entry_dict(entry: Dictionary) -> void:
	if entry.has("move_speed"):
		_move_speed = float(entry.get("move_speed", MOVE_SPEED))
	if entry.has("height"):
		_player_height = maxf(0.4, float(entry.get("height", 1.8)))
	if entry.has("visual_type"):
		_current_player_visual_type = str(entry.get("visual_type", _current_player_visual_type))
	if entry.has("model") or entry.has("sprite"):
		_current_player_model = str(entry.get("model", entry.get("sprite", _current_player_model)))

func _load_player_config() -> void:
	var entities_path := ProjectSettings.globalize_path("res://../data/entities.json")
	if FileAccess.file_exists(entities_path):
		var f := FileAccess.open(entities_path, FileAccess.READ)
		if f != null:
			var parsed = JSON.parse_string(f.get_as_text())
			if typeof(parsed) == TYPE_ARRAY:
				for entry in parsed:
					if typeof(entry) == TYPE_DICTIONARY and str(entry.get("key", "")) == "player":
						_apply_player_entry_dict(entry)
						break
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	if not env_proj.is_empty():
		var proj_list_path := env_proj.path_join("entities.json")
		if FileAccess.file_exists(proj_list_path):
			var fl := FileAccess.open(proj_list_path, FileAccess.READ)
			if fl != null:
				var pl = JSON.parse_string(fl.get_as_text())
				if typeof(pl) == TYPE_ARRAY:
					for entry in pl:
						if typeof(entry) == TYPE_DICTIONARY and str(entry.get("key", "")).get_slice(":", str(entry.get("key", "")).get_slice_count(":") - 1) == "player":
							_apply_player_entry_dict(entry)
							break
		var proj_ent_path := env_proj.path_join("entities/player.json")
		if FileAccess.file_exists(proj_ent_path):
			var fp := FileAccess.open(proj_ent_path, FileAccess.READ)
			if fp != null:
				var pp = JSON.parse_string(fp.get_as_text())
				if typeof(pp) == TYPE_DICTIONARY:
					_apply_player_entry_dict(pp)

func _resolve_sprite_path(sprite_key: String) -> String:
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	if not env_proj.is_empty():
		var proj_path := env_proj.path_join("assets/sprites/%s.png" % sprite_key)
		if FileAccess.file_exists(proj_path):
			return proj_path
	return ProjectSettings.globalize_path("res://../assets/sprites/%s.png" % sprite_key)

func _apply_player_sprite(sprite_key: String) -> void:
	if sprite_key.is_empty() or sprite_key == _current_player_sprite or _hero_sprite == null:
		return
	var tex_path := _resolve_sprite_path(sprite_key)
	if FileAccess.file_exists(tex_path):
		var img := Image.load_from_file(tex_path)
		if img != null:
			_hero_sprite.texture = ImageTexture.create_from_image(img)
			_current_player_sprite = sprite_key

func _on_snapshot_updated(snapshot_json: String) -> void:
	var parsed = JSON.parse_string(snapshot_json)
	if typeof(parsed) != TYPE_DICTIONARY:
		return
	_apply_hotbar_from_dict(parsed)
	if parsed.has("entities") and typeof(parsed["entities"]) == TYPE_ARRAY:
		_latest_entities = parsed["entities"]
	if parsed.has("player_sprite") and typeof(parsed["player_sprite"]) == TYPE_STRING:
		_apply_player_sprite(parsed["player_sprite"])
	if parsed.has("player_visual_type") or parsed.has("player_model"):
		_apply_player_visual(str(parsed.get("player_visual_type", _current_player_visual_type)), str(parsed.get("player_model", _current_player_model)))
	if parsed.has("game_mode"):
		_game_mode = str(parsed.get("game_mode", "survival"))
		if _game_mode != "creative":
			_is_flying = false
	if parsed.has("player_hunger"):
		_player_hunger = int(parsed.get("player_hunger", 20))
	if parsed.has("player_knockback") and typeof(parsed["player_knockback"]) == TYPE_ARRAY:
		var kb: Array = parsed["player_knockback"]
		if kb.size() >= 3:
			velocity.x = float(kb[0])
			velocity.y = maxf(velocity.y, float(kb[1]))
			velocity.z = float(kb[2])
			_on_ground = false
			_hurt_tilt = 0.16
	if parsed.has("recent_combat_events") and typeof(parsed["recent_combat_events"]) == TYPE_ARRAY:
		for ev in parsed["recent_combat_events"]:
			var ev_kind := str(ev.get("kind", "")) if typeof(ev) == TYPE_DICTIONARY else str(ev)
			if ev_kind in ["entity_hit_player", "fall_damage", "drown_damage", "suffocate_damage", "starve_damage"]:
				_hurt_tilt = maxf(_hurt_tilt, 0.14)
			elif ev_kind == "food_eaten":
				_eating_active = false
				_eat_fx_timer = 0.0
				if _audio_manager != null and _audio_manager.has_method("play_sfx"):
					_audio_manager.play_sfx("interact_chime", -4.0)
			if ev_kind == "player_respawned" and parsed.has("player_pos"):
				var pp = parsed["player_pos"]
				if typeof(pp) == TYPE_ARRAY and pp.size() >= 3:
					teleport_to(Vector3(float(pp[0]), float(pp[1]), float(pp[2])))
				elif typeof(pp) == TYPE_DICTIONARY:
					teleport_to(Vector3(float(pp.get("x", 0.0)), float(pp.get("y", 0.0)), float(pp.get("z", 0.0))))
				break

func _apply_hotbar_from_dict(parsed: Dictionary) -> void:
	if not parsed.has("hotbar") or typeof(parsed["hotbar"]) != TYPE_ARRAY:
		return
	var hb: Array = parsed["hotbar"]
	for i in range(9):
		hotbar_items[i] = ""
		if i < hb.size() and typeof(hb[i]) == TYPE_DICTIONARY:
			var raw_key = hb[i].get("item_key", null)
			var count := int(hb[i].get("count", 0))
			if typeof(raw_key) == TYPE_STRING and not raw_key.is_empty() and count > 0:
				hotbar_items[i] = raw_key
	_sync_fp_hand_item(false)

func _setup_collision() -> void:
	if get_node_or_null("CollisionShape3D") == null:
		var col := CollisionShape3D.new()
		var shape := CapsuleShape3D.new()
		shape.radius = 0.35
		shape.height = 1.6
		col.shape = shape
		col.position = Vector3(0, 0.8, 0)
		add_child(col)

func _setup_hero_sprite() -> void:
	_hero_sprite = Sprite3D.new()
	_hero_sprite.name = "HeroSprite"
	_hero_sprite.billboard = BaseMaterial3D.BILLBOARD_FIXED_Y
	_hero_sprite.texture_filter = BaseMaterial3D.TEXTURE_FILTER_NEAREST
	_hero_sprite.pixel_size = 0.055
	_hero_sprite.position = Vector3(0, 0.66, 0)
	var tex_path := _resolve_sprite_path("hero")
	var img: Image = null
	if FileAccess.file_exists(tex_path):
		img = Image.load_from_file(tex_path)
	if img == null:
		img = Image.create(16, 24, false, Image.FORMAT_RGBA8)
		img.fill(Color(0.95, 0.72, 0.28, 1.0))
	_hero_sprite.texture = ImageTexture.create_from_image(img)
	add_child(_hero_sprite)

	_hero_model_holder = Node3D.new()
	_hero_model_holder.name = "HeroModelHolder"
	_hero_model_holder.rotation.y = PI
	_hero_model_holder.visible = false
	add_child(_hero_model_holder)
	_apply_player_visual(_current_player_visual_type, _current_player_model)

func _apply_player_visual(visual_type: String, model_key: String) -> void:
	if _hero_model_holder == null or _hero_sprite == null:
		return
	var wants_3d := visual_type == "voxel_model" or visual_type == "model_3d"
	if wants_3d and not model_key.is_empty():
		if _fp_hand != null and _fp_hand.has_method("refresh_arm_palette"):
			_fp_hand.call("refresh_arm_palette", model_key)
		if model_key != _current_player_model or visual_type != _current_player_visual_type or _hero_model_root == null:
			_current_player_model = model_key
			_current_player_visual_type = visual_type
			if _hero_model_root != null:
				_hero_model_root.queue_free()
				_hero_model_root = null
			_hero_model_root = ModelLoader.load_model(model_key)
			if _hero_model_root != null:
				_hero_model_holder.add_child(_hero_model_root)
		if _hero_model_root != null:
			_hero_model_holder.visible = _body_visible()
			_hero_sprite.visible = false
			return
	_current_player_visual_type = visual_type
	_hero_model_holder.visible = false
	_hero_sprite.visible = _body_visible()

func _body_visible() -> bool:
	return not is_first_person and not _camera_too_close

func _setup_camera_rig() -> void:
	_spring_arm = SpringArm3D.new()
	_spring_arm.name = "CameraSpringArm"
	_spring_arm.position = Vector3(0, 1.35, 0)
	_spring_arm.spring_length = THIRD_PERSON_DISTANCE
	_spring_arm.rotation.x = deg_to_rad(THIRD_PERSON_PITCH_DEG)
	add_child(_spring_arm)

	_camera = Camera3D.new()
	_camera.name = "PlayerCamera"
	_camera.fov = BASE_FOV
	_camera.near = 0.03
	_camera.current = true
	if not DisplayServer.get_name().to_lower().contains("headless"):
		_cam_attrs = CameraAttributesPractical.new()
		_cam_attrs.dof_blur_far_enabled = false
		_cam_attrs.dof_blur_far_distance = 7.5
		_cam_attrs.dof_blur_far_transition = 5.0
		_cam_attrs.dof_blur_amount = 0.0
		_camera.attributes = _cam_attrs
	_spring_arm.add_child(_camera)

	_fp_hand = FirstPersonHandScript.new()
	_fp_hand.name = "FirstPersonHandView"
	_fp_hand.visible = false
	_camera.add_child(_fp_hand)

func get_first_person_hand() -> Node3D:
	return _fp_hand

func _sync_fp_hand_item(trigger_dip: bool = true) -> void:
	if _fp_hand == null or not _fp_hand.has_method("set_held_item"):
		return
	var idx := clampi(selected_hotbar_index, 0, hotbar_items.size() - 1)
	_fp_hand.call("set_held_item", hotbar_items[idx], trigger_dip)

func _build_cursor_wireframe() -> void:
	if _voxel_cursor == null:
		return
	if _voxel_cursor.get_child_count() > 0:
		return
	var box_mi := MeshInstance3D.new()
	var box_mesh := BoxMesh.new()
	box_mesh.size = Vector3(1.008, 1.008, 1.008)
	var box_mat := StandardMaterial3D.new()
	box_mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	box_mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	box_mat.cull_mode = BaseMaterial3D.CULL_DISABLED
	box_mat.albedo_color = Color(1.0, 0.93, 0.45, 0.14)
	box_mesh.material = box_mat
	box_mi.mesh = box_mesh
	box_mi.position = Vector3(0.5, 0.5, 0.5)
	_voxel_cursor.add_child(box_mi)

	var mi := MeshInstance3D.new()
	var im := ImmediateMesh.new()
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.albedo_color = Color(1.0, 0.95, 0.42, 0.98)
	im.surface_begin(Mesh.PRIMITIVE_LINES, mat)
	var lo := -0.006
	var hi := 1.006
	var corners := [
		Vector3(lo, lo, lo), Vector3(hi, lo, lo), Vector3(hi, lo, hi), Vector3(lo, lo, hi),
		Vector3(lo, hi, lo), Vector3(hi, hi, lo), Vector3(hi, hi, hi), Vector3(lo, hi, hi)
	]
	var edges := [
		[0, 1], [1, 2], [2, 3], [3, 0],
		[4, 5], [5, 6], [6, 7], [7, 4],
		[0, 4], [1, 5], [2, 6], [3, 7]
	]
	for e in edges:
		im.surface_add_vertex(corners[e[0]])
		im.surface_add_vertex(corners[e[1]])
	im.surface_end()
	mi.mesh = im
	_voxel_cursor.add_child(mi)
	_voxel_cursor.visible = false

func wants_captured_mouse() -> bool:
	return is_first_person and not _ui_blocking

func _sync_mouse_mode() -> void:
	if DisplayServer.get_name().to_lower().contains("headless"):
		return
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED if wants_captured_mouse() else Input.MOUSE_MODE_VISIBLE

func select_hotbar_slot(slot_idx: int) -> void:
	var clamped := clampi(slot_idx, 0, 8)
	if clamped != selected_hotbar_index:
		_stop_eating()
	selected_hotbar_index = clamped
	_sync_fp_hand_item(true)
	hotbar_selected.emit(clamped)
	if _audio_manager != null and _audio_manager.has_method("play_sfx"):
		_audio_manager.play_sfx("ui_click", -4.0)
	if _world_node != null and _world_node.has_method("send_command_json"):
		_world_node.send_command_json(JSON.stringify({"type": "select_hotbar", "slot": clamped}))

func _apply_orbit_delta(rel: Vector2) -> void:
	_yaw -= rel.x * MOUSE_SENSITIVITY
	var min_pitch := deg_to_rad(-88.0) if is_first_person else deg_to_rad(-85.0)
	var max_pitch := deg_to_rad(88.0) if is_first_person else deg_to_rad(75.0)
	_pitch = clamp(_pitch - rel.y * MOUSE_SENSITIVITY, min_pitch, max_pitch)
	if is_first_person:
		_first_person_pitch = _pitch
		if _fp_hand != null and _fp_hand.has_method("add_look_sway"):
			_fp_hand.call("add_look_sway", rel)
	else:
		_third_person_pitch = _pitch
	rotation.y = _yaw
	if _spring_arm != null:
		_spring_arm.rotation.x = _pitch

func get_camera_mode_name() -> String:
	return "第一人称" if is_first_person else "第三人称"

func toggle_camera_mode() -> void:
	set_first_person(not is_first_person)

func set_first_person(enabled: bool) -> void:
	if enabled == is_first_person:
		return
	if is_first_person:
		_first_person_pitch = _pitch
	else:
		_third_person_pitch = _pitch
	is_first_person = enabled
	_lmb_held = false
	_stop_mining()
	_stop_eating()
	_rmb_held_fp = false
	_rmb_down = false
	_rmb_dragging = false
	_rmb_drag_accum = 0.0
	_rmb_hold_time = 0.0
	_rmb_place_cooldown = 0.0
	_rmb_hold_placed = false
	_mmb_down = false
	if is_first_person:
		_pitch = clampf(_first_person_pitch, deg_to_rad(-88.0), deg_to_rad(88.0))
		_camera_too_close = false
	else:
		_pitch = clampf(_third_person_pitch, deg_to_rad(-85.0), deg_to_rad(75.0))
	_apply_camera_mode()
	if _audio_manager != null and _audio_manager.has_method("play_sfx"):
		_audio_manager.play_sfx("ui_click", -6.0)
	camera_mode_changed.emit(is_first_person)

func _on_command_bar_toggled(is_open: bool) -> void:
	_ui_blocking = is_open
	if is_open:
		_lmb_held = false
		_stop_mining()
		_stop_eating()
		_rmb_held_fp = false
		_rmb_down = false
		_rmb_dragging = false
		_rmb_drag_accum = 0.0
		_rmb_hold_time = 0.0
		_rmb_place_cooldown = 0.0
		_rmb_hold_placed = false
		_mmb_down = false
	_sync_mouse_mode()

func teleport_to(target: Vector3) -> void:
	global_position = target
	velocity = Vector3.ZERO
	_last_synced_pos = target
	_move_weight = 0.0
	_footstep_dist = 0.0
	_water_mode = "dry"
	_eyes_underwater = false
	_is_sprinting = false
	_is_sneaking = false
	_is_flying = false
	_double_tap_sprinting = false
	_actual_horiz_speed = 0.0
	_land_impact = 0.0
	_hurt_tilt = 0.0
	_shore_mantle_timer = 0.0
	_shore_mantle_cooldown = 0.0
	_last_horiz_collided = false
	_lmb_held = false
	_stop_mining()
	_stop_eating()
	_rmb_held_fp = false
	_rmb_down = false
	_rmb_dragging = false
	_rmb_drag_accum = 0.0
	_rmb_hold_time = 0.0
	_rmb_place_cooldown = 0.0
	_rmb_hold_placed = false
	_reset_visual_interpolation()
	_set_camera_underwater(false)

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseButton and not event.pressed:
		if event.button_index == MOUSE_BUTTON_LEFT:
			_lmb_held = false
			_stop_mining()
		elif event.button_index == MOUSE_BUTTON_MIDDLE:
			_mmb_down = false
		elif event.button_index == MOUSE_BUTTON_RIGHT:
			_stop_eating()
			if is_first_person:
				_rmb_held_fp = false
				_rmb_place_cooldown = 0.0
			else:
				var should_place := _rmb_down and not _rmb_dragging and not _rmb_hold_placed and not _ui_blocking
				_rmb_down = false
				_rmb_dragging = false
				_rmb_drag_accum = 0.0
				_rmb_hold_time = 0.0
				_rmb_place_cooldown = 0.0
				_rmb_hold_placed = false
				if should_place:
					_send_voxel_action(false)
			return
	elif not (event is InputEventMouseButton) and event.is_action_released("dig"):
		_lmb_held = false
		_stop_mining()

	if _ui_blocking:
		return

	if event is InputEventMouseMotion:
		if is_first_person and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
			_apply_orbit_delta(event.relative)
		elif not is_first_person:
			if _mmb_down:
				_apply_orbit_delta(event.relative)
			elif _rmb_down:
				_rmb_drag_accum += event.relative.length()
				if _rmb_drag_accum >= ORBIT_DRAG_THRESHOLD_PX:
					_rmb_dragging = true
					_stop_eating()
				if _rmb_dragging:
					_apply_orbit_delta(event.relative)

	if event.is_action_pressed("move_forward") and not event.is_echo():
		var now_s := Time.get_ticks_msec() * 0.001
		if now_s - _last_forward_tap_time <= DOUBLE_TAP_SPRINT_WINDOW:
			_double_tap_sprinting = true
		_last_forward_tap_time = now_s

	if event.is_action_pressed("jump") and not event.is_echo():
		if _game_mode == "creative":
			var now_j := Time.get_ticks_msec() * 0.001
			if now_j - _last_jump_tap_time <= DOUBLE_TAP_FLY_WINDOW:
				_is_flying = not _is_flying
				velocity.y = 0.0
				_on_ground = false
				_last_jump_tap_time = -10.0
			else:
				_last_jump_tap_time = now_j

	if ControlBindings.is_toggle_camera_pressed(event):
		toggle_camera_mode()
		var vp := get_viewport()
		if vp != null:
			vp.set_input_as_handled()
		return

	if event.is_action_pressed("toggle_craft"):
		craft_toggled.emit()

	if InputMap.has_action("drop_item"):
		if event.is_action_pressed("drop_item") and not event.is_echo():
			_handle_drop_item(Input.is_key_pressed(KEY_CTRL))
	elif event is InputEventKey and event.pressed and not event.echo and event.keycode == KEY_Q:
		_handle_drop_item(Input.is_key_pressed(KEY_CTRL))

	if event.is_action_pressed("save_world"):
		if _world_node != null and _world_node.has_method("save_all_dirty"):
			if _world_node.save_all_dirty():
				world_saved.emit()

	for i in range(9):
		if event.is_action_pressed("hotbar_%d" % (i + 1)):
			select_hotbar_slot(i)

	if event is InputEventMouseButton and event.pressed:
		if event.button_index == MOUSE_BUTTON_WHEEL_UP:
			select_hotbar_slot((selected_hotbar_index + 8) % 9)
		elif event.button_index == MOUSE_BUTTON_WHEEL_DOWN:
			select_hotbar_slot((selected_hotbar_index + 1) % 9)
		elif event.button_index == MOUSE_BUTTON_MIDDLE:
			_mmb_down = true
		elif event.button_index == MOUSE_BUTTON_LEFT:
			if is_first_person and Input.mouse_mode != Input.MOUSE_MODE_CAPTURED and not DisplayServer.get_name().to_lower().contains("headless"):
				_sync_mouse_mode()
			elif not is_first_person or Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
				_handle_left_click()
		elif event.button_index == MOUSE_BUTTON_RIGHT:
			if is_first_person:
				if Input.mouse_mode != Input.MOUSE_MODE_CAPTURED and not DisplayServer.get_name().to_lower().contains("headless"):
					_sync_mouse_mode()
				elif Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
					if _can_eat_selected_item():
						_start_eating()
					else:
						_rmb_held_fp = true
						_rmb_place_cooldown = HOLD_PLACE_INTERVAL
						_send_voxel_action(false)
			else:
				_rmb_down = true
				_rmb_dragging = false
				_rmb_drag_accum = 0.0
				_rmb_hold_time = 0.0
				_rmb_place_cooldown = 0.0
				_rmb_hold_placed = false
				if _can_eat_selected_item():
					_start_eating()
					_rmb_hold_placed = true
	elif not (event is InputEventMouseButton):
		if event.is_action_pressed("dig") and not event.is_echo():
			_handle_left_click()
		elif event.is_action_pressed("place") and not event.is_echo():
			_send_voxel_action(false)
		elif event.is_action_pressed("interact") and not event.is_echo():
			_handle_interact()

func _apply_camera_mode() -> void:
	if _spring_arm == null:
		return
	var base_eye := FIRST_PERSON_EYE_HEIGHT if is_first_person else BASE_EYE_HEIGHT
	_eye_height = base_eye - (SNEAK_EYE_DROP if _is_sneaking else 0.0)
	if is_first_person:
		_spring_arm.spring_length = 0.0
		_spring_arm.rotation.x = _pitch
		_spring_arm.position = Vector3(0.0, _eye_height, 0.0)
		_camera_too_close = false
		_hero_sprite.visible = false
		if _hero_model_holder != null:
			_hero_model_holder.visible = false
	else:
		_spring_arm.rotation.x = _pitch
		_spring_arm.position = Vector3(0.0, _eye_height, 0.0)
		_camera_distance = THIRD_PERSON_DISTANCE
		_spring_arm.spring_length = _desired_camera_distance()
		_camera_distance = _spring_arm.spring_length
		_camera_too_close = _camera_distance < CAMERA_HIDE_BODY_DISTANCE
		_model_world_yaw = _yaw + PI
		_model_target_yaw = _model_world_yaw
		_apply_player_visual(_current_player_visual_type, _current_player_model)
	_cam_follow_y = global_position.y + _eye_height
	_cam_follow_initialized = true
	if _fp_hand != null:
		_sync_fp_hand_item(false)
		_fp_hand.visible = is_first_person
	_sync_mouse_mode()

func _trigger_action_swing() -> void:
	_action_swing_timer = ACTION_SWING_DURATION
	_attack_anim_timer = ACTION_SWING_DURATION

func _bind_visual_feel_profile() -> void:
	var venv: Node = null
	if _world_controller != null and _world_controller.has_method("get_visual_env"):
		venv = _world_controller.call("get_visual_env")
	elif get_parent() != null:
		venv = get_parent().get_node_or_null("VisualEnvironmentController")
	if venv != null:
		if venv.has_signal("profile_applied"):
			var cb := Callable(self, "apply_visual_profile")
			if not venv.is_connected("profile_applied", cb):
				venv.connect("profile_applied", cb)
		if venv.has_method("get_profile"):
			apply_visual_profile(venv.call("get_profile"))


func apply_visual_profile(profile: Dictionary) -> void:
	var cf: Dictionary = profile.get("character_and_feel", {})
	_hit_stop_ms = clampf(float(cf.get("hit_stop_ms", 48.0)), 0.0, 150.0)
	_screen_shake_strength = clampf(float(cf.get("screen_shake_strength", 0.14)), 0.0, 1.0)
	_camera_damping = clampf(float(cf.get("camera_damping", 14.0)), 2.0, 40.0)
	_dof_in_dialogue_enabled = bool(cf.get("dof_in_dialogue_enabled", true))
	_dof_blur_amount = clampf(float(cf.get("dof_blur_amount", 0.08)), 0.0, 0.5)


func _on_dialogue_focus_changed(active: bool) -> void:
	_dialogue_dof_active = active


## Client-side presentation-only hit stop + subtle camera impulse (never freezes 20 TPS simulation).
func trigger_hit_stop(intensity: float = 1.0) -> void:
	var dur_s := (_hit_stop_ms * 0.001) * clampf(intensity, 0.25, 1.4)
	if dur_s > 0.001:
		_hit_stop_timer = maxf(_hit_stop_timer, dur_s)
	_shake_trauma = clampf(_shake_trauma + 0.65 * clampf(intensity, 0.2, 1.2), 0.0, 1.0)


func is_hit_stop_active() -> bool:
	return _hit_stop_timer > 0.0


func _process(delta: float) -> void:
	var anim_dt := delta
	if _hit_stop_timer > 0.0:
		_hit_stop_timer = maxf(0.0, _hit_stop_timer - delta)
		anim_dt = 0.0
	_idle_time += anim_dt
	if _land_impact > 0.0:
		_land_impact = maxf(0.0, _land_impact - anim_dt * 6.5)
	if _jump_stretch > 0.0:
		_jump_stretch = maxf(0.0, _jump_stretch - anim_dt * 7.5)
	if _action_swing_timer > 0.0:
		_action_swing_timer = maxf(0.0, _action_swing_timer - anim_dt)
	if _attack_anim_timer > 0.0:
		_attack_anim_timer = maxf(0.0, _attack_anim_timer - anim_dt)
	if _shake_trauma > 0.0:
		_shake_trauma = maxf(0.0, _shake_trauma - delta * 4.2)

	var alpha := clampf(Engine.get_physics_interpolation_fraction(), 0.0, 1.0)
	var interp_pos := _prev_physics_pos.lerp(_curr_physics_pos, alpha)
	var visual_offset := interp_pos - global_position
	var base_eye := FIRST_PERSON_EYE_HEIGHT if is_first_person else BASE_EYE_HEIGHT
	var target_eye := base_eye - (SNEAK_EYE_DROP if _is_sneaking else 0.0)
	_eye_height = lerpf(_eye_height, target_eye, 1.0 - exp(-16.0 * delta))

	if _spring_arm != null:
		if is_first_person:
			_cam_follow_y = interp_pos.y + _eye_height
			_spring_arm.position = visual_offset + Vector3(0.0, _eye_height, 0.0)
		else:
			var desired_y := interp_pos.y + _eye_height
			if not _cam_follow_initialized:
				_cam_follow_y = desired_y
				_cam_follow_initialized = true
			else:
				_cam_follow_y = lerpf(_cam_follow_y, desired_y, 1.0 - exp(-_camera_damping * delta))
				_cam_follow_y = clampf(_cam_follow_y, desired_y - 0.55, desired_y + 0.55)
			_spring_arm.position = Vector3(visual_offset.x, _cam_follow_y - global_position.y, visual_offset.z)

	if _camera != null:
		var wants_sprint_fov := _is_sprinting and _actual_horiz_speed > _move_speed * 0.6
		var target_fov := SPRINT_FOV if wants_sprint_fov else BASE_FOV
		_camera.fov = lerpf(_camera.fov, target_fov, 1.0 - exp(-10.0 * delta))
		if _hurt_tilt > 0.0:
			_hurt_tilt = move_toward(_hurt_tilt, 0.0, delta * 0.85)
		var shake_amp := _shake_trauma * _shake_trauma * _screen_shake_strength
		var shake_roll := sin(Time.get_ticks_msec() * 0.055) * shake_amp * 0.25 if shake_amp > 0.0005 else 0.0
		var shake_off := Vector3(
			sin(Time.get_ticks_msec() * 0.071) * shake_amp * 0.16,
			cos(Time.get_ticks_msec() * 0.089) * shake_amp * 0.14,
			0.0
		) if shake_amp > 0.0005 else Vector3.ZERO
		_camera.h_offset = shake_off.x
		_camera.v_offset = shake_off.y
		_camera.rotation.z = _hurt_tilt + shake_roll
		if _cam_attrs != null:
			var want_dof := _dialogue_dof_active and _dof_in_dialogue_enabled
			var target_blur := _dof_blur_amount if want_dof else 0.0
			_dof_current_blur = lerpf(_dof_current_blur, target_blur, 1.0 - exp(-8.0 * delta))
			_cam_attrs.dof_blur_far_enabled = _dof_current_blur > 0.004
			_cam_attrs.dof_blur_amount = _dof_current_blur

	_update_camera_collision(delta)
	_update_head_look_and_body_follow(interp_pos)
	_update_model_facing(delta)

	var active_swing_amp := 0.42 if _is_sneaking else (0.92 if _is_sprinting else 0.72)
	var actually_moving := _actual_horiz_speed > 0.05
	if _water_mode == "deep":
		var swim_active := actually_moving or _last_move_input.length() > 0.01 or _last_wants_jump_held or _last_wants_swim_down
		_move_weight = move_toward(_move_weight, 1.0 if swim_active else 0.0, delta * 8.0)
	elif actually_moving:
		_walk_phase = ModelLoader.advance_walk_phase_for_model(
			_walk_phase,
			_actual_horiz_speed * delta,
			_hero_model_root,
			_player_height,
			active_swing_amp
		)
		var eff_ref_speed := _move_speed * SNEAK_SPEED_FACTOR if _is_sneaking else (
			_move_speed * SPRINT_SPEED_FACTOR if _is_sprinting else (
				_move_speed * WADE_SPEED_FACTOR if _water_mode == "shallow" else _move_speed
			)
		)
		var speed_ratio := clampf(_actual_horiz_speed / maxf(eff_ref_speed, 0.1), 0.15, 1.0)
		var target_weight := speed_ratio if _on_ground else speed_ratio * 0.55
		_move_weight = move_toward(_move_weight, target_weight, delta * 14.0)
	else:
		_move_weight = move_toward(_move_weight, 0.0, delta * 12.0)

	if _hero_model_holder != null:
		_hero_model_holder.position = visual_offset
	if _hero_sprite != null:
		var sprite_y := 0.66 + (sin(_idle_time * 3.5) * 0.05 if _water_mode == "deep" else absf(sin(_walk_phase)) * 0.07 * _move_weight)
		if _is_sneaking:
			sprite_y -= 0.12
		_hero_sprite.position = Vector3(visual_offset.x, visual_offset.y + sprite_y, visual_offset.z)

	var swing_prog := (1.0 - (_action_swing_timer / ACTION_SWING_DURATION)) if _action_swing_timer > 0.0 else 0.0
	if _hero_model_root != null and _hero_model_holder != null and _hero_model_holder.visible:
		var anim_override := ""
		var airborne_for_anim := not _on_ground
		if _water_mode == "deep":
			airborne_for_anim = false
			anim_override = "swim" if (_last_move_input.length() > 0.01 or _actual_horiz_speed > 0.35 or _last_wants_jump_held or _last_wants_swim_down) else "tread"
		elif _water_mode == "shallow":
			airborne_for_anim = false
			anim_override = "wade"
		ModelLoader.animate_model(
			_hero_model_root,
			_idle_time,
			_move_weight > 0.01,
			_attack_anim_timer > 0.0,
			false,
			_walk_phase,
			_move_weight,
			anim_override,
			airborne_for_anim,
			velocity.y,
			anim_dt,
			{
				"is_sprinting": _is_sprinting,
				"is_sneaking": _is_sneaking,
				"swing_progress": swing_prog,
				"land_impact": _land_impact,
				"jump_stretch": _jump_stretch,
				"head_yaw": _head_target_yaw,
				"head_pitch": _head_target_pitch,
			}
		)

	if _fp_hand != null and _fp_hand.has_method("update_view"):
		_fp_hand.call(
			"update_view",
			anim_dt,
			is_first_person,
			_idle_time,
			_walk_phase,
			_move_weight,
			_is_sprinting,
			_is_sneaking,
			swing_prog,
			_eating_active,
			velocity.y
		)

	_update_voxel_cursor()

func _update_head_look_and_body_follow(interp_pos: Vector3) -> void:
	if is_first_person or _ui_blocking or _is_mouse_over_hud() or _camera == null:
		_head_target_yaw = 0.0
		_head_target_pitch = 0.0
		return
	var ray := _get_aim_ray()
	if ray.is_empty():
		return
	var origin: Vector3 = ray["origin"]
	var dir: Vector3 = ray["dir"]
	var aim_point := origin + dir * 10.0
	var vhit := _get_target_voxel()
	if not vhit.is_empty():
		var vp: Vector3i = vhit["pos"]
		aim_point = Vector3(float(vp.x) + 0.5, float(vp.y) + 0.5, float(vp.z) + 0.5)
	var head_pos := interp_pos + Vector3(0.0, _eye_height + 0.12, 0.0)
	var to_target := aim_point - head_pos
	var horiz_len := Vector2(to_target.x, to_target.z).length()
	if horiz_len < 0.05:
		return
	var aim_yaw := atan2(to_target.x, to_target.z)
	var aim_pitch := -atan2(to_target.y, maxf(horiz_len, 0.15))
	var rel_yaw := wrapf(aim_yaw - _model_world_yaw, -PI, PI)
	if _last_move_input.length() <= 0.01 and _actual_horiz_speed < 0.15:
		# Minecraft head-then-body lazy follow while standing still.
		if absf(rel_yaw) > 0.85:
			_model_target_yaw = aim_yaw - signf(rel_yaw) * 0.70
		_head_target_yaw = clampf(rel_yaw, -0.90, 0.90)
		_head_target_pitch = clampf(aim_pitch, -0.50, 0.45)
	else:
		_head_target_yaw = clampf(rel_yaw, -0.60, 0.60)
		_head_target_pitch = clampf(aim_pitch, -0.40, 0.35)

# Pull the third-person camera in front of any voxel between it and the player,
# otherwise it ends up inside terrain and back-face culling makes hills look see-through.
func _update_camera_collision(delta: float) -> void:
	if _spring_arm == null or is_first_person:
		return
	var target := _desired_camera_distance()
	if target < _camera_distance:
		_camera_distance = target
	else:
		_camera_distance = lerpf(_camera_distance, target, 1.0 - exp(-8.0 * delta))
	_spring_arm.spring_length = _camera_distance
	var too_close := _camera_distance < CAMERA_HIDE_BODY_DISTANCE
	if too_close != _camera_too_close:
		_camera_too_close = too_close
		_apply_player_visual(_current_player_visual_type, _current_player_model)

func _desired_camera_distance() -> float:
	if _spring_arm == null or _world_node == null or not _world_node.has_method("raycast_voxel"):
		return THIRD_PERSON_DISTANCE
	var origin := _spring_arm.global_position
	# SpringArm3D places its children along its local +Z axis.
	var back := _spring_arm.global_transform.basis.z.normalized()
	var hit: Dictionary = _world_node.raycast_voxel(origin.x, origin.y, origin.z, back.x, back.y, back.z, THIRD_PERSON_DISTANCE + CAMERA_COLLISION_MARGIN)
	if not hit.get("hit", false):
		return THIRD_PERSON_DISTANCE
	return clampf(_ray_hit_distance(origin, back, hit) - CAMERA_COLLISION_MARGIN, 0.0, THIRD_PERSON_DISTANCE)

# Distance along the ray to the voxel face that was hit (face plane on the normal axis).
func _ray_hit_distance(origin: Vector3, dir: Vector3, hit: Dictionary) -> float:
	var voxel := Vector3(float(hit.get("x", 0)), float(hit.get("y", 0)), float(hit.get("z", 0)))
	var normal := Vector3(float(hit.get("nx", 0)), float(hit.get("ny", 0)), float(hit.get("nz", 0)))
	for axis in range(3):
		if normal[axis] != 0.0 and absf(dir[axis]) > 0.000001:
			var plane: float = voxel[axis] + (1.0 if normal[axis] > 0.0 else 0.0)
			return maxf(0.0, (plane - origin[axis]) / dir[axis])
	return 0.0

# The body follows the camera yaw, so the model keeps its own world-space facing and
# turns toward the walk direction instead of strafing/moonwalking.
func _update_model_facing(delta: float) -> void:
	if _hero_model_holder == null:
		return
	_model_world_yaw = lerp_angle(_model_world_yaw, _model_target_yaw, 1.0 - exp(-MODEL_TURN_SPEED * delta))
	_hero_model_holder.rotation.y = wrapf(_model_world_yaw - _yaw, -PI, PI)

func _face_camera_forward() -> void:
	_model_target_yaw = _yaw + PI

func _face_world_point(world_pos: Vector3) -> void:
	if is_first_person:
		_face_camera_forward()
		return
	var dx := world_pos.x - global_position.x
	var dz := world_pos.z - global_position.z
	if dx * dx + dz * dz > 0.0004:
		_model_target_yaw = atan2(dx, dz)
	else:
		_face_camera_forward()

static func classify_water_mode(feet_water: bool, eyes_water: bool, depth: int, submersion: float) -> String:
	if eyes_water or (depth >= 2 and submersion >= 0.80):
		return "deep"
	if feet_water and submersion >= 0.12:
		return "shallow"
	return "dry"

func _is_water_block_at(wx: int, wy: int, wz: int) -> bool:
	if _world_node == null or not _world_node.has_method("get_block_key_at"):
		return false
	var bkey: String = str(_world_node.get_block_key_at(wx, wy, wz))
	return bkey == "water" or bkey.ends_with(":water")

func _sample_water_state() -> Dictionary:
	var fx := int(floor(global_position.x))
	var fz := int(floor(global_position.z))
	var feet_y := int(floor(global_position.y + 0.12))
	var mid_y := int(floor(global_position.y + 0.90))
	var eyes_y := int(floor(global_position.y + 1.50))
	var feet_w := _is_water_block_at(fx, feet_y, fz)
	var mid_w := _is_water_block_at(fx, mid_y, fz)
	var eyes_w := _is_water_block_at(fx, eyes_y, fz)
	if not feet_w and not mid_w and not eyes_w:
		return {"mode": "dry", "depth": 0, "surface_y": global_position.y, "submersion": 0.0, "eyes_water": false}
	var seed_top := eyes_y if eyes_w else (mid_y if mid_w else feet_y)
	var top_y := seed_top
	for _i in range(6):
		if _is_water_block_at(fx, top_y + 1, fz):
			top_y += 1
		else:
			break
	var seed_bot := feet_y if feet_w else (mid_y if mid_w else eyes_y)
	var bot_y := seed_bot
	for _j in range(4):
		if _is_water_block_at(fx, bot_y - 1, fz):
			bot_y -= 1
		else:
			break
	var depth := (top_y - bot_y) + 1
	var surface_y := float(top_y + 1)
	var submersion := maxf(0.0, surface_y - global_position.y)
	var mode := classify_water_mode(feet_w, eyes_w, depth, submersion)
	return {
		"mode": mode,
		"depth": depth,
		"surface_y": surface_y,
		"submersion": submersion,
		"eyes_water": eyes_w,
	}

func _set_camera_underwater(val: bool) -> void:
	if _camera_underwater == val:
		return
	_camera_underwater = val
	underwater_changed.emit(val)

func _update_camera_underwater() -> void:
	var probe := global_position + Vector3(0.0, 1.5, 0.0)
	if _camera != null and is_inside_tree():
		probe = _camera.global_position
	var sub := _is_water_block_at(int(floor(probe.x)), int(floor(probe.y)), int(floor(probe.z)))
	_set_camera_underwater(sub)

func _is_swim_down_pressed() -> bool:
	if _ui_blocking:
		return false
	if InputMap.has_action("swim_down") and Input.is_action_pressed("swim_down"):
		return true
	return Input.is_key_pressed(KEY_SHIFT)

func _is_sneak_pressed() -> bool:
	if _ui_blocking:
		return false
	if InputMap.has_action("sneak") and Input.is_action_pressed("sneak"):
		return true
	return Input.is_key_pressed(KEY_SHIFT)

func _is_sprint_pressed() -> bool:
	if _ui_blocking:
		return false
	if InputMap.has_action("sprint") and Input.is_action_pressed("sprint"):
		return true
	return Input.is_key_pressed(KEY_CTRL)

func _step_deep_water_movement(
	delta: float,
	input_dir: Vector2,
	move_dir: Vector3,
	is_moving: bool,
	wants_jump_held: bool,
	wants_swim_down: bool,
	surface_y: float
) -> void:
	# Deep water (>=2 blocks): disable normal jump, float/swim with buoyancy.
	_coyote_timer = 0.0
	_jump_buffer = 0.0
	var swim_speed := _move_speed * SWIM_SPEED_FACTOR
	if is_moving:
		velocity.x = move_toward(velocity.x, move_dir.x * swim_speed, SWIM_HORIZ_ACCEL * delta)
		velocity.z = move_toward(velocity.z, move_dir.z * swim_speed, SWIM_HORIZ_ACCEL * delta)
		if abs(input_dir.x) > 0.1:
			_hero_sprite.flip_h = input_dir.x < 0.0
		_model_target_yaw = _yaw + atan2(input_dir.x, input_dir.y)
	else:
		velocity.x = move_toward(velocity.x, 0.0, SWIM_HORIZ_DRAG * delta)
		velocity.z = move_toward(velocity.z, 0.0, SWIM_HORIZ_DRAG * delta)

	if _shore_mantle_timer > 0.0:
		velocity.y -= GRAVITY * delta
	elif wants_jump_held and is_moving and _last_horiz_collided and _shore_mantle_cooldown <= 0.0 and global_position.y + 1.35 >= surface_y:
		# Minecraft-style shore mantle: boost out onto a 1-block bank when pressing Space + direction into shore.
		velocity.y = SHORE_MANTLE_VELOCITY
		_shore_mantle_timer = 0.38
		_shore_mantle_cooldown = 0.50
		_on_ground = false
		if _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.play_sfx("water_splash", -5.0)
	elif wants_jump_held:
		var max_surface_y := surface_y - SWIM_SURFACE_CAP_DEPTH
		if global_position.y < max_surface_y:
			velocity.y = move_toward(velocity.y, SWIM_UP_SPEED, 16.0 * delta)
		else:
			var bob_cap := (max_surface_y - global_position.y) * 6.0
			velocity.y = move_toward(velocity.y, bob_cap, 18.0 * delta)
	elif wants_swim_down:
		velocity.y = move_toward(velocity.y, -SWIM_DOWN_SPEED, 16.0 * delta)
	else:
		var target_float_y := surface_y - SWIM_FLOAT_DEPTH
		if global_position.y >= target_float_y - 0.55:
			var wave_y := target_float_y + sin(_idle_time * 2.4) * 0.05
			var spring_vy := clampf((wave_y - global_position.y) * 5.2, -1.8, 2.6)
			velocity.y = move_toward(velocity.y, spring_vy, 10.0 * delta)
		else:
			# Deep underwater hover: damp vertical speed gently so stopping feels weightless.
			velocity.y = move_toward(velocity.y, 0.0, 9.0 * delta)

func _step_land_or_shallow_movement(
	delta: float,
	grounded: bool,
	input_dir: Vector2,
	move_dir: Vector3,
	is_moving: bool,
	wants_jump_held: bool
) -> void:
	if grounded:
		_coyote_timer = COYOTE_TIME
	else:
		_coyote_timer = maxf(0.0, _coyote_timer - delta)
	_jump_buffer = maxf(0.0, _jump_buffer - delta)
	if not _ui_blocking and Input.is_action_just_pressed("jump"):
		_jump_buffer = JUMP_BUFFER_TIME
	# Gravity is applied every tick, also when grounded: the Rust sweep only reports
	# on_ground when it blocks a downward move, so skipping gravity made on_ground
	# flip every other tick and swallowed about half of all jump presses.
	velocity.y -= GRAVITY * delta
	var wants_jump := _jump_buffer > 0.0 or wants_jump_held
	if wants_jump and _coyote_timer > 0.0 and not _ui_blocking:
		var is_shallow := _water_mode == "shallow"
		velocity.y = WADE_HOP_VELOCITY if is_shallow else JUMP_VELOCITY
		_on_ground = false
		_jump_buffer = 0.0
		_coyote_timer = 0.0
		if _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.play_sfx("water_splash" if is_shallow else "player_jump", -5.0 if is_shallow else -3.0)

	var target_speed := _move_speed
	if _water_mode == "shallow":
		target_speed = _move_speed * (SNEAK_SPEED_FACTOR if _is_sneaking else WADE_SPEED_FACTOR)
	elif _is_sneaking:
		target_speed = _move_speed * SNEAK_SPEED_FACTOR
	elif _is_sprinting:
		target_speed = _move_speed * SPRINT_SPEED_FACTOR

	var horiz := Vector2(velocity.x, velocity.z)
	var target_horiz := Vector2(move_dir.x, move_dir.z) * target_speed if is_moving else Vector2.ZERO
	var accel := (GROUND_ACCEL if is_moving else GROUND_DECEL) if grounded else (AIR_ACCEL if is_moving else AIR_DRAG)
	horiz = horiz.move_toward(target_horiz, accel * delta)
	velocity.x = horiz.x
	velocity.z = horiz.y
	if is_moving:
		if abs(input_dir.x) > 0.1:
			_hero_sprite.flip_h = input_dir.x < 0.0
		# Local move (x, 0, y) -> yaw whose rotated +Z (model front) points along it.
		_model_target_yaw = _yaw + atan2(input_dir.x, input_dir.y)

func _physics_process(delta: float) -> void:
	_prev_physics_pos = global_position
	var use_rust_kinematics := _world_node != null and _world_node.has_method("step_player_kinematics")
	var use_rust_aabb := _world_node != null and _world_node.has_method("move_player_aabb")
	var grounded := _on_ground if (use_rust_kinematics or use_rust_aabb) else is_on_floor()
	var prev_water_mode := _water_mode
	var water_info := _sample_water_state()
	_water_mode = str(water_info.get("mode", "dry"))
	_eyes_underwater = bool(water_info.get("eyes_water", false))
	var surface_y := float(water_info.get("surface_y", global_position.y))

	if prev_water_mode == "dry" and _water_mode != "dry":
		var entry_speed := absf(velocity.y)
		var splash_db := clampf(-10.0 + entry_speed * 0.7, -10.0, -2.0)
		if _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.play_sfx("water_splash", splash_db)
	if prev_water_mode != "deep" and _water_mode == "deep" and velocity.y < 0.0:
		velocity.y *= 0.35

	if _shore_mantle_timer > 0.0:
		_shore_mantle_timer = maxf(0.0, _shore_mantle_timer - delta)
	if _shore_mantle_cooldown > 0.0:
		_shore_mantle_cooldown = maxf(0.0, _shore_mantle_cooldown - delta)

	var input_dir := Vector2.ZERO
	if not _ui_blocking:
		if Input.is_action_pressed("move_forward"):
			input_dir.y -= 1.0
		if Input.is_action_pressed("move_back"):
			input_dir.y += 1.0
		if Input.is_action_pressed("move_left"):
			input_dir.x -= 1.0
		if Input.is_action_pressed("move_right"):
			input_dir.x += 1.0

	var forward_held := not _ui_blocking and Input.is_action_pressed("move_forward")
	if not forward_held:
		_double_tap_sprinting = false
	var can_sprint := (_game_mode == "creative") or (_player_hunger > 6)
	_is_sneaking = (not _is_flying) and _water_mode != "deep" and _is_sneak_pressed()
	if _is_sneaking or _water_mode != "dry" or _last_horiz_collided or not can_sprint:
		_double_tap_sprinting = false
	_is_sprinting = can_sprint and (not _is_sneaking) and _water_mode == "dry" and forward_held and (_is_sprint_pressed() or _double_tap_sprinting) and not _last_horiz_collided

	var move_dir := (transform.basis * Vector3(input_dir.x, 0.0, input_dir.y)).normalized()
	var is_moving := move_dir.length() > 0.01
	var wants_jump_held := not _ui_blocking and Input.is_action_pressed("jump")
	var wants_swim_down := _is_swim_down_pressed()
	_last_move_input = input_dir
	_last_wants_jump_held = wants_jump_held
	_last_wants_swim_down = wants_swim_down

	var prev_pos := global_position
	var pre_move_vy := velocity.y
	var collided_horiz := false

	if not _is_flying and _water_mode != "dry" and _world_node != null and _world_node.has_method("get_water_flow_at"):
		var wflow: Vector3 = _world_node.get_water_flow_at(global_position + Vector3(0.0, 0.2, 0.0))
		if wflow.length_squared() > 0.001:
			velocity.x += wflow.x * delta * 3.5
			velocity.z += wflow.z * delta * 3.5

	if _is_flying and _game_mode == "creative":
		var fly_spd := CREATIVE_FLY_SPEED * (1.35 if _is_sprinting else 1.0)
		velocity.x = move_toward(velocity.x, move_dir.x * fly_spd if is_moving else 0.0, 48.0 * delta)
		velocity.z = move_toward(velocity.z, move_dir.z * fly_spd if is_moving else 0.0, 48.0 * delta)
		var vert_target := 0.0
		if wants_jump_held:
			vert_target += CREATIVE_FLY_VERT_SPEED
		if wants_swim_down:
			vert_target -= CREATIVE_FLY_VERT_SPEED
		velocity.y = move_toward(velocity.y, vert_target, 42.0 * delta)
		if is_moving:
			if abs(input_dir.x) > 0.1:
				_hero_sprite.flip_h = input_dir.x < 0.0
			_model_target_yaw = _yaw + atan2(input_dir.x, input_dir.y)
		if use_rust_aabb:
			var res_fly: Dictionary = _world_node.move_player_aabb(global_position, PLAYER_COLLIDER_WIDTH, PLAYER_COLLIDER_HEIGHT, velocity * delta)
			global_position = res_fly.get("pos", global_position)
			_on_ground = bool(res_fly.get("on_ground", false))
			if bool(res_fly.get("collided_x", false)):
				velocity.x = 0.0
				collided_horiz = true
			if bool(res_fly.get("collided_y", false)):
				velocity.y = 0.0
			if bool(res_fly.get("collided_z", false)):
				velocity.z = 0.0
				collided_horiz = true
			if _on_ground and wants_swim_down:
				_is_flying = false
		else:
			move_and_slide()
			if is_on_floor() and wants_swim_down:
				_is_flying = false
	elif _water_mode == "deep":
		_step_deep_water_movement(delta, input_dir, move_dir, is_moving, wants_jump_held, wants_swim_down, surface_y)
		pre_move_vy = velocity.y
		if use_rust_aabb:
			var res_deep: Dictionary = _world_node.move_player_aabb(global_position, PLAYER_COLLIDER_WIDTH, PLAYER_COLLIDER_HEIGHT, velocity * delta)
			global_position = res_deep.get("pos", global_position)
			_on_ground = bool(res_deep.get("on_ground", false))
			if bool(res_deep.get("collided_x", false)):
				velocity.x = 0.0
				collided_horiz = true
			if bool(res_deep.get("collided_y", false)):
				velocity.y = 0.0
			if bool(res_deep.get("collided_z", false)):
				velocity.z = 0.0
				collided_horiz = true
		else:
			move_and_slide()
			collided_horiz = is_on_wall()
	elif use_rust_kinematics:
		if grounded:
			_coyote_timer = COYOTE_TIME
		else:
			_coyote_timer = maxf(0.0, _coyote_timer - delta)
		_jump_buffer = maxf(0.0, _jump_buffer - delta)
		if not _ui_blocking and Input.is_action_just_pressed("jump"):
			_jump_buffer = JUMP_BUFFER_TIME
		var jump_triggered := false
		if (_jump_buffer > 0.0 or wants_jump_held) and _coyote_timer > 0.0 and not _ui_blocking:
			jump_triggered = true
			_jump_stretch = 1.0
			_on_ground = false
			_jump_buffer = 0.0
			_coyote_timer = 0.0
			var is_shallow := _water_mode == "shallow"
			if _audio_manager != null and _audio_manager.has_method("play_sfx"):
				_audio_manager.play_sfx("water_splash" if is_shallow else "player_jump", -5.0 if is_shallow else -3.0)
		if is_moving:
			if abs(input_dir.x) > 0.1:
				_hero_sprite.flip_h = input_dir.x < 0.0
			_model_target_yaw = _yaw + atan2(input_dir.x, input_dir.y)
		var kres: Dictionary = _world_node.step_player_kinematics(
			global_position,
			velocity,
			move_dir,
			PLAYER_COLLIDER_WIDTH,
			PLAYER_COLLIDER_HEIGHT,
			delta,
			_move_speed,
			grounded,
			_is_sprinting,
			_is_sneaking,
			_water_mode == "shallow",
			jump_triggered
		)
		global_position = kres.get("pos", global_position)
		velocity = kres.get("vel", velocity)
		_on_ground = bool(kres.get("on_ground", false))
		collided_horiz = bool(kres.get("collided_x", false)) or bool(kres.get("collided_z", false))
	else:
		_step_land_or_shallow_movement(delta, grounded, input_dir, move_dir, is_moving, wants_jump_held)
		pre_move_vy = velocity.y
		if use_rust_aabb:
			var prevent_ledge := _is_sneaking and grounded and _water_mode != "deep"
			var res: Dictionary
			if prevent_ledge and _world_node.has_method("move_player_aabb_ex"):
				res = _world_node.move_player_aabb_ex(global_position, PLAYER_COLLIDER_WIDTH, PLAYER_COLLIDER_HEIGHT, velocity * delta, true)
			else:
				res = _world_node.move_player_aabb(global_position, PLAYER_COLLIDER_WIDTH, PLAYER_COLLIDER_HEIGHT, velocity * delta)
			global_position = res.get("pos", global_position)
			_on_ground = bool(res.get("on_ground", false))
			if bool(res.get("collided_x", false)):
				velocity.x = 0.0
				collided_horiz = true
			if bool(res.get("collided_y", false)):
				velocity.y = 0.0
			if bool(res.get("collided_z", false)):
				velocity.z = 0.0
				collided_horiz = true
		else:
			move_and_slide()
			collided_horiz = is_on_wall()
	_curr_physics_pos = global_position
	_last_horiz_collided = collided_horiz

	var post_grounded := _on_ground if (use_rust_kinematics or use_rust_aabb) else is_on_floor()
	if not grounded and post_grounded and pre_move_vy < -2.6 and _water_mode != "deep":
		_land_impact = maxf(_land_impact, clampf(absf(pre_move_vy) / 13.5, 0.22, 1.0))

	var post_water := _sample_water_state()
	_water_mode = str(post_water.get("mode", "dry"))
	_eyes_underwater = bool(post_water.get("eyes_water", false))
	var horiz_dist := Vector2(global_position.x - prev_pos.x, global_position.z - prev_pos.z).length()
	if horiz_dist > 2.5:
		horiz_dist = 0.0
	_actual_horiz_speed = horiz_dist / maxf(delta, 0.0001)
	var active_swing_amp := 0.42 if _is_sneaking else (0.92 if _is_sprinting else 0.72)
	var stride := ModelLoader.stride_for_model(_hero_model_root, _player_height, active_swing_amp)
	if _footstep_cooldown > 0.0:
		_footstep_cooldown = maxf(0.0, _footstep_cooldown - delta)

	var actually_moving := horiz_dist > 0.0005
	if _water_mode == "deep":
		if actually_moving or wants_jump_held or wants_swim_down:
			_swim_stroke_timer -= delta
			if _swim_stroke_timer <= 0.0:
				_swim_stroke_timer = 0.55
				if _audio_manager != null and _audio_manager.has_method("play_sfx"):
					_audio_manager.play_sfx("water_splash", -11.0)
		else:
			_swim_stroke_timer = 0.2
	elif actually_moving and post_grounded and not _is_sneaking:
		_footstep_dist += horiz_dist
		if _footstep_dist >= stride:
			_footstep_dist = fmod(_footstep_dist, stride)
			if _footstep_cooldown <= 0.0:
				_footstep_cooldown = 0.14 if _is_sprinting else 0.18
				var ground_key: String = _get_footstep_block_key()
				var step_db := -6.0 if _is_sprinting else -8.5
				_step_right_foot = not _step_right_foot
				if _world_controller != null and _world_controller.has_method("get_decal_pool"):
					var dpool: Node = _world_controller.call("get_decal_pool")
					if dpool != null and dpool.has_method("spawn_footprint"):
						dpool.call("spawn_footprint", global_position, _model_world_yaw, ground_key, _step_right_foot)
				if _audio_manager != null and _audio_manager.has_method("play_block_sfx"):
					_audio_manager.play_block_sfx(ground_key, "step", step_db)
				elif _audio_manager != null and _audio_manager.has_method("play_sfx"):
					_audio_manager.play_sfx("player_footstep", step_db)
	elif not actually_moving:
		_footstep_dist = stride * 0.5

	_update_camera_underwater()
	_sync_player_pos_to_sim(false)
	_tick_hold_mining(delta, post_grounded)
	_tick_hold_place(delta)
	_tick_eating_fx(delta)

func _get_footstep_block_key() -> String:
	if _world_node == null or not _world_node.has_method("get_block_key_at"):
		return "grass"
	var fx := int(floor(global_position.x))
	var fz := int(floor(global_position.z))
	var feet_y := int(floor(global_position.y + 0.15))
	var in_block: String = str(_world_node.get_block_key_at(fx, feet_y, fz))
	if in_block == "water" or in_block.ends_with(":water"):
		return "water"
	var below_y := int(floor(global_position.y - 0.1))
	var below_block: String = str(_world_node.get_block_key_at(fx, below_y, fz))
	if not below_block.is_empty() and below_block != "air" and not below_block.ends_with(":air"):
		return below_block
	return "grass"

func _sync_player_pos_to_sim(force: bool) -> void:
	if _world_node == null or not _world_node.has_method("send_command_json"):
		return
	var state_changed := (_on_ground != _last_synced_grounded) or (_is_flying != _last_synced_flying)
	var airborne_moving := (not _on_ground) and global_position.distance_squared_to(_last_synced_pos) > 0.0004
	if force or state_changed or airborne_moving or global_position.distance_squared_to(_last_synced_pos) > 0.0025:
		_last_synced_pos = global_position
		_last_synced_grounded = _on_ground
		_last_synced_flying = _is_flying
		_world_node.send_command_json(JSON.stringify({
			"type": "sync_player_motion",
			"x": global_position.x,
			"y": global_position.y,
			"z": global_position.z,
			"on_ground": _on_ground,
			"vel_y": velocity.y,
			"in_water": _water_mode != "dry",
			"is_sprinting": _is_sprinting,
			"is_flying": _is_flying
		}))

func _get_aim_ray() -> Dictionary:
	if _camera == null:
		return {}
	if is_first_person or DisplayServer.get_name().to_lower().contains("headless"):
		return {
			"origin": _camera.global_position,
			"dir": -_camera.global_transform.basis.z.normalized()
		}
	var vp := get_viewport()
	if vp == null:
		return {
			"origin": _camera.global_position,
			"dir": -_camera.global_transform.basis.z.normalized()
		}
	var mouse_pos := vp.get_mouse_position()
	return {
		"origin": _camera.project_ray_origin(mouse_pos),
		"dir": _camera.project_ray_normal(mouse_pos).normalized()
	}

func _is_mouse_over_hud() -> bool:
	if is_first_person:
		return false
	var vp := get_viewport()
	return vp != null and vp.gui_get_hovered_control() != null

func _get_target_voxel() -> Dictionary:
	if _camera == null or _world_node == null:
		return {}
	var ray := _get_aim_ray()
	if ray.is_empty():
		return {}
	var origin: Vector3 = ray["origin"]
	var dir: Vector3 = ray["dir"]
	var eye_pos := _spring_arm.global_position if _spring_arm != null else global_position + Vector3(0, 1.35, 0)
	var ray_dist := origin.distance_to(eye_pos) + REACH_DISTANCE + 4.0
	if _world_node.has_method("raycast_voxel"):
		var hit: Dictionary = _world_node.raycast_voxel(origin.x, origin.y, origin.z, dir.x, dir.y, dir.z, ray_dist)
		if hit.get("hit", false):
			var hx := int(hit.get("x", 0))
			var hy := int(hit.get("y", 0))
			var hz := int(hit.get("z", 0))
			var hit_center := Vector3(float(hx) + 0.5, float(hy) + 0.5, float(hz) + 0.5)
			if hit_center.distance_to(eye_pos) > REACH_DISTANCE + 1.0:
				return {}
			return {
				"pos": Vector3i(hx, hy, hz),
				"place_pos": Vector3i(int(hit.get("place_x", 0)), int(hit.get("place_y", 0)), int(hit.get("place_z", 0))),
				"normal": Vector3i(int(hit.get("nx", 0)), int(hit.get("ny", 1)), int(hit.get("nz", 0))),
				"block_key": str(hit.get("block_key", ""))
			}
	return {}

func _update_voxel_cursor() -> void:
	if _voxel_cursor == null:
		return
	if _ui_blocking or _is_mouse_over_hud():
		_voxel_cursor.visible = false
		return
	var hit := _get_target_voxel()
	if hit.is_empty():
		_voxel_cursor.visible = false
		return
	var p: Vector3i = hit["pos"]
	_voxel_cursor.global_position = Vector3(p.x, p.y, p.z)
	_voxel_cursor.visible = true

func _handle_left_click() -> void:
	if _world_node == null or not _world_node.has_method("send_command_json") or _camera == null:
		return
	var ray := _get_aim_ray()
	if ray.is_empty():
		return
	var origin: Vector3 = ray["origin"]
	var dir: Vector3 = ray["dir"]
	var eye_pos := _spring_arm.global_position if _spring_arm != null else global_position + Vector3(0.0, _eye_height, 0.0)
	var max_reach := 5.5
	var cam_max_dist := origin.distance_to(eye_pos) + max_reach + 3.0
	var entity_hit := _raycast_entity_hit(origin, dir, cam_max_dist, eye_pos, max_reach, true)
	var voxel_hit := _get_target_voxel()
	var voxel_dist := INF
	if not voxel_hit.is_empty():
		var vp: Vector3i = voxel_hit["pos"]
		voxel_dist = origin.distance_to(Vector3(float(vp.x) + 0.5, float(vp.y) + 0.5, float(vp.z) + 0.5))
	if float(entity_hit["dist"]) < voxel_dist:
		var target_pos: Vector3 = entity_hit["pos"]
		var target_ent_key: String = str(entity_hit.get("entity_key", ""))
		_face_world_point(target_pos)
		if str(entity_hit.get("category", "")) == "npc":
			_world_node.send_command_json(JSON.stringify({
				"type": "interact_entity",
				"entity_id": int(entity_hit.get("id", -1))
			}))
			if _audio_manager != null and _audio_manager.has_method("play_entity_sfx"):
				_audio_manager.play_entity_sfx(target_ent_key, "interact", -3.0)
			elif _audio_manager != null and _audio_manager.has_method("play_sfx"):
				_audio_manager.play_sfx("interact_chime", -3.0)
			return
		_trigger_action_swing()
		trigger_hit_stop(0.55)
		_sync_player_pos_to_sim(true)
		var attack_dir := (target_pos - eye_pos).normalized()
		if attack_dir.length_squared() < 0.0001:
			attack_dir = dir
		_world_node.send_command_json(JSON.stringify({
			"type": "player_attack",
			"origin": [eye_pos.x, eye_pos.y, eye_pos.z],
			"dir": [attack_dir.x, attack_dir.y, attack_dir.z],
			"max_dist": max_reach
		}))
		var held_item: String = hotbar_items[clampi(selected_hotbar_index, 0, hotbar_items.size() - 1)]
		if _audio_manager != null and _audio_manager.has_method("play_item_sfx_3d"):
			_audio_manager.play_item_sfx_3d(held_item, "hit", target_pos)
			if not target_ent_key.is_empty() and _audio_manager.has_method("play_entity_sfx_3d"):
				_audio_manager.play_entity_sfx_3d(target_ent_key, "hurt", target_pos, -2.5)
		elif _audio_manager != null and _audio_manager.has_method("play_sfx_3d"):
			_audio_manager.play_sfx_3d("combat_hit", target_pos)
	else:
		_lmb_held = true
		_trigger_action_swing()
		if not voxel_hit.is_empty():
			_start_mining_hit(voxel_hit)
		else:
			_face_camera_forward()

func _start_mining_hit(hit: Dictionary) -> void:
	if _world_node == null or not _world_node.has_method("send_command_json"):
		return
	var p: Vector3i = hit["pos"]
	var bkey: String = str(hit.get("block_key", ""))
	var target_center := Vector3(float(p.x) + 0.5, float(p.y) + 0.5, float(p.z) + 0.5)
	_face_world_point(target_center)
	_mining_active = true
	_mining_target = p
	_mining_prev_grounded = _on_ground
	_mining_prev_underwater = _eyes_underwater
	_mining_swing_timer = MINING_SWING_INTERVAL
	_mining_fx_timer = 0.08
	_world_node.send_command_json(JSON.stringify({
		"type": "start_mining",
		"x": p.x,
		"y": p.y,
		"z": p.z,
		"on_ground": _on_ground,
		"eyes_underwater": _eyes_underwater
	}))
	if _world_controller != null and _world_controller.has_method("emit_mining_chips"):
		_world_controller.emit_mining_chips(p, bkey)
	if _audio_manager != null and _audio_manager.has_method("play_block_sfx_3d"):
		_audio_manager.play_block_sfx_3d(bkey, "step", target_center, -10.0)

func _stop_mining() -> void:
	if not _mining_active:
		return
	_mining_active = false
	_mining_fx_timer = 0.0
	_mining_swing_timer = 0.0
	if _world_node != null and _world_node.has_method("send_command_json"):
		_world_node.send_command_json(JSON.stringify({"type": "stop_mining"}))

func _tick_hold_mining(delta: float, post_grounded: bool) -> void:
	if not _lmb_held or _ui_blocking:
		if _mining_active:
			_stop_mining()
		return
	if is_first_person and Input.mouse_mode != Input.MOUSE_MODE_CAPTURED:
		_lmb_held = false
		_stop_mining()
		return
	if not is_first_person and _is_mouse_over_hud():
		if _mining_active:
			_stop_mining()
		return
	var hit := _get_target_voxel()
	if hit.is_empty():
		if _mining_active:
			_stop_mining()
		return
	var p: Vector3i = hit["pos"]
	var bkey: String = str(hit.get("block_key", ""))
	var target_center := Vector3(float(p.x) + 0.5, float(p.y) + 0.5, float(p.z) + 0.5)
	if not _mining_active:
		_start_mining_hit(hit)
		return
	if p != _mining_target or post_grounded != _mining_prev_grounded or _eyes_underwater != _mining_prev_underwater:
		_mining_target = p
		_mining_prev_grounded = post_grounded
		_mining_prev_underwater = _eyes_underwater
		_face_world_point(target_center)
		if _world_node != null and _world_node.has_method("send_command_json"):
			_world_node.send_command_json(JSON.stringify({
				"type": "update_mining",
				"x": p.x,
				"y": p.y,
				"z": p.z,
				"on_ground": post_grounded,
				"eyes_underwater": _eyes_underwater
			}))
	_mining_swing_timer -= delta
	if _mining_swing_timer <= 0.0:
		_mining_swing_timer = MINING_SWING_INTERVAL
		_trigger_action_swing()
		_face_world_point(target_center)
	_mining_fx_timer -= delta
	if _mining_fx_timer <= 0.0:
		_mining_fx_timer = MINING_FX_INTERVAL
		if _world_controller != null and _world_controller.has_method("emit_mining_chips"):
			_world_controller.emit_mining_chips(p, bkey)
		if _audio_manager != null and _audio_manager.has_method("play_block_sfx_3d"):
			_audio_manager.play_block_sfx_3d(bkey, "step", target_center, -10.0)

func _tick_hold_place(delta: float) -> void:
	if _ui_blocking:
		return
	if is_first_person:
		if _rmb_held_fp and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
			_rmb_place_cooldown -= delta
			if _rmb_place_cooldown <= 0.0:
				_rmb_place_cooldown = HOLD_PLACE_INTERVAL
				_send_voxel_action(false)
	elif _rmb_down and not _rmb_dragging and not _is_mouse_over_hud():
		_rmb_hold_time += delta
		if _rmb_hold_time >= HOLD_PLACE_INTERVAL:
			_rmb_place_cooldown -= delta
			if not _rmb_hold_placed or _rmb_place_cooldown <= 0.0:
				_rmb_hold_placed = true
				_rmb_place_cooldown = HOLD_PLACE_INTERVAL
				_send_voxel_action(false)

func _handle_drop_item(whole_stack: bool) -> void:
	if _world_node == null or not _world_node.has_method("send_command_json") or _ui_blocking:
		return
	var held := hotbar_items[clampi(selected_hotbar_index, 0, hotbar_items.size() - 1)]
	if held.is_empty():
		return
	var throw_dir := Vector3(0.0, 0.15, -1.0)
	if is_first_person and _camera != null:
		throw_dir = -_camera.global_transform.basis.z.normalized()
	else:
		throw_dir = Vector3(sin(_model_world_yaw), 0.18, cos(_model_world_yaw)).normalized()
	_sync_player_pos_to_sim(true)
	_world_node.send_command_json(JSON.stringify({
		"type": "drop_item",
		"slot": selected_hotbar_index,
		"whole_stack": whole_stack,
		"dir": [throw_dir.x, throw_dir.y, throw_dir.z]
	}))
	_trigger_action_swing()
	if _audio_manager != null and _audio_manager.has_method("play_sfx"):
		_audio_manager.play_sfx("ui_click", -5.0)

func _can_eat_selected_item() -> bool:
	var held := hotbar_items[clampi(selected_hotbar_index, 0, hotbar_items.size() - 1)]
	if held.is_empty():
		return false
	if UiCatalog.get_food_hunger(held) <= 0:
		return false
	return _game_mode == "creative" or _player_hunger < 20

func _start_eating() -> void:
	if _world_node == null or not _world_node.has_method("send_command_json") or _eating_active:
		return
	_eating_active = true
	_eat_fx_timer = 0.16
	_world_node.send_command_json(JSON.stringify({
		"type": "start_eating",
		"slot": selected_hotbar_index
	}))

func _stop_eating() -> void:
	if not _eating_active:
		return
	_eating_active = false
	_eat_fx_timer = 0.0
	if _world_node != null and _world_node.has_method("send_command_json"):
		_world_node.send_command_json(JSON.stringify({"type": "stop_eating"}))

func _tick_eating_fx(delta: float) -> void:
	if not _eating_active or _ui_blocking:
		return
	_eat_fx_timer -= delta
	if _eat_fx_timer <= 0.0:
		_eat_fx_timer = 0.24
		_trigger_action_swing()
		if _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.play_sfx("ui_click", -8.0)

func _raycast_entity_hit(origin: Vector3, dir: Vector3, max_dist: float, eye_pos: Vector3, max_reach: float, include_npcs: bool = false) -> Dictionary:
	var best_t := INF
	var best_pos := Vector3.ZERO
	var best_id := -1
	var best_cat := ""
	var best_key := ""
	for e in _latest_entities:
		if typeof(e) != TYPE_DICTIONARY:
			continue
		var cat := str(e.get("category", ""))
		if cat == "player" or cat == "companion":
			continue
		if cat == "npc" and not include_npcs:
			continue
		var h := float(e.get("height", 1.6))
		var w := float(e.get("width", 0.6))
		var center := Vector3(float(e.get("x", 0.0)), float(e.get("y", 0.0)) + h * 0.5, float(e.get("z", 0.0)))
		if center.distance_to(eye_pos) > max_reach:
			continue
		var to_center := center - origin
		var t := to_center.dot(dir)
		if t < 0.0 or t > max_dist:
			continue
		var closest := origin + dir * t
		var radius: float = maxf(w * 0.65, 0.55)
		if closest.distance_to(center) <= radius and t < best_t:
			best_t = t
			best_pos = center
			best_id = int(e.get("id", -1))
			best_cat = cat
			best_key = str(e.get("entity_key", ""))
	return {"dist": best_t, "pos": best_pos, "id": best_id, "category": best_cat, "entity_key": best_key}

func _handle_interact() -> void:
	if _world_node == null or not _world_node.has_method("send_command_json"):
		return
	var best_id := -1
	var best_pos := Vector3.ZERO
	var best_key := ""
	var ray := _get_aim_ray()
	if not ray.is_empty():
		var origin: Vector3 = ray["origin"]
		var dir: Vector3 = ray["dir"]
		var eye_pos := _spring_arm.global_position if _spring_arm != null else global_position + Vector3(0.0, _eye_height, 0.0)
		var aimed := _raycast_entity_hit(origin, dir, origin.distance_to(eye_pos) + REACH_DISTANCE + 3.0, eye_pos, REACH_DISTANCE, true)
		if str(aimed.get("category", "")) == "npc" and int(aimed.get("id", -1)) >= 0:
			best_id = int(aimed["id"])
			best_pos = aimed["pos"]
			best_key = str(aimed.get("entity_key", ""))
	if best_id < 0:
		var best_dist := 4.5
		for e in _latest_entities:
			if typeof(e) != TYPE_DICTIONARY:
				continue
			if str(e.get("category", "")) != "npc":
				continue
			var pos := Vector3(float(e.get("x", 0.0)), float(e.get("y", 0.0)), float(e.get("z", 0.0)))
			var d := global_position.distance_to(pos)
			if d <= best_dist:
				best_dist = d
				best_id = int(e.get("id", -1))
				best_pos = pos
				best_key = str(e.get("entity_key", ""))
	if best_id >= 0:
		_face_world_point(best_pos)
		_world_node.send_command_json(JSON.stringify({
			"type": "interact_entity",
			"entity_id": best_id
		}))
		if _audio_manager != null and _audio_manager.has_method("play_entity_sfx"):
			_audio_manager.play_entity_sfx(best_key, "interact", -3.0)
		elif _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.play_sfx("interact_chime", -3.0)
		return
	var vhit := _get_target_voxel()
	if not vhit.is_empty() and _world_node.has_method("trigger_block_interact"):
		var vp: Vector3i = vhit["pos"]
		var bkey: String = str(vhit.get("block_key", ""))
		var res_str: String = str(_world_node.trigger_block_interact(vp))
		var res_parsed: Variant = JSON.parse_string(res_str)
		if typeof(res_parsed) == TYPE_DICTIONARY and bool((res_parsed as Dictionary).get("ok", false)):
			_trigger_action_swing()
			var bcenter := Vector3(float(vp.x) + 0.5, float(vp.y) + 0.5, float(vp.z) + 0.5)
			_face_world_point(bcenter)
			if _audio_manager != null and _audio_manager.has_method("play_block_sfx_3d"):
				_audio_manager.play_block_sfx_3d(bkey, "interact", bcenter, -2.0)

func _send_voxel_action(is_dig: bool) -> void:
	if _world_node == null or not _world_node.has_method("send_command_json"):
		return
	var hit := _get_target_voxel()
	if hit.is_empty():
		if is_dig:
			_face_camera_forward()
		return
	if is_dig:
		var p: Vector3i = hit["pos"]
		var bkey: String = str(hit.get("block_key", ""))
		var target_center := Vector3(float(p.x) + 0.5, float(p.y) + 0.5, float(p.z) + 0.5)
		_face_world_point(target_center)
		_world_node.send_command_json(JSON.stringify({"type": "break_block", "x": p.x, "y": p.y, "z": p.z}))
		if _audio_manager != null and _audio_manager.has_method("play_block_sfx_3d"):
			_audio_manager.play_block_sfx_3d(bkey, "break", target_center)
		elif _audio_manager != null and _audio_manager.has_method("play_sfx_3d"):
			_audio_manager.play_sfx_3d("block_break", target_center)
	else:
		var p: Vector3i = hit["place_pos"]
		var item_key := hotbar_items[clamp(selected_hotbar_index, 0, hotbar_items.size() - 1)]
		if item_key.is_empty():
			return
		if _world_node.has_method("can_place_item_at") and not _world_node.can_place_item_at(global_position, PLAYER_COLLIDER_WIDTH, PLAYER_COLLIDER_HEIGHT, p, item_key):
			return
		_sync_player_pos_to_sim(true)
		_trigger_action_swing()
		var target_center := Vector3(float(p.x) + 0.5, float(p.y) + 0.5, float(p.z) + 0.5)
		_face_world_point(target_center)
		var fnorm: Vector3i = hit.get("normal", Vector3i(0, 1, 0))
		_world_node.send_command_json(JSON.stringify({
			"type": "place_block_oriented",
			"x": p.x,
			"y": p.y,
			"z": p.z,
			"item_key": item_key,
			"face_normal": [fnorm.x, fnorm.y, fnorm.z]
		}))
		if _audio_manager != null and _audio_manager.has_method("play_item_sfx_3d"):
			_audio_manager.play_item_sfx_3d(item_key, "place", target_center)
		elif _audio_manager != null and _audio_manager.has_method("play_sfx_3d"):
			_audio_manager.play_sfx_3d("block_place", target_center)
