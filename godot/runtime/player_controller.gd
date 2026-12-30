extends Node3D
class_name RuntimePlayerController

signal hotbar_selected(slot_index: int)

const MOVE_SPEED: float = 6.5
# Keep in sync with scripts/player/player_controller.gd.
const JUMP_VELOCITY: float = 6.9
const GRAVITY: float = 18.0
const JUMP_BUFFER_TIME: float = 0.15
const COYOTE_TIME: float = 0.1
const MOUSE_SENSITIVITY: float = 0.0025
const REACH_DISTANCE: float = 5.5
const PLAYER_WIDTH: float = 0.7
const PLAYER_HEIGHT: float = 1.75

@export var world_bridge_path: NodePath = NodePath("../VoxelWorldBridge")

var world_bridge: Node
var velocity: Vector3 = Vector3.ZERO
var selected_hotbar_index: int = 0
var _on_ground: bool = false
var _yaw: float = 0.0
var _pitch: float = -0.25
var _camera: Camera3D
var _last_synced_pos: Vector3 = Vector3.INF
var _audio_manager: Node
var _footstep_timer: float = 0.0
var _jump_buffer: float = 0.0
var _coyote_timer: float = 0.0

func _ready() -> void:
	world_bridge = get_node_or_null(world_bridge_path)
	if world_bridge == null:
		world_bridge = get_node_or_null("../OurWorld")
	_audio_manager = get_node_or_null("../AudioManager")
	_camera = get_node_or_null("Camera3D")
	if _camera == null:
		_camera = Camera3D.new()
		_camera.name = "Camera3D"
		_camera.position = Vector3(0.0, 1.5, 0.0)
		add_child(_camera)
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
	call_deferred("_snap_to_surface")

func _snap_to_surface() -> void:
	if world_bridge != null and world_bridge.has_method("get_surface_height"):
		var sy: int = world_bridge.get_surface_height(int(floor(global_position.x)), int(floor(global_position.z)))
		global_position.y = float(sy) + 1.5
	_sync_player_pos(true)

func select_hotbar_slot(slot_idx: int) -> void:
	var clamped := clampi(slot_idx, 0, 8)
	selected_hotbar_index = clamped
	emit_signal("hotbar_selected", selected_hotbar_index)
	if _audio_manager != null and _audio_manager.has_method("play_sfx"):
		_audio_manager.play_sfx("ui_click", -4.0)

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		_yaw -= event.relative.x * MOUSE_SENSITIVITY
		_pitch = clamp(_pitch - event.relative.y * MOUSE_SENSITIVITY, -1.45, 1.45)
		rotation.y = _yaw
		if _camera != null:
			_camera.rotation.x = _pitch
	elif event is InputEventKey and event.pressed and not event.echo:
		if event.keycode >= KEY_1 and event.keycode <= KEY_9:
			select_hotbar_slot(event.keycode - KEY_1)
		elif event.keycode == KEY_ESCAPE:
			Input.mouse_mode = Input.MOUSE_MODE_VISIBLE if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED else Input.MOUSE_MODE_CAPTURED
	elif event is InputEventMouseButton and event.pressed:
		if event.button_index == MOUSE_BUTTON_WHEEL_UP:
			select_hotbar_slot((selected_hotbar_index + 8) % 9)
		elif event.button_index == MOUSE_BUTTON_WHEEL_DOWN:
			select_hotbar_slot((selected_hotbar_index + 1) % 9)
		elif event.button_index == MOUSE_BUTTON_LEFT:
			_dig_target()
		elif event.button_index == MOUSE_BUTTON_RIGHT:
			_place_target()
	elif event.is_action_pressed("interact"):
		_interact_target()

func _physics_process(delta: float) -> void:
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
	if (_jump_buffer > 0.0 or Input.is_action_pressed("jump")) and _coyote_timer > 0.0:
		velocity.y = JUMP_VELOCITY
		_on_ground = false
		_jump_buffer = 0.0
		_coyote_timer = 0.0
		if _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.play_sfx("player_jump", -3.0)

	var input_dir := Vector2.ZERO
	if Input.is_action_pressed("move_forward"):
		input_dir.y -= 1.0
	if Input.is_action_pressed("move_back"):
		input_dir.y += 1.0
	if Input.is_action_pressed("move_left"):
		input_dir.x -= 1.0
	if Input.is_action_pressed("move_right"):
		input_dir.x += 1.0

	var move_dir := (transform.basis * Vector3(input_dir.x, 0.0, input_dir.y)).normalized()
	if move_dir.length() > 0.01:
		velocity.x = move_dir.x * MOVE_SPEED
		velocity.z = move_dir.z * MOVE_SPEED
		if _on_ground:
			_footstep_timer -= delta
			if _footstep_timer <= 0.0:
				_footstep_timer = 0.38
				var ground_key: String = _get_footstep_block_key()
				if _audio_manager != null and _audio_manager.has_method("play_block_sfx"):
					_audio_manager.play_block_sfx(ground_key, "step", -8.0)
				elif _audio_manager != null and _audio_manager.has_method("play_sfx"):
					_audio_manager.play_sfx("player_footstep", -8.0)
	else:
		velocity.x = move_toward(velocity.x, 0.0, MOVE_SPEED)
		velocity.z = move_toward(velocity.z, 0.0, MOVE_SPEED)
		_footstep_timer = 0.0

	if world_bridge != null and world_bridge.has_method("move_player_aabb"):
		var res: Dictionary = world_bridge.move_player_aabb(global_position, PLAYER_WIDTH, PLAYER_HEIGHT, velocity * delta)
		global_position = res.get("pos", global_position)
		_on_ground = bool(res.get("on_ground", false))
		if bool(res.get("collided_x", false)):
			velocity.x = 0.0
		if bool(res.get("collided_y", false)):
			velocity.y = 0.0
		if bool(res.get("collided_z", false)):
			velocity.z = 0.0
	else:
		global_position += velocity * delta

	_sync_player_pos(false)

func _sync_player_pos(force: bool) -> void:
	if world_bridge == null or not world_bridge.has_method("send_command_json"):
		return
	if force or global_position.distance_squared_to(_last_synced_pos) > 0.0025:
		_last_synced_pos = global_position
		world_bridge.send_command_json(JSON.stringify({
			"type": "set_player_pos",
			"x": global_position.x,
			"y": global_position.y,
			"z": global_position.z
		}))

func _raycast_target() -> Dictionary:
	if _camera == null or world_bridge == null or not world_bridge.has_method("raycast_voxel"):
		return {}
	var origin := _camera.global_position
	var dir := -_camera.global_transform.basis.z.normalized()
	return world_bridge.raycast_voxel(origin.x, origin.y, origin.z, dir.x, dir.y, dir.z, REACH_DISTANCE)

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
		if _audio_manager != null and _audio_manager.has_method("play_block_sfx_3d"):
			_audio_manager.play_block_sfx_3d(bkey, "break", Vector3(hx + 0.5, hy + 0.5, hz + 0.5))
		elif _audio_manager != null and _audio_manager.has_method("play_sfx_3d"):
			_audio_manager.play_sfx_3d("block_break", Vector3(hx + 0.5, hy + 0.5, hz + 0.5))

func _place_target() -> void:
	var hit := _raycast_target()
	if hit.get("hit", false) and world_bridge.has_method("send_command_json"):
		var px := int(hit.get("x", 0)) + int(hit.get("nx", 0))
		var py := int(hit.get("y", 0)) + int(hit.get("ny", 0))
		var pz := int(hit.get("z", 0)) + int(hit.get("nz", 0))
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
