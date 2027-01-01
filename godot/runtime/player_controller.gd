extends Node3D
class_name RuntimePlayerController

signal camera_mode_changed(is_first_person: bool)
signal hotbar_selected(slot_index: int)
signal underwater_changed(is_underwater: bool)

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
const THIRD_PERSON_PITCH_DEG: float = -38.0
const THIRD_PERSON_DISTANCE: float = 7.5
const CAMERA_COLLISION_MARGIN: float = 0.3
const CAMERA_HIDE_BODY_DISTANCE: float = 0.9
const MODEL_TURN_SPEED: float = 14.0
const ORBIT_DRAG_THRESHOLD_PX: float = 5.0
const ACTION_SWING_DURATION: float = 0.24
# Keep in sync with scripts/player/player_controller.gd (fallback when step_player_kinematics unavailable).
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
const JUMP_BUFFER_TIME: float = 0.15
const COYOTE_TIME: float = 0.1
const MOUSE_SENSITIVITY: float = 0.0025
const REACH_DISTANCE: float = 5.5
const PLAYER_WIDTH: float = 0.7
const PLAYER_HEIGHT: float = 1.75

@export var world_bridge_path: NodePath = NodePath("../VoxelWorldBridge")

var world_bridge: Node
var velocity: Vector3 = Vector3.ZERO
var is_first_person: bool = false
var selected_hotbar_index: int = 0
var hotbar_items: Array[String] = ["", "", "", "", "", "", "", "", ""]
var _on_ground: bool = false
var _yaw: float = 0.0
var _pitch: float = deg_to_rad(THIRD_PERSON_PITCH_DEG)
var _third_person_pitch: float = deg_to_rad(THIRD_PERSON_PITCH_DEG)
var _first_person_pitch: float = 0.0
var _spring_arm: SpringArm3D
var _camera: Camera3D
var _fp_hand: Node3D
var _avatar_holder: Node3D
var _walk_phase: float = 0.0
var _move_weight: float = 0.0
var _action_swing_timer: float = 0.0
var _camera_distance: float = THIRD_PERSON_DISTANCE
var _camera_too_close: bool = false
var _cam_follow_y: float = 0.0
var _cam_follow_initialized: bool = false
var _camera_damping: float = 14.0
var _model_world_yaw: float = PI
var _model_target_yaw: float = PI
var _ui_blocking: bool = false
var _rmb_down: bool = false
var _rmb_dragging: bool = false
var _rmb_drag_accum: float = 0.0
var _mmb_down: bool = false
var _last_synced_pos: Vector3 = Vector3.INF
var _audio_manager: Node
var _footstep_timer: float = 0.0
var _jump_buffer: float = 0.0
var _coyote_timer: float = 0.0
var _idle_time: float = 0.0
var _water_mode: String = "dry"
var _camera_underwater: bool = false
var _swim_stroke_timer: float = 0.0
var _shore_mantle_timer: float = 0.0
var _shore_mantle_cooldown: float = 0.0
var _last_horiz_collided: bool = false
var _is_sprinting: bool = false
var _is_sneaking: bool = false
var _double_tap_sprinting: bool = false
var _last_forward_tap_time: float = -10.0
var _actual_horiz_speed: float = 0.0
var _eye_height: float = BASE_EYE_HEIGHT
var _prev_physics_pos: Vector3 = Vector3.ZERO
var _curr_physics_pos: Vector3 = Vector3.ZERO
var _game_mode: String = "survival"
var _player_hunger: int = 20
var _is_flying: bool = false
var _last_jump_tap_time: float = -10.0
var _hurt_tilt: float = 0.0
var _hit_stop_timer: float = 0.0
var _hit_stop_ms: float = 48.0
var _screen_shake_strength: float = 0.14
var _shake_trauma: float = 0.0
var _step_right_foot: bool = false
var _last_synced_grounded: bool = true
var _last_synced_flying: bool = false

func _ready() -> void:
	ControlBindings.load_bindings()
	world_bridge = get_node_or_null(world_bridge_path)
	if world_bridge == null:
		world_bridge = get_node_or_null("../OurWorld")
	if world_bridge != null and world_bridge.has_signal("snapshot_updated"):
		world_bridge.connect("snapshot_updated", Callable(self, "_on_snapshot_updated"))
	_audio_manager = get_node_or_null("../AudioManager")
	var hud := get_node_or_null("../HudAndMenus")
	if hud != null and hud.has_signal("ui_blocking_changed"):
		hud.connect("ui_blocking_changed", Callable(self, "_on_ui_blocking_changed"))
	_setup_avatar_visual()
	_setup_camera_rig()
	_prev_physics_pos = global_position
	_curr_physics_pos = global_position
	_apply_camera_mode()
	call_deferred("_bind_visual_feel_profile")
	call_deferred("_snap_to_surface")

