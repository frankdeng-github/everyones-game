extends Node3D
class_name CompanionVisual

const ModelLoader = preload("res://scripts/entities/entity_model_loader.gd")

@export var bob_speed: float = 4.5
@export var bob_amplitude: float = 0.08

var _sprite: Sprite3D
var _model_holder: Node3D
var _model_root: Node3D
var _current_model_key: String = ""
var _current_visual_type: String = "sprite_2d"
var _badge: Label3D
var _base_pos: Vector3 = Vector3.ZERO
var _render_pos: Vector3 = Vector3.ZERO
var _has_state: bool = false
var _walk_phase: float = 0.0
var _move_weight: float = 0.0
var _move_hold_timer: float = 0.0
var _target_yaw: float = 0.0
var _height: float = 1.2
var _time: float = 0.0
var _pulse_timer: float = 0.0
var _mode: String = "follow"

func _ready() -> void:
	_sprite = Sprite3D.new()
	_sprite.billboard = BaseMaterial3D.BILLBOARD_FIXED_Y
	_sprite.texture_filter = BaseMaterial3D.TEXTURE_FILTER_NEAREST
	_sprite.pixel_size = 0.05
	_sprite.offset = Vector2(0, 12)
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	var img: Image = null
	if not env_proj.is_empty():
		var proj_tex := env_proj.path_join("assets/sprites/companion.png")
		if FileAccess.file_exists(proj_tex):
			img = Image.load_from_file(proj_tex)
	if img == null:
		var tex_path := ProjectSettings.globalize_path("res://../assets/sprites/companion.png")
		if FileAccess.file_exists(tex_path):
			img = Image.load_from_file(tex_path)
	if img == null:
		img = Image.create(16, 24, false, Image.FORMAT_RGBA8)
		img.fill(Color(0.35, 0.85, 0.95, 1.0))
	_sprite.texture = ImageTexture.create_from_image(img)
	add_child(_sprite)

	_model_holder = Node3D.new()
	_model_holder.name = "CompanionModelHolder"
	_model_holder.visible = false
	add_child(_model_holder)

	_badge = Label3D.new()
	_badge.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	_badge.position = Vector3(0, 1.45, 0)
	_badge.font_size = 24
	_badge.outline_size = 6
	_badge.modulate = Color(0.95, 0.98, 1.0, 1.0)
	_badge.text = _mode
	add_child(_badge)

func apply_visual(visual_type: String, model_key: String) -> void:
	var wants_3d := visual_type == "voxel_model" or visual_type == "model_3d"
	if wants_3d and not model_key.is_empty():
		if model_key != _current_model_key or visual_type != _current_visual_type or _model_root == null:
			_current_model_key = model_key
			_current_visual_type = visual_type
			if _model_root != null:
				_model_root.queue_free()
				_model_root = null
			_model_root = ModelLoader.load_model(model_key)
			if _model_root != null:
				_model_holder.add_child(_model_root)
		if _model_root != null:
			_model_holder.visible = true
			_sprite.visible = false
			return
	_current_visual_type = visual_type
	_model_holder.visible = false
	_sprite.visible = true

func apply_state(pos: Vector3, mode: String) -> void:
	if not _has_state:
		_has_state = true
		_base_pos = pos
		_render_pos = pos
		global_position = pos
		_move_weight = 0.0
		_move_hold_timer = 0.0
	else:
		var snap_horiz := Vector2(pos.x - _base_pos.x, pos.z - _base_pos.z).length()
		if pos.distance_to(_base_pos) > 6.0:
			_render_pos = pos
			global_position = pos
			_move_weight = 0.0
			_move_hold_timer = 0.0
		elif snap_horiz > 0.005:
			_move_hold_timer = 0.16
			_target_yaw = atan2(pos.x - _base_pos.x, pos.z - _base_pos.z)
		_base_pos = pos
	if mode != _mode:
		_mode = mode
		if _badge:
			_badge.text = _mode
	if _mode == "harvest" or _mode == "deposit":
		_pulse_timer = 0.35

func _process(delta: float) -> void:
	_time += delta
	var prev_render := _render_pos
	if not _has_state:
		_render_pos = _base_pos
	else:
		_render_pos = _render_pos.lerp(_base_pos, clampf(delta * 16.0, 0.0, 1.0))
	var horiz_dist := Vector2(_render_pos.x - prev_render.x, _render_pos.z - prev_render.z).length()
	if horiz_dist > 2.5:
		horiz_dist = 0.0
	if _move_hold_timer > 0.0:
		_move_hold_timer = maxf(0.0, _move_hold_timer - delta)
	var moving_now := horiz_dist > 0.0005 or _move_hold_timer > 0.0
	if horiz_dist > 0.0005:
		_walk_phase = ModelLoader.advance_walk_phase_for_model(_walk_phase, horiz_dist, _model_root, _height)
	_move_weight = move_toward(_move_weight, 1.0 if moving_now else 0.0, delta * 10.0)

	if _pulse_timer > 0.0:
		_pulse_timer = max(0.0, _pulse_timer - delta)
		var s := 1.0 + sin((_pulse_timer / 0.4) * PI) * 0.25
		_sprite.scale = Vector3(s, s, s)
		if _model_holder != null:
			_model_holder.scale = Vector3(s, s, s)
	else:
		_sprite.scale = Vector3.ONE
		if _model_holder != null:
			_model_holder.scale = Vector3.ONE

	if _model_root != null and _model_holder != null and _model_holder.visible:
		global_position = _render_pos
		_model_holder.rotation.y = lerp_angle(_model_holder.rotation.y, _target_yaw, 1.0 - exp(-12.0 * delta))
		ModelLoader.animate_model(
			_model_root,
			_time,
			_move_weight > 0.01,
			_pulse_timer > 0.0,
			false,
			_walk_phase,
			_move_weight,
			"",
			false,
			0.0,
			delta
		)
		return
	var bob := sin(_time * bob_speed) * bob_amplitude
	global_position = _render_pos + Vector3(0.0, bob, 0.0)
