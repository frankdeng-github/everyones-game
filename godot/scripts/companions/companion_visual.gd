extends Node3D
class_name CompanionVisual

@export var bob_speed: float = 4.5
@export var bob_amplitude: float = 0.08

var _sprite: Sprite3D
var _badge: Label3D
var _base_pos: Vector3 = Vector3.ZERO
var _time: float = 0.0
var _pulse_timer: float = 0.0
var _mode: String = "follow"

func _ready() -> void:
	_sprite = Sprite3D.new()
	_sprite.billboard = BaseMaterial3D.BILLBOARD_FIXED_Y
	_sprite.texture_filter = BaseMaterial3D.TEXTURE_FILTER_NEAREST
	_sprite.pixel_size = 0.05
	_sprite.offset = Vector2(0, 12)
	var tex_path := ProjectSettings.globalize_path("res://../assets/sprites/companion.png")
	var img: Image = null
	if FileAccess.file_exists(tex_path):
		img = Image.load_from_file(tex_path)
	if img == null:
		img = Image.create(16, 24, false, Image.FORMAT_RGBA8)
		img.fill(Color(0.35, 0.85, 0.95, 1.0))
	_sprite.texture = ImageTexture.create_from_image(img)
	add_child(_sprite)

	_badge = Label3D.new()
	_badge.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	_badge.position = Vector3(0, 1.45, 0)
	_badge.font_size = 24
	_badge.outline_size = 6
	_badge.modulate = Color(0.95, 0.98, 1.0, 1.0)
	_badge.text = _mode
	add_child(_badge)

func apply_state(pos: Vector3, mode: String) -> void:
	var moved := pos.distance_to(_base_pos) > 0.02
	_base_pos = pos
	if mode != _mode:
		_mode = mode
		if _badge:
			_badge.text = _mode
	if _mode == "harvest" or _mode == "deposit":
		_pulse_timer = 0.35
	if not moved:
		global_position = _base_pos

func trigger_harvest_pulse() -> void:
	_pulse_timer = 0.4

func _process(delta: float) -> void:
	_time += delta
	var bob := sin(_time * bob_speed) * bob_amplitude
	global_position = _base_pos + Vector3(0.0, bob, 0.0)
	if _pulse_timer > 0.0:
		_pulse_timer = max(0.0, _pulse_timer - delta)
		var s := 1.0 + sin((_pulse_timer / 0.4) * PI) * 0.25
		_sprite.scale = Vector3(s, s, s)
	else:
		_sprite.scale = Vector3.ONE