func _setup_camera_rig() -> void:
	var existing_cam := get_node_or_null("Camera3D") as Camera3D
	_spring_arm = SpringArm3D.new()
	_spring_arm.name = "CameraSpringArm"
	_spring_arm.position = Vector3(0.0, BASE_EYE_HEIGHT, 0.0)
	_spring_arm.spring_length = THIRD_PERSON_DISTANCE
	_spring_arm.rotation.x = _pitch
	add_child(_spring_arm)
	if existing_cam != null:
		existing_cam.reparent(_spring_arm, false)
		existing_cam.position = Vector3.ZERO
		existing_cam.rotation = Vector3.ZERO
		_camera = existing_cam
	else:
		_camera = Camera3D.new()
		_camera.name = "Camera3D"
		_spring_arm.add_child(_camera)
	_camera.fov = BASE_FOV
	_camera.near = 0.03
	_camera.current = true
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

func _setup_avatar_visual() -> void:
	_avatar_holder = Node3D.new()
	_avatar_holder.name = "RuntimeAvatarHolder"
	_avatar_holder.rotation.y = PI
	add_child(_avatar_holder)
	var glb_path := _resolve_hero_glb_path()
	if not glb_path.is_empty():
		var doc := GLTFDocument.new()
		var state := GLTFState.new()
		if doc.append_from_file(glb_path, state) == OK:
			var generated := doc.generate_scene(state)
			if generated is Node3D:
				_avatar_holder.add_child(generated)
				return
			if generated != null:
				generated.queue_free()
	# Self-contained fallback voxel avatar when hero.glb is absent in minimal bundles.
	for part in [
		[Vector3(0.0, 1.56, 0.0), Vector3(0.42, 0.42, 0.42), Color(0.94, 0.77, 0.60)],
		[Vector3(0.0, 1.04, 0.0), Vector3(0.46, 0.62, 0.28), Color(0.24, 0.43, 0.61)],
		[Vector3(-0.33, 1.02, 0.0), Vector3(0.18, 0.58, 0.18), Color(0.24, 0.43, 0.61)],
		[Vector3(0.33, 1.02, 0.0), Vector3(0.18, 0.58, 0.18), Color(0.24, 0.43, 0.61)],
		[Vector3(-0.12, 0.36, 0.0), Vector3(0.20, 0.72, 0.22), Color(0.28, 0.23, 0.19)],
		[Vector3(0.12, 0.36, 0.0), Vector3(0.20, 0.72, 0.22), Color(0.28, 0.23, 0.19)],
	]:
		var mi := MeshInstance3D.new()
		var bm := BoxMesh.new()
		bm.size = part[1]
		var mat := StandardMaterial3D.new()
		mat.albedo_color = part[2]
		bm.material = mat
		mi.mesh = bm
		mi.position = part[0]
		_avatar_holder.add_child(mi)

func _resolve_hero_glb_path() -> String:
	var candidates: Array[String] = []
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	if not env_proj.is_empty():
		candidates.append(env_proj.path_join("assets/models/entities/hero.glb"))
	var exe_dir := OS.get_executable_path().get_base_dir()
	if not exe_dir.is_empty():
		candidates.append(exe_dir.path_join("game_data/assets/models/entities/hero.glb"))
	candidates.append(ProjectSettings.globalize_path("res://game_data/assets/models/entities/hero.glb"))
	candidates.append(ProjectSettings.globalize_path("res://../assets/models/entities/hero.glb"))
	for p in candidates:
		if FileAccess.file_exists(p):
			return p
	return ""

func wants_captured_mouse() -> bool:
	return is_first_person and not _ui_blocking

func _sync_mouse_mode() -> void:
	if DisplayServer.get_name().to_lower().contains("headless"):
		return
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED if wants_captured_mouse() else Input.MOUSE_MODE_VISIBLE

func _on_ui_blocking_changed(is_blocking: bool) -> void:
	_ui_blocking = is_blocking
	if is_blocking:
		_rmb_down = false
		_rmb_dragging = false
		_rmb_drag_accum = 0.0
		_mmb_down = false
	_sync_mouse_mode()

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
	_rmb_down = false
	_rmb_dragging = false
	_rmb_drag_accum = 0.0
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

func _apply_camera_mode() -> void:
	if _spring_arm == null:
		return
	var base_eye := FIRST_PERSON_EYE_HEIGHT if is_first_person else BASE_EYE_HEIGHT
	_eye_height = base_eye - (SNEAK_EYE_DROP if _is_sneaking else 0.0)
	_spring_arm.rotation.x = _pitch
	_spring_arm.position = Vector3(0.0, _eye_height, 0.0)
	if is_first_person:
		_spring_arm.spring_length = 0.0
		_camera_too_close = false
	else:
		_camera_distance = THIRD_PERSON_DISTANCE
		_spring_arm.spring_length = _desired_camera_distance()
		_camera_distance = _spring_arm.spring_length
		_camera_too_close = _camera_distance < CAMERA_HIDE_BODY_DISTANCE
		_model_world_yaw = _yaw + PI
		_model_target_yaw = _model_world_yaw
	if _avatar_holder != null:
		_avatar_holder.visible = not is_first_person and not _camera_too_close
	if _fp_hand != null:
		_sync_fp_hand_item(false)
		_fp_hand.visible = is_first_person
	_cam_follow_y = global_position.y + _eye_height
	_cam_follow_initialized = true
	_sync_mouse_mode()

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

