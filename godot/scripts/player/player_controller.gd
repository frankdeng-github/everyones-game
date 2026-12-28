extends CharacterBody3D
class_name PlayerController

signal camera_mode_changed(is_first_person: bool)
signal hotbar_selected(slot_index: int)
signal craft_toggled

const MOVE_SPEED: float = 6.5
const JUMP_VELOCITY: float = 6.2
const GRAVITY: float = 18.0
const MOUSE_SENSITIVITY: float = 0.0025
const THIRD_PERSON_PITCH_DEG: float = -38.0
const THIRD_PERSON_DISTANCE: float = 7.5
const REACH_DISTANCE: float = 5.5

var is_first_person: bool = false
var selected_hotbar_index: int = 0
var hotbar_items: Array[String] = [
	"dirt", "stone", "cobblestone", "oak_log", "planks", "sand", "camp_beacon", "dirt", "stone"
]

var _yaw: float = 0.0
var _pitch: float = deg_to_rad(THIRD_PERSON_PITCH_DEG)
var _spring_arm: SpringArm3D
var _camera: Camera3D
var _hero_sprite: Sprite3D
var _voxel_cursor: Node3D
var _world_node: Node
var _walk_time: float = 0.0

func _ready() -> void:
	_setup_collision()
	_setup_hero_sprite()
	_setup_camera_rig()
	_voxel_cursor = get_node_or_null("../VoxelCursor")
	_build_cursor_wireframe()
	_world_node = get_node_or_null("../PixelRealmWorld")
	Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
	_apply_camera_mode()
	call_deferred("_snap_to_surface")

func _snap_to_surface() -> void:
	if _world_node != null and _world_node.has_method("get_surface_height"):
		var sy: int = _world_node.get_surface_height(int(floor(global_position.x)), int(floor(global_position.z)))
		global_position.y = float(sy) + 1.5
	_sync_hotbar_from_snapshot()

func _sync_hotbar_from_snapshot() -> void:
	if _world_node == null or not _world_node.has_method("get_snapshot_json"):
		return
	var parsed = JSON.parse_string(_world_node.get_snapshot_json())
	if typeof(parsed) == TYPE_DICTIONARY and parsed.has("hotbar") and typeof(parsed["hotbar"]) == TYPE_ARRAY:
		var hb: Array = parsed["hotbar"]
		for i in range(min(9, hb.size())):
			if typeof(hb[i]) == TYPE_DICTIONARY and hb[i].has("item_key"):
				hotbar_items[i] = str(hb[i]["item_key"])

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
	var tex_path := ProjectSettings.globalize_path("res://../assets/sprites/hero.png")
	var img: Image = null
	if FileAccess.file_exists(tex_path):
		img = Image.load_from_file(tex_path)
	if img == null:
		img = Image.create(16, 24, false, Image.FORMAT_RGBA8)
		img.fill(Color(0.95, 0.72, 0.28, 1.0))
	_hero_sprite.texture = ImageTexture.create_from_image(img)
	add_child(_hero_sprite)

func _setup_camera_rig() -> void:
	_spring_arm = SpringArm3D.new()
	_spring_arm.name = "CameraSpringArm"
	_spring_arm.position = Vector3(0, 1.35, 0)
	_spring_arm.spring_length = THIRD_PERSON_DISTANCE
	_spring_arm.rotation.x = deg_to_rad(THIRD_PERSON_PITCH_DEG)
	add_child(_spring_arm)

	_camera = Camera3D.new()
	_camera.name = "PlayerCamera"
	_camera.current = true
	_spring_arm.add_child(_camera)