func _desired_camera_distance() -> float:
	if _spring_arm == null or world_bridge == null or not world_bridge.has_method("raycast_voxel"):
		return THIRD_PERSON_DISTANCE
	var origin := _spring_arm.global_position
	var back := _spring_arm.global_transform.basis.z.normalized()
	var hit: Dictionary = world_bridge.raycast_voxel(origin.x, origin.y, origin.z, back.x, back.y, back.z, THIRD_PERSON_DISTANCE + CAMERA_COLLISION_MARGIN)
	if not hit.get("hit", false):
		return THIRD_PERSON_DISTANCE
	var voxel := Vector3(float(hit.get("x", 0)), float(hit.get("y", 0)), float(hit.get("z", 0)))
	var normal := Vector3(float(hit.get("nx", 0)), float(hit.get("ny", 0)), float(hit.get("nz", 0)))
	var hit_dist := THIRD_PERSON_DISTANCE
	for axis in range(3):
		if normal[axis] != 0.0 and absf(back[axis]) > 0.000001:
			var plane: float = voxel[axis] + (1.0 if normal[axis] > 0.0 else 0.0)
			hit_dist = maxf(0.0, (plane - origin[axis]) / back[axis])
			break
	return clampf(hit_dist - CAMERA_COLLISION_MARGIN, 0.0, THIRD_PERSON_DISTANCE)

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
		if _avatar_holder != null:
			_avatar_holder.visible = not is_first_person and not _camera_too_close

func _bind_visual_feel_profile() -> void:
	var parent := get_parent()
	if parent == null:
		return
	var renderer := parent.get_node_or_null("RuntimeWorldRenderer")
	var venv: Node = renderer.call("get_visual_env") if (renderer != null and renderer.has_method("get_visual_env")) else parent.get_node_or_null("VisualEnvironmentController")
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

func trigger_hit_stop(intensity: float = 1.0) -> void:
	var dur_s := (_hit_stop_ms * 0.001) * clampf(intensity, 0.25, 1.4)
	if dur_s > 0.001:
		_hit_stop_timer = maxf(_hit_stop_timer, dur_s)
	_shake_trauma = clampf(_shake_trauma + 0.55 * clampf(intensity, 0.2, 1.2), 0.0, 1.0)

func _snap_to_surface() -> void:
	if world_bridge != null and world_bridge.has_method("get_surface_height"):
		var sy: int = world_bridge.get_surface_height(int(floor(global_position.x)), int(floor(global_position.z)))
		global_position.y = float(sy) + 1.5
	_prev_physics_pos = global_position
	_curr_physics_pos = global_position
	_cam_follow_y = global_position.y + _eye_height
	_cam_follow_initialized = true
	_sync_player_pos(true)

func _process(delta: float) -> void:
	var anim_dt := delta
	if _hit_stop_timer > 0.0:
		_hit_stop_timer = maxf(0.0, _hit_stop_timer - delta)
		anim_dt = 0.0
	if _action_swing_timer > 0.0:
		_action_swing_timer = maxf(0.0, _action_swing_timer - anim_dt)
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
	if _avatar_holder != null:
		_avatar_holder.position = visual_offset
		_model_world_yaw = lerp_angle(_model_world_yaw, _model_target_yaw, 1.0 - exp(-MODEL_TURN_SPEED * delta))
		_avatar_holder.rotation.y = wrapf(_model_world_yaw - _yaw, -PI, PI)
	if _camera != null:
		var wants_sprint_fov := _is_sprinting and _actual_horiz_speed > MOVE_SPEED * 0.6
		var target_fov := SPRINT_FOV if wants_sprint_fov else BASE_FOV
		_camera.fov = lerpf(_camera.fov, target_fov, 1.0 - exp(-10.0 * delta))
		if _hurt_tilt > 0.0:
			_hurt_tilt = move_toward(_hurt_tilt, 0.0, delta * 0.85)
		var shake_amp := _shake_trauma * _shake_trauma * _screen_shake_strength
		var shake_roll := sin(Time.get_ticks_msec() * 0.055) * shake_amp * 0.22 if shake_amp > 0.0005 else 0.0
		_camera.h_offset = sin(Time.get_ticks_msec() * 0.071) * shake_amp * 0.14 if shake_amp > 0.0005 else 0.0
		_camera.v_offset = cos(Time.get_ticks_msec() * 0.089) * shake_amp * 0.12 if shake_amp > 0.0005 else 0.0
		_camera.rotation.z = _hurt_tilt + shake_roll
	var actually_moving := _actual_horiz_speed > 0.05
	if actually_moving:
		_walk_phase = wrapf(_walk_phase + _actual_horiz_speed * anim_dt * 2.1, 0.0, TAU)
		var speed_ratio := clampf(_actual_horiz_speed / maxf(MOVE_SPEED, 0.1), 0.15, 1.0)
		_move_weight = move_toward(_move_weight, speed_ratio if _on_ground else speed_ratio * 0.55, delta * 14.0)
	else:
		_move_weight = move_toward(_move_weight, 0.0, delta * 12.0)
	if _fp_hand != null and _fp_hand.has_method("update_view"):
		var swing_prog := (1.0 - (_action_swing_timer / ACTION_SWING_DURATION)) if _action_swing_timer > 0.0 else 0.0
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
			false,
			velocity.y
		)
	_update_camera_collision(delta)

func _on_snapshot_updated(snapshot_json: String) -> void:
	var parsed = JSON.parse_string(snapshot_json)
	if typeof(parsed) != TYPE_DICTIONARY:
		return
	if parsed.has("hotbar") and typeof(parsed["hotbar"]) == TYPE_ARRAY:
		var hb: Array = parsed["hotbar"]
		for i in range(9):
			hotbar_items[i] = ""
			if i < hb.size():
				if typeof(hb[i]) == TYPE_DICTIONARY:
					var raw_key = hb[i].get("item_key", null)
					var count := int(hb[i].get("count", 0))
					if typeof(raw_key) == TYPE_STRING and not raw_key.is_empty() and count > 0:
						hotbar_items[i] = raw_key
				elif typeof(hb[i]) == TYPE_STRING and not str(hb[i]).is_empty():
					hotbar_items[i] = str(hb[i])
		_sync_fp_hand_item(false)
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

func select_hotbar_slot(slot_idx: int) -> void:
	var clamped := clampi(slot_idx, 0, 8)
	selected_hotbar_index = clamped
	_sync_fp_hand_item(true)
	emit_signal("hotbar_selected", selected_hotbar_index)
	if _audio_manager != null and _audio_manager.has_method("play_sfx"):
		_audio_manager.play_sfx("ui_click", -4.0)

func _is_mouse_over_hud() -> bool:
	if is_first_person:
		return false
	var vp := get_viewport()
	return vp != null and vp.gui_get_hovered_control() != null

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseButton and not event.pressed:
		if event.button_index == MOUSE_BUTTON_MIDDLE:
			_mmb_down = false
		elif event.button_index == MOUSE_BUTTON_RIGHT and not is_first_person:
			var should_place := _rmb_down and not _rmb_dragging and not _ui_blocking and not _is_mouse_over_hud()
			_rmb_down = false
			_rmb_dragging = false
			_rmb_drag_accum = 0.0
			if should_place:
				_place_target()
			return

	if _ui_blocking:
		return

	if ControlBindings.is_toggle_camera_pressed(event):
		toggle_camera_mode()
		var vp := get_viewport()
		if vp != null:
			vp.set_input_as_handled()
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
				if _rmb_dragging:
					_apply_orbit_delta(event.relative)
	elif event is InputEventKey and event.pressed and not event.echo:
		if event.is_action_pressed("move_forward"):
			var now_s := Time.get_ticks_msec() * 0.001
			if now_s - _last_forward_tap_time <= DOUBLE_TAP_SPRINT_WINDOW:
				_double_tap_sprinting = true
			_last_forward_tap_time = now_s
		if event.is_action_pressed("jump") and _game_mode == "creative":
			var now_j := Time.get_ticks_msec() * 0.001
			if now_j - _last_jump_tap_time <= DOUBLE_TAP_FLY_WINDOW:
				_is_flying = not _is_flying
				velocity.y = 0.0
				_on_ground = false
				_last_jump_tap_time = -10.0
			else:
				_last_jump_tap_time = now_j
		if event.keycode >= KEY_1 and event.keycode <= KEY_9:
			select_hotbar_slot(event.keycode - KEY_1)
	elif event is InputEventMouseButton and event.pressed:
		if event.button_index == MOUSE_BUTTON_WHEEL_UP:
			select_hotbar_slot((selected_hotbar_index + 8) % 9)
		elif event.button_index == MOUSE_BUTTON_WHEEL_DOWN:
			select_hotbar_slot((selected_hotbar_index + 1) % 9)
		elif event.button_index == MOUSE_BUTTON_MIDDLE:
			_mmb_down = true
		elif event.button_index == MOUSE_BUTTON_LEFT:
			if is_first_person and Input.mouse_mode != Input.MOUSE_MODE_CAPTURED and not DisplayServer.get_name().to_lower().contains("headless"):
				_sync_mouse_mode()
			elif not _is_mouse_over_hud():
				_dig_target()
		elif event.button_index == MOUSE_BUTTON_RIGHT:
			if is_first_person:
				if Input.mouse_mode != Input.MOUSE_MODE_CAPTURED and not DisplayServer.get_name().to_lower().contains("headless"):
					_sync_mouse_mode()
				else:
					_place_target()
			elif not _is_mouse_over_hud():
				_rmb_down = true
				_rmb_dragging = false
				_rmb_drag_accum = 0.0
	elif event.is_action_pressed("interact"):
		_interact_target()