func _build_cursor_wireframe() -> void:
	if _voxel_cursor == null:
		return
	if _voxel_cursor.get_child_count() > 0:
		return
	var mi := MeshInstance3D.new()
	var im := ImmediateMesh.new()
	var mat := StandardMaterial3D.new()
	mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	mat.albedo_color = Color(1.0, 0.95, 0.4, 0.95)
	im.surface_begin(Mesh.PRIMITIVE_LINES, mat)
	var corners := [
		Vector3(0, 0, 0), Vector3(1, 0, 0), Vector3(1, 0, 1), Vector3(0, 0, 1),
		Vector3(0, 1, 0), Vector3(1, 1, 0), Vector3(1, 1, 1), Vector3(0, 1, 1)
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

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		_yaw -= event.relative.x * MOUSE_SENSITIVITY
		_pitch = clamp(_pitch - event.relative.y * MOUSE_SENSITIVITY, deg_to_rad(-85.0), deg_to_rad(75.0))
		rotation.y = _yaw
		if _spring_arm != null:
			_spring_arm.rotation.x = _pitch

	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == KEY_ESCAPE:
			if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
				Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
			else:
				Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

	if event.is_action_pressed("toggle_camera"):
		is_first_person = not is_first_person
		_apply_camera_mode()
		camera_mode_changed.emit(is_first_person)

	if event.is_action_pressed("toggle_craft"):
		craft_toggled.emit()

	if event.is_action_pressed("save_world"):
		if _world_node != null and _world_node.has_method("save_all_dirty"):
			_world_node.save_all_dirty()

	for i in range(9):
		if event.is_action_pressed("hotbar_%d" % (i + 1)):
			selected_hotbar_index = i
			hotbar_selected.emit(i)

	if event.is_action_pressed("dig"):
		_send_voxel_action(true)
	elif event.is_action_pressed("place"):
		_send_voxel_action(false)

func _apply_camera_mode() -> void:
	if _spring_arm == null:
		return
	if is_first_person:
		_spring_arm.spring_length = 0.0
		_hero_sprite.visible = false
	else:
		_spring_arm.spring_length = THIRD_PERSON_DISTANCE
		_pitch = deg_to_rad(THIRD_PERSON_PITCH_DEG)
		_spring_arm.rotation.x = _pitch
		_hero_sprite.visible = true

func _physics_process(delta: float) -> void:
	if not is_on_floor():
		velocity.y -= GRAVITY * delta
	elif Input.is_action_just_pressed("jump"):
		velocity.y = JUMP_VELOCITY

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
		_walk_time += delta * 10.0
		_hero_sprite.position.y = 0.66 + abs(sin(_walk_time)) * 0.07
		if abs(input_dir.x) > 0.1:
			_hero_sprite.flip_h = input_dir.x < 0.0
		_send_move_command(move_dir * MOVE_SPEED * delta)
	else:
		velocity.x = move_toward(velocity.x, 0.0, MOVE_SPEED)
		velocity.z = move_toward(velocity.z, 0.0, MOVE_SPEED)
		_hero_sprite.position.y = 0.66

	move_and_slide()
	_update_voxel_cursor()

func _get_target_voxel() -> Dictionary:
	if _camera == null or _world_node == null:
		return {}
	var origin := _camera.global_position
	var dir := -_camera.global_transform.basis.z.normalized()
	if _world_node.has_method("raycast_voxel"):
		var hit: Dictionary = _world_node.raycast_voxel(origin.x, origin.y, origin.z, dir.x, dir.y, dir.z, REACH_DISTANCE)
		if hit.get("hit", false):
			return {
				"pos": Vector3i(int(hit.get("x", 0)), int(hit.get("y", 0)), int(hit.get("z", 0))),
				"place_pos": Vector3i(int(hit.get("place_x", 0)), int(hit.get("place_y", 0)), int(hit.get("place_z", 0)))
			}
	return {}

func _update_voxel_cursor() -> void:
	if _voxel_cursor == null:
		return
	var hit := _get_target_voxel()
	if hit.is_empty():
		_voxel_cursor.visible = false
		return
	var p: Vector3i = hit["pos"]
	_voxel_cursor.global_position = Vector3(p.x, p.y, p.z)
	_voxel_cursor.visible = true

func _send_move_command(delta_pos: Vector3) -> void:
	if _world_node == null or not _world_node.has_method("send_command_json"):
		return
	var payload := JSON.stringify({"type": "move_player", "dx": delta_pos.x, "dy": delta_pos.y, "dz": delta_pos.z})
	_world_node.send_command_json(payload)

func _send_voxel_action(is_dig: bool) -> void:
	if _world_node == null or not _world_node.has_method("send_command_json"):
		return
	var hit := _get_target_voxel()
	if hit.is_empty():
		return
	if is_dig:
		var p: Vector3i = hit["pos"]
		_world_node.send_command_json(JSON.stringify({"type": "break_block", "x": p.x, "y": p.y, "z": p.z}))
	else:
		var p: Vector3i = hit["place_pos"]
		var item_key := hotbar_items[clamp(selected_hotbar_index, 0, hotbar_items.size() - 1)]
		_world_node.send_command_json(JSON.stringify({"type": "place_block", "x": p.x, "y": p.y, "z": p.z, "item_key": item_key}))