func _is_water_block_at(wx: int, wy: int, wz: int) -> bool:
	if world_bridge == null or not world_bridge.has_method("get_block_key_at"):
		return false
	var bkey: String = str(world_bridge.get_block_key_at(wx, wy, wz))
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
		return {"mode": "dry", "depth": 0, "surface_y": global_position.y, "submersion": 0.0}
	var top_y := eyes_y if eyes_w else (mid_y if mid_w else feet_y)
	for _i in range(6):
		if _is_water_block_at(fx, top_y + 1, fz):
			top_y += 1
		else:
			break
	var bot_y := feet_y if feet_w else (mid_y if mid_w else eyes_y)
	for _j in range(4):
		if _is_water_block_at(fx, bot_y - 1, fz):
			bot_y -= 1
		else:
			break
	var depth := (top_y - bot_y) + 1
	var surface_y := float(top_y + 1)
	var submersion := maxf(0.0, surface_y - global_position.y)
	var mode := "dry"
	if eyes_w or (depth >= 2 and submersion >= 0.80):
		mode = "deep"
	elif feet_w and submersion >= 0.12:
		mode = "shallow"
	return {"mode": mode, "depth": depth, "surface_y": surface_y, "submersion": submersion}

func _is_swim_down_pressed() -> bool:
	if InputMap.has_action("swim_down") and Input.is_action_pressed("swim_down"):
		return true
	return Input.is_key_pressed(KEY_SHIFT)

func _is_sneak_pressed() -> bool:
	if InputMap.has_action("sneak") and Input.is_action_pressed("sneak"):
		return true
	return Input.is_key_pressed(KEY_SHIFT)

func _is_sprint_pressed() -> bool:
	if InputMap.has_action("sprint") and Input.is_action_pressed("sprint"):
		return true
	return Input.is_key_pressed(KEY_CTRL)

func _step_deep_water_movement(
	delta: float,
	move_dir: Vector3,
	is_moving: bool,
	wants_jump_held: bool,
	wants_swim_down: bool,
	surface_y: float
) -> void:
	_coyote_timer = 0.0
	_jump_buffer = 0.0
	var swim_speed := MOVE_SPEED * SWIM_SPEED_FACTOR
	if is_moving:
		velocity.x = move_toward(velocity.x, move_dir.x * swim_speed, SWIM_HORIZ_ACCEL * delta)
		velocity.z = move_toward(velocity.z, move_dir.z * swim_speed, SWIM_HORIZ_ACCEL * delta)
	else:
		velocity.x = move_toward(velocity.x, 0.0, SWIM_HORIZ_DRAG * delta)
		velocity.z = move_toward(velocity.z, 0.0, SWIM_HORIZ_DRAG * delta)

	if _shore_mantle_timer > 0.0:
		velocity.y -= GRAVITY * delta
	elif wants_jump_held and is_moving and _last_horiz_collided and _shore_mantle_cooldown <= 0.0 and global_position.y + 1.35 >= surface_y:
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
			velocity.y = move_toward(velocity.y, (max_surface_y - global_position.y) * 6.0, 18.0 * delta)
	elif wants_swim_down:
		velocity.y = move_toward(velocity.y, -SWIM_DOWN_SPEED, 16.0 * delta)
	else:
		var target_float_y := surface_y - SWIM_FLOAT_DEPTH
		if global_position.y >= target_float_y - 0.55:
			var wave_y := target_float_y + sin(_idle_time * 2.4) * 0.05
			velocity.y = move_toward(velocity.y, clampf((wave_y - global_position.y) * 5.2, -1.8, 2.6), 10.0 * delta)
		else:
			velocity.y = move_toward(velocity.y, 0.0, 9.0 * delta)

	if is_moving or wants_jump_held or wants_swim_down:
		_swim_stroke_timer -= delta
		if _swim_stroke_timer <= 0.0:
			_swim_stroke_timer = 0.55
			if _audio_manager != null and _audio_manager.has_method("play_sfx"):
				_audio_manager.play_sfx("water_splash", -11.0)
	else:
		_swim_stroke_timer = 0.2

func _step_land_or_shallow_movement(
	delta: float,
	move_dir: Vector3,
	is_moving: bool,
	wants_jump_held: bool
) -> void:
	if _on_ground:
		_coyote_timer = COYOTE_TIME
	else:
		_coyote_timer = maxf(0.0, _coyote_timer - delta)
	_jump_buffer = maxf(0.0, _jump_buffer - delta)
	if Input.is_action_just_pressed("jump"):
		_jump_buffer = JUMP_BUFFER_TIME
	# Always apply gravity: the sweep only reports on_ground when it blocks a downward
	# move, so skipping it while grounded made on_ground flicker and dropped jumps.
	velocity.y -= GRAVITY * delta
	if (_jump_buffer > 0.0 or wants_jump_held) and _coyote_timer > 0.0:
		var is_shallow := _water_mode == "shallow"
		velocity.y = WADE_HOP_VELOCITY if is_shallow else JUMP_VELOCITY
		_on_ground = false
		_jump_buffer = 0.0
		_coyote_timer = 0.0
		if _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.play_sfx("water_splash" if is_shallow else "player_jump", -5.0 if is_shallow else -3.0)

	var target_speed := MOVE_SPEED
	if _water_mode == "shallow":
		target_speed = MOVE_SPEED * (SNEAK_SPEED_FACTOR if _is_sneaking else WADE_SPEED_FACTOR)
	elif _is_sneaking:
		target_speed = MOVE_SPEED * SNEAK_SPEED_FACTOR
	elif _is_sprinting:
		target_speed = MOVE_SPEED * SPRINT_SPEED_FACTOR

	var horiz := Vector2(velocity.x, velocity.z)
	var target_horiz := Vector2(move_dir.x, move_dir.z) * target_speed if is_moving else Vector2.ZERO
	var accel := (GROUND_ACCEL if is_moving else GROUND_DECEL) if _on_ground else (AIR_ACCEL if is_moving else AIR_DRAG)
	horiz = horiz.move_toward(target_horiz, accel * delta)
	velocity.x = horiz.x
	velocity.z = horiz.y

	if is_moving and _on_ground and not _is_sneaking:
		_footstep_timer -= delta
		if _footstep_timer <= 0.0:
			_footstep_timer = 0.28 if _is_sprinting else 0.38
			var ground_key: String = _get_footstep_block_key()
			var step_db := -6.0 if _is_sprinting else -8.5
			if _audio_manager != null and _audio_manager.has_method("play_block_sfx"):
				_audio_manager.play_block_sfx(ground_key, "step", step_db)
			elif _audio_manager != null and _audio_manager.has_method("play_sfx"):
				_audio_manager.play_sfx("player_footstep", step_db)
	elif not is_moving:
		_footstep_timer = 0.0

func _physics_process(delta: float) -> void:
	_prev_physics_pos = global_position
	_idle_time += delta
	var prev_water_mode := _water_mode
	var water_info := _sample_water_state()
	_water_mode = str(water_info.get("mode", "dry"))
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
	_is_sneaking = (not _is_flying) and _water_mode != "deep" and (not _ui_blocking) and _is_sneak_pressed()
	if _is_sneaking or _water_mode != "dry" or _last_horiz_collided or not can_sprint:
		_double_tap_sprinting = false
	_is_sprinting = can_sprint and (not _is_sneaking) and _water_mode == "dry" and forward_held and (_is_sprint_pressed() or _double_tap_sprinting) and not _last_horiz_collided

	var move_dir := (transform.basis * Vector3(input_dir.x, 0.0, input_dir.y)).normalized()
	var is_moving := move_dir.length() > 0.01
	if is_moving:
		_model_target_yaw = _yaw + atan2(input_dir.x, input_dir.y)
	var wants_jump_held := not _ui_blocking and Input.is_action_pressed("jump")
	var wants_swim_down := not _ui_blocking and _is_swim_down_pressed()
	var grounded_before := _on_ground

	var prev_pos := global_position
	var collided_horiz := false
	var use_rust_kinematics := world_bridge != null and world_bridge.has_method("step_player_kinematics")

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
		if world_bridge != null and world_bridge.has_method("move_player_aabb"):
			var res_fly: Dictionary = world_bridge.move_player_aabb(global_position, PLAYER_WIDTH, PLAYER_HEIGHT, velocity * delta)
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
			global_position += velocity * delta
	elif _water_mode == "deep":
		_step_deep_water_movement(delta, move_dir, is_moving, wants_jump_held, wants_swim_down, surface_y)
		if world_bridge != null and world_bridge.has_method("move_player_aabb"):
			var res_deep: Dictionary = world_bridge.move_player_aabb(global_position, PLAYER_WIDTH, PLAYER_HEIGHT, velocity * delta)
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
			global_position += velocity * delta
	elif use_rust_kinematics:
		if grounded_before:
			_coyote_timer = COYOTE_TIME
		else:
			_coyote_timer = maxf(0.0, _coyote_timer - delta)
		_jump_buffer = maxf(0.0, _jump_buffer - delta)
		if Input.is_action_just_pressed("jump"):
			_jump_buffer = JUMP_BUFFER_TIME
		var jump_triggered := false
		if (_jump_buffer > 0.0 or wants_jump_held) and _coyote_timer > 0.0:
			jump_triggered = true
			_on_ground = false
			_jump_buffer = 0.0
			_coyote_timer = 0.0
			var is_shallow := _water_mode == "shallow"
			if _audio_manager != null and _audio_manager.has_method("play_sfx"):
				_audio_manager.play_sfx("water_splash" if is_shallow else "player_jump", -5.0 if is_shallow else -3.0)
		var kres: Dictionary = world_bridge.step_player_kinematics(
			global_position,
			velocity,
			move_dir,
			PLAYER_WIDTH,
			PLAYER_HEIGHT,
			delta,
			MOVE_SPEED,
			grounded_before,
			_is_sprinting,
			_is_sneaking,
			_water_mode == "shallow",
			jump_triggered
		)
		global_position = kres.get("pos", global_position)
		velocity = kres.get("vel", velocity)
		_on_ground = bool(kres.get("on_ground", false))
		collided_horiz = bool(kres.get("collided_x", false)) or bool(kres.get("collided_z", false))
		if is_moving and _on_ground and not _is_sneaking:
			_footstep_timer -= delta
			if _footstep_timer <= 0.0:
				_footstep_timer = 0.28 if _is_sprinting else 0.38
				var ground_key: String = _get_footstep_block_key()
				var step_db := -6.0 if _is_sprinting else -8.5
				if _audio_manager != null and _audio_manager.has_method("play_block_sfx"):
					_audio_manager.play_block_sfx(ground_key, "step", step_db)
				elif _audio_manager != null and _audio_manager.has_method("play_sfx"):
					_audio_manager.play_sfx("player_footstep", step_db)
		elif not is_moving:
			_footstep_timer = 0.0
	else:
		_step_land_or_shallow_movement(delta, move_dir, is_moving, wants_jump_held)
		if world_bridge != null and world_bridge.has_method("move_player_aabb"):
			var prevent_ledge := _is_sneaking and grounded_before and _water_mode != "deep"
			var res: Dictionary
			if prevent_ledge and world_bridge.has_method("move_player_aabb_ex"):
				res = world_bridge.move_player_aabb_ex(global_position, PLAYER_WIDTH, PLAYER_HEIGHT, velocity * delta, true)
			else:
				res = world_bridge.move_player_aabb(global_position, PLAYER_WIDTH, PLAYER_HEIGHT, velocity * delta)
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
			global_position += velocity * delta
	_curr_physics_pos = global_position
	var horiz_dist := Vector2(global_position.x - prev_pos.x, global_position.z - prev_pos.z).length()
	_actual_horiz_speed = (horiz_dist / maxf(delta, 0.0001)) if horiz_dist <= 2.5 else 0.0
	_last_horiz_collided = collided_horiz
	_update_camera_underwater()

	_sync_player_pos(false)

func _update_camera_underwater() -> void:
	var probe := global_position + Vector3(0.0, 1.5, 0.0)
	if _camera != null and is_inside_tree():
		probe = _camera.global_position
	var sub := _is_water_block_at(int(floor(probe.x)), int(floor(probe.y)), int(floor(probe.z)))
	if sub != _camera_underwater:
		_camera_underwater = sub
		underwater_changed.emit(sub)

func _sync_player_pos(force: bool) -> void:
	if world_bridge == null or not world_bridge.has_method("send_command_json"):
		return
	var state_changed := (_on_ground != _last_synced_grounded) or (_is_flying != _last_synced_flying)
	var airborne_moving := (not _on_ground) and global_position.distance_squared_to(_last_synced_pos) > 0.0004
	if force or state_changed or airborne_moving or global_position.distance_squared_to(_last_synced_pos) > 0.0025:
		_last_synced_pos = global_position
		_last_synced_grounded = _on_ground
		_last_synced_flying = _is_flying
		world_bridge.send_command_json(JSON.stringify({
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

func _raycast_target() -> Dictionary:
	if _camera == null or world_bridge == null or not world_bridge.has_method("raycast_voxel"):
		return {}
	var origin := _camera.global_position
	var dir := -_camera.global_transform.basis.z.normalized()
	if not is_first_person and not DisplayServer.get_name().to_lower().contains("headless"):
		var vp := get_viewport()
		if vp != null:
			var mouse_pos := vp.get_mouse_position()
			origin = _camera.project_ray_origin(mouse_pos)
			dir = _camera.project_ray_normal(mouse_pos).normalized()
	var eye_pos := _spring_arm.global_position if _spring_arm != null else global_position + Vector3(0.0, _eye_height, 0.0)
	var ray_dist := REACH_DISTANCE if is_first_person else (origin.distance_to(eye_pos) + REACH_DISTANCE + 4.0)
	var hit: Dictionary = world_bridge.raycast_voxel(origin.x, origin.y, origin.z, dir.x, dir.y, dir.z, ray_dist)
	if hit.get("hit", false) and not is_first_person:
		var hit_center := Vector3(float(hit.get("x", 0)) + 0.5, float(hit.get("y", 0)) + 0.5, float(hit.get("z", 0)) + 0.5)
		if hit_center.distance_to(eye_pos) > REACH_DISTANCE + 1.0:
			return {}
	return hit

func _get_footstep_block_key() -> String:
	if world_bridge == null or not world_bridge.has_method("get_block_key_at"):
		return "grass"
	var fx := int(floor(global_position.x))
	var fz := int(floor(global_position.z))
	var in_block: String = str(world_bridge.get_block_key_at(fx, int(floor(global_position.y + 0.15)), fz))
	if in_block == "water" or in_block.ends_with(":water"):
		return "water"
	var below: String = str(world_bridge.get_block_key_at(fx, int(floor(global_position.y - 0.1)), fz))
	if not below.is_empty() and below != "air" and not below.ends_with(":air"):
		return below
	return "grass"

func _dig_target() -> void:
	_action_swing_timer = ACTION_SWING_DURATION
	var hit := _raycast_target()
	if hit.get("hit", false) and world_bridge.has_method("send_command_json"):
		var hx := int(hit.get("x", 0))
		var hy := int(hit.get("y", 0))
		var hz := int(hit.get("z", 0))
		var bkey := str(hit.get("block_key", ""))
		world_bridge.send_command_json(JSON.stringify({
			"type": "dig_voxel",
			"x": hx,
			"y": hy,
			"z": hz
		}))
		trigger_hit_stop(0.45)
		var renderer := get_node_or_null("../RuntimeWorldRenderer")
		if renderer != null and renderer.has_method("get_decal_pool"):
			var dpool: Node = renderer.call("get_decal_pool")
			if dpool != null and dpool.has_method("spawn_impact_mark"):
				dpool.call("spawn_impact_mark", Vector3(hx + 0.5, hy, hz + 0.5), 0.7)
		if _audio_manager != null and _audio_manager.has_method("play_block_sfx_3d"):
			_audio_manager.play_block_sfx_3d(bkey, "break", Vector3(hx + 0.5, hy + 0.5, hz + 0.5))
		elif _audio_manager != null and _audio_manager.has_method("play_sfx_3d"):
			_audio_manager.play_sfx_3d("block_break", Vector3(hx + 0.5, hy + 0.5, hz + 0.5))

func _place_target() -> void:
	var hit := _raycast_target()
	if hit.get("hit", false) and world_bridge.has_method("send_command_json"):
		_action_swing_timer = ACTION_SWING_DURATION
		var px := int(hit.get("x", 0)) + int(hit.get("nx", 0))
		var py := int(hit.get("y", 0)) + int(hit.get("ny", 0))
		var pz := int(hit.get("z", 0)) + int(hit.get("nz", 0))
		if world_bridge.has_method("can_place_item_at") and not world_bridge.can_place_item_at(global_position, PLAYER_WIDTH, PLAYER_HEIGHT, Vector3i(px, py, pz), ""):
			return
		_sync_player_pos(true)
		var bkey := str(hit.get("block_key", ""))
		world_bridge.send_command_json(JSON.stringify({
			"type": "place_voxel",
			"x": px,
			"y": py,
			"z": pz,
			"slot": selected_hotbar_index
		}))
		if _audio_manager != null and _audio_manager.has_method("play_block_sfx_3d"):
			_audio_manager.play_block_sfx_3d(bkey, "place", Vector3(px + 0.5, py + 0.5, pz + 0.5))
		elif _audio_manager != null and _audio_manager.has_method("play_sfx_3d"):
			_audio_manager.play_sfx_3d("block_place", Vector3(px + 0.5, py + 0.5, pz + 0.5))

func _interact_target() -> void:
	var hit := _raycast_target()
	if hit.get("hit", false) and world_bridge.has_method("send_command_json"):
		_action_swing_timer = ACTION_SWING_DURATION
		var hx := int(hit.get("x", 0))
		var hy := int(hit.get("y", 0))
		var hz := int(hit.get("z", 0))
		var bkey := str(hit.get("block_key", ""))
		world_bridge.send_command_json(JSON.stringify({
			"type": "interact_at",
			"x": hx,
			"y": hy,
			"z": hz
		}))
		if _audio_manager != null and _audio_manager.has_method("play_block_sfx_3d"):
			_audio_manager.play_block_sfx_3d(bkey, "interact", Vector3(hx + 0.5, hy + 0.5, hz + 0.5), -3.0)
		elif _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.play_sfx("interact_chime", -3.0)
