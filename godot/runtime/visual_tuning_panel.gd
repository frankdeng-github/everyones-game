extends PanelContainer
class_name VisualTuningPanel

## Unified Game Menu (Esc) & Real-time Visual/Weather/Game-Feel Tuning Lab (F4).
## Features a direct draggable UI scale slider (80%-250%) for crisp vector scaling on
## 1080p/1440p/4K displays, plus edge/corner window resizing and draggable header.
## Self-contained runtime UI module with zero editor dependencies.

signal profile_saved(path: String)
signal panel_closed
signal resume_requested
signal save_world_requested
signal open_workbench_requested
signal open_licenses_requested
signal command_requested(command_line: String)
signal camera_toggle_requested
signal camera_shortcut_changed(key_label: String)

const ControlBindings = preload("res://runtime/control_bindings.gd")

const QUALITY_TIERS: Array[String] = ["low", "medium", "high"]
const QUALITY_LABELS: Array[String] = ["流畅（低）", "均衡（中）", "精致（高）"]
const WEATHER_MODES: Array[String] = ["clear", "rain", "thunder"]
const TONEMAP_MODES: Array[String] = ["agx", "aces", "filmic", "linear"]
const GI_MODES: Array[String] = ["auto", "none", "ssil", "sdfgi"]
const LAYOUT_SETTINGS_PATH: String = "user://visual_lab_layout.json"

const RESIZE_MARGIN: float = 10.0
const MIN_FLOATING_SIZE: Vector2 = Vector2(420.0, 360.0)
const DEFAULT_FLOATING_MIN_WIDTH: float = 560.0
const DEFAULT_FLOATING_MAX_WIDTH: float = 860.0
const DEFAULT_FLOATING_MAX_HEIGHT: float = 960.0
const MIN_UI_SCALE: float = 0.80
const MAX_UI_SCALE: float = 2.50

const EDGE_NONE: int = 0
const EDGE_LEFT: int = 1
const EDGE_RIGHT: int = 2
const EDGE_TOP: int = 4
const EDGE_BOTTOM: int = 8

var _visual_env: Node = null
var _audio_manager: Node = null
var _world_node: Node = null
var _player_node: Node = null
var _profile: Dictionary = {}
var _controls: Dictionary = {} # "section.key" -> Dictionary
var _syncing: bool = false
var _syncing_audio: bool = false

var _show_close_button: bool = true
var _floating_resizable: bool = true
var _include_game_tab: bool = false
var _active_tab: int = 1 # 0 = Game & Audio (Esc), 1 = Visual & Weather Lab (F4)
var _layout_initialized: bool = false

var _ui_scale: float = 1.15
var _applied_ui_scale: float = -1.0
var _scaling_guard: bool = false
var _desired_floating_size: Vector2 = Vector2.ZERO
var _fps_accum: float = 0.0
var _smoothed_frame_ms: float = 16.6

var _panel_style: StyleBoxFlat = null
var _root_vb: VBoxContainer = null
var _header_bar: HBoxContainer = null
var _tab_game_btn: Button = null
var _tab_visual_btn: Button = null
var _fps_label: Label = null
var _scale_slider: HSlider = null
var _scale_val_lbl: Label = null
var _game_tab_scroll: ScrollContainer = null
var _game_tab_vb: VBoxContainer = null
var _visual_tab_root: VBoxContainer = null
var _visual_body_vb: VBoxContainer = null
var _action_flow: HFlowContainer = null
var _status_label: Label = null
var _tier_opt: OptionButton = null
var _game_tier_opt: OptionButton = null
var _bypass_check: CheckBox = null
var _resize_grip: Control = null
var _scaled_nodes: Array[Dictionary] = []

# Game & Audio tab controls
var _mute_check: CheckBox = null
var _master_slider: HSlider = null
var _master_val_lbl: Label = null
var _sfx_slider: HSlider = null
var _sfx_val_lbl: Label = null
var _ambient_slider: HSlider = null
var _ambient_val_lbl: Label = null
var _bgm_slider: HSlider = null
var _bgm_val_lbl: Label = null
var _camera_mode_btn: Button = null
var _camera_key_btn: Button = null
var _camera_key_reset_btn: Button = null
var _capturing_camera_key: bool = false
var _camera_is_first_person: bool = false

var _dragging_move: bool = false
var _resize_mask: int = EDGE_NONE
var _drag_start_mouse: Vector2 = Vector2.ZERO
var _drag_start_pos: Vector2 = Vector2.ZERO
var _drag_start_size: Vector2 = Vector2.ZERO


func _ready() -> void:
	_apply_panel_style()
	_build_ui()
	var vp := get_viewport()
	if vp != null and vp.has_signal("size_changed"):
		vp.size_changed.connect(_clamp_floating_to_viewport)
	if _floating_resizable:
		call_deferred("apply_initial_floating_layout")
	else:
		_ui_scale = 1.0
		call_deferred("_apply_ui_scale", true)


func configure_mode(show_close_button: bool, floating_resizable: bool = true, include_game_tab: bool = false) -> void:
	_show_close_button = show_close_button
	_floating_resizable = floating_resizable
	_include_game_tab = include_game_tab
	_active_tab = 0 if include_game_tab else 1
	if not _floating_resizable:
		custom_minimum_size = Vector2(440, 420)
		if _resize_grip != null:
			_resize_grip.visible = false
	else:
		custom_minimum_size = MIN_FLOATING_SIZE
		if _resize_grip != null:
			_resize_grip.visible = true


func bind_runtime_services(visual_env: Node, audio_manager: Node = null, world_node: Node = null, player_node: Node = null) -> void:
	_audio_manager = audio_manager
	_world_node = world_node
	_player_node = player_node
	bind_controller(visual_env)
	sync_audio_controls()
	sync_camera_controls()


func bind_controller(visual_env: Node) -> void:
	_visual_env = visual_env
	if _visual_env != null and _visual_env.has_signal("profile_applied"):
		var cb := Callable(self, "_on_external_profile_applied")
		if not _visual_env.is_connected("profile_applied", cb):
			_visual_env.connect("profile_applied", cb)
	sync_from_controller()


func set_active_tab(tab_idx: int) -> void:
	cancel_shortcut_capture()
	if not _include_game_tab:
		_active_tab = 1
	else:
		_active_tab = clampi(tab_idx, 0, 1)
	_refresh_tab_visibility()
	if _active_tab == 0:
		sync_audio_controls()
		sync_camera_controls()
	else:
		sync_from_controller()


func get_active_tab() -> int:
	return _active_tab


func apply_initial_floating_layout() -> void:
	if not _floating_resizable or _layout_initialized:
		return
	_layout_initialized = true
	anchor_left = 0.0
	anchor_top = 0.0
	anchor_right = 0.0
	anchor_bottom = 0.0
	if not _load_floating_layout():
		reset_floating_layout()
	else:
		_clamp_floating_to_viewport()


func reset_floating_layout() -> void:
	if not _floating_resizable:
		return
	var vp_size := _get_viewport_size()
	# Choose a crisp default scale proportional to display height (1.15x at 720p, ~1.5x at 1440p, ~1.85x at 4K).
	_ui_scale = snappedf(clampf(vp_size.y / 840.0, 1.05, 1.85), 0.05)
	var max_w := maxf(MIN_FLOATING_SIZE.x, vp_size.x - 36.0)
	var max_h := maxf(MIN_FLOATING_SIZE.y, vp_size.y - 32.0)
	var target_w := clampf(520.0 * _ui_scale, DEFAULT_FLOATING_MIN_WIDTH, minf(DEFAULT_FLOATING_MAX_WIDTH * 1.25, vp_size.x * 0.56))
	var target_h := clampf(vp_size.y * 0.88, 520.0, minf(DEFAULT_FLOATING_MAX_HEIGHT * 1.35, vp_size.y - 32.0))
	var w := clampf(target_w, MIN_FLOATING_SIZE.x, max_w)
	var h := clampf(target_h, MIN_FLOATING_SIZE.y, max_h)
	_desired_floating_size = Vector2(w, h)
	_apply_ui_scale(true)
	size = _desired_floating_size
	position = Vector2(maxf(16.0, vp_size.x - w - 18.0), maxf(16.0, (vp_size.y - h) * 0.5))
	_save_floating_layout()


func set_floating_rect(pos: Vector2, sz: Vector2) -> void:
	if not _floating_resizable:
		return
	_layout_initialized = true
	anchor_left = 0.0
	anchor_top = 0.0
	anchor_right = 0.0
	anchor_bottom = 0.0
	var vp_size := _get_viewport_size()
	var max_w := maxf(MIN_FLOATING_SIZE.x, vp_size.x - 24.0)
	var max_h := maxf(MIN_FLOATING_SIZE.y, vp_size.y - 24.0)
	_desired_floating_size = Vector2(
		clampf(sz.x, MIN_FLOATING_SIZE.x, max_w),
		clampf(sz.y, MIN_FLOATING_SIZE.y, max_h)
	)
	_apply_ui_scale(true)
	position = pos
	size = _desired_floating_size
	_clamp_floating_to_viewport()


func set_ui_scale(scale_val: float, persist: bool = true) -> void:
	var clamped := snappedf(clampf(scale_val, MIN_UI_SCALE, MAX_UI_SCALE), 0.05)
	_ui_scale = clamped
	if _floating_resizable and _desired_floating_size.x > 100.0:
		# Gently grow panel width if needed so enlarged text always stays breathable.
		var vp_size := _get_viewport_size()
		var min_breathable_w := clampf(460.0 * _ui_scale, MIN_FLOATING_SIZE.x, maxf(MIN_FLOATING_SIZE.x, vp_size.x - 24.0))
		if _desired_floating_size.x < min_breathable_w:
			_desired_floating_size.x = min_breathable_w
	_apply_ui_scale(true)
	if _floating_resizable and _desired_floating_size.x > 100.0:
		size = _desired_floating_size
		_clamp_floating_to_viewport()
	if persist:
		_save_floating_layout()


func set_font_zoom(zoom: float) -> void:
	set_ui_scale(zoom, true)


func get_effective_ui_scale() -> float:
	return _ui_scale


func get_body_font_size() -> int:
	return maxi(11, int(round(14.0 * _ui_scale)))


func _get_viewport_size() -> Vector2:
	var vp := get_viewport()
	if vp != null:
		var r := vp.get_visible_rect().size
		if r.x > 100.0 and r.y > 100.0:
			return r
	return Vector2(1280.0, 720.0)


func _clamp_floating_to_viewport() -> void:
	if not _floating_resizable or not _layout_initialized:
		return
	var vp_size := _get_viewport_size()
	var max_w := maxf(MIN_FLOATING_SIZE.x, vp_size.x - 24.0)
	var max_h := maxf(MIN_FLOATING_SIZE.y, vp_size.y - 24.0)
	size = Vector2(clampf(size.x, MIN_FLOATING_SIZE.x, max_w), clampf(size.y, MIN_FLOATING_SIZE.y, max_h))
	position = Vector2(
		clampf(position.x, 8.0, maxf(8.0, vp_size.x - size.x - 8.0)),
		clampf(position.y, 8.0, maxf(8.0, vp_size.y - size.y - 8.0))
	)


func _apply_ui_scale(force: bool = false) -> void:
	if _scaling_guard:
		return
	var s := clampf(_ui_scale, MIN_UI_SCALE, MAX_UI_SCALE)
	if not force and absf(s - _applied_ui_scale) < 0.01:
		return
	_scaling_guard = true
	_applied_ui_scale = s

	if _scale_slider != null and absf(_scale_slider.value - s * 100.0) > 0.5:
		_scale_slider.set_value_no_signal(round(s * 100.0))
	if _scale_val_lbl != null:
		_scale_val_lbl.text = "%d%%" % int(round(s * 100.0))

	if _panel_style != null:
		var pad_h := int(round(14.0 * clampf(s, 0.9, 1.5)))
		var pad_v := int(round(10.0 * clampf(s, 0.9, 1.4)))
		_panel_style.content_margin_left = pad_h
		_panel_style.content_margin_right = pad_h
		_panel_style.content_margin_top = pad_v
		_panel_style.content_margin_bottom = pad_v
	if _root_vb != null:
		_root_vb.add_theme_constant_override("separation", maxi(6, int(round(8.0 * clampf(s, 0.85, 1.6)))))
	if _visual_body_vb != null:
		_visual_body_vb.add_theme_constant_override("separation", maxi(6, int(round(8.0 * clampf(s, 0.85, 1.6)))))
	if _game_tab_vb != null:
		_game_tab_vb.add_theme_constant_override("separation", maxi(8, int(round(10.0 * clampf(s, 0.85, 1.6)))))
	if _action_flow != null:
		_action_flow.add_theme_constant_override("h_separation", maxi(6, int(round(8.0 * clampf(s, 0.85, 1.6)))))
		_action_flow.add_theme_constant_override("v_separation", maxi(6, int(round(6.0 * clampf(s, 0.85, 1.6)))))

	var panel_w := _desired_floating_size.x if _desired_floating_size.x > 200.0 else (size.x if size.x > 200.0 else DEFAULT_FLOATING_MIN_WIDTH)
	var max_label_w := maxf(130.0, panel_w * 0.44)
	for entry in _scaled_nodes:
		var node: Control = entry.get("node", null) as Control
		if node == null or not is_instance_valid(node):
			continue
		var kind := str(entry.get("kind", ""))
		var base_font := int(entry.get("base_font", 0))
		if base_font > 0:
			var fsz := maxi(10, int(round(float(base_font) * s)))
			node.add_theme_font_size_override("font_size", fsz)
			if node is OptionButton:
				var popup := (node as OptionButton).get_popup()
				if popup != null:
					popup.add_theme_font_size_override("font_size", fsz)
		match kind:
			"slider_row":
				node.custom_minimum_size = Vector2(0.0, round(28.0 * s))
			"option_row":
				node.custom_minimum_size = Vector2(0.0, round(30.0 * s))
			"slider_label":
				node.custom_minimum_size = Vector2(minf(round(168.0 * s), max_label_w), 0.0)
			"audio_label":
				node.custom_minimum_size = Vector2(minf(round(94.0 * s), max_label_w * 0.7), 0.0)
			"slider_val":
				node.custom_minimum_size = Vector2(round(56.0 * s), 0.0)
			"slider":
				node.custom_minimum_size = Vector2(maxf(72.0, round(92.0 * clampf(s, 0.8, 1.3))), round(22.0 * s))
			"check":
				node.custom_minimum_size = Vector2(0.0, round(28.0 * s))
			"opt_inline":
				node.custom_minimum_size = Vector2(minf(round(132.0 * s), panel_w * 0.36), round(28.0 * s))
			"tier_opt":
				node.custom_minimum_size = Vector2(minf(round(142.0 * s), panel_w * 0.38), round(30.0 * s))
			"action_btn":
				node.custom_minimum_size = Vector2(0.0, round(30.0 * s))
			"hero_btn":
				node.custom_minimum_size = Vector2(0.0, round(38.0 * s))
			"tab_btn":
				node.custom_minimum_size = Vector2(0.0, round(32.0 * clampf(s, 0.9, 1.65)))
			"header_btn":
				node.custom_minimum_size = Vector2(0.0, round(26.0 * clampf(s, 0.9, 1.55)))
	_scaling_guard = false


func _process(delta: float) -> void:
	if not visible or _fps_label == null:
		return
	var frame_ms := clampf(delta * 1000.0, 0.1, 250.0)
	_smoothed_frame_ms = lerpf(_smoothed_frame_ms, frame_ms, 0.18)
	_fps_accum += delta
	if _fps_accum >= 0.25:
		_fps_accum = 0.0
		var fps := int(round(1000.0 / maxf(_smoothed_frame_ms, 0.1)))
		_fps_label.text = "%d FPS · %.1fms" % [fps, _smoothed_frame_ms]


func _hit_resize_edges(local_pos: Vector2) -> int:
	if not _floating_resizable:
		return EDGE_NONE
	var mask := EDGE_NONE
	if local_pos.x <= RESIZE_MARGIN:
		mask |= EDGE_LEFT
	elif local_pos.x >= size.x - RESIZE_MARGIN:
		mask |= EDGE_RIGHT
	if local_pos.y <= RESIZE_MARGIN:
		mask |= EDGE_TOP
	elif local_pos.y >= size.y - RESIZE_MARGIN:
		mask |= EDGE_BOTTOM
	if local_pos.x >= size.x - 24.0 and local_pos.y >= size.y - 24.0:
		mask = EDGE_RIGHT | EDGE_BOTTOM
	return mask


func _cursor_for_edge_mask(mask: int) -> CursorShape:
	if mask == (EDGE_LEFT | EDGE_TOP) or mask == (EDGE_RIGHT | EDGE_BOTTOM):
		return Control.CURSOR_FDIAGSIZE
	if mask == (EDGE_RIGHT | EDGE_TOP) or mask == (EDGE_LEFT | EDGE_BOTTOM):
		return Control.CURSOR_BDIAGSIZE
	if (mask & (EDGE_LEFT | EDGE_RIGHT)) != 0:
		return Control.CURSOR_HSIZE
	if (mask & (EDGE_TOP | EDGE_BOTTOM)) != 0:
		return Control.CURSOR_VSIZE
	return Control.CURSOR_ARROW


func _gui_input(event: InputEvent) -> void:
	if not _floating_resizable:
		return
	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT:
		var mb := event as InputEventMouseButton
		if mb.pressed:
			var mask := _hit_resize_edges(mb.position)
			if mask != EDGE_NONE:
				_resize_mask = mask
				_dragging_move = false
				_drag_start_mouse = get_viewport().get_mouse_position()
				_drag_start_pos = position
				_drag_start_size = size
				accept_event()
		else:
			if _resize_mask != EDGE_NONE or _dragging_move:
				_resize_mask = EDGE_NONE
				_dragging_move = false
				_save_floating_layout()
				accept_event()
	elif event is InputEventMouseMotion:
		var mm := event as InputEventMouseMotion
		if _resize_mask != EDGE_NONE:
			_apply_resize_delta(get_viewport().get_mouse_position() - _drag_start_mouse)
			accept_event()
		elif _dragging_move:
			position = _drag_start_pos + (get_viewport().get_mouse_position() - _drag_start_mouse)
			_clamp_floating_to_viewport()
			accept_event()
		else:
			mouse_default_cursor_shape = _cursor_for_edge_mask(_hit_resize_edges(mm.position))


func _input(event: InputEvent) -> void:
	if _capturing_camera_key:
		if not visible:
			cancel_shortcut_capture()
			return
		if event is InputEventKey and event.pressed and not event.echo:
			var ke := event as InputEventKey
			var kc := ControlBindings.event_keycode(ke)
			var vp := get_viewport()
			if kc == KEY_ESCAPE:
				cancel_shortcut_capture()
				if vp != null:
					vp.set_input_as_handled()
				return
			if ControlBindings.is_bindable_keycode(kc):
				apply_camera_shortcut_keycode(kc, true)
			else:
				cancel_shortcut_capture()
			if vp != null:
				vp.set_input_as_handled()
		return
	if not visible or not _floating_resizable:
		return
	if not _dragging_move and _resize_mask == EDGE_NONE:
		return
	if event is InputEventMouseMotion:
		var delta_m := get_viewport().get_mouse_position() - _drag_start_mouse
		if _resize_mask != EDGE_NONE:
			_apply_resize_delta(delta_m)
		elif _dragging_move:
			position = _drag_start_pos + delta_m
			_clamp_floating_to_viewport()
	elif event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT and not event.pressed:
		_dragging_move = false
		_resize_mask = EDGE_NONE
		_save_floating_layout()


func _apply_resize_delta(delta_m: Vector2) -> void:
	var vp_size := _get_viewport_size()
	var max_w := maxf(MIN_FLOATING_SIZE.x, vp_size.x - 16.0)
	var max_h := maxf(MIN_FLOATING_SIZE.y, vp_size.y - 16.0)
	var new_pos := _drag_start_pos
	var new_size := _drag_start_size

	if (_resize_mask & EDGE_RIGHT) != 0:
		new_size.x = clampf(_drag_start_size.x + delta_m.x, MIN_FLOATING_SIZE.x, max_w - new_pos.x)
	if (_resize_mask & EDGE_LEFT) != 0:
		var target_w := clampf(_drag_start_size.x - delta_m.x, MIN_FLOATING_SIZE.x, _drag_start_pos.x + _drag_start_size.x - 8.0)
		new_pos.x = _drag_start_pos.x + (_drag_start_size.x - target_w)
		new_size.x = target_w
	if (_resize_mask & EDGE_BOTTOM) != 0:
		new_size.y = clampf(_drag_start_size.y + delta_m.y, MIN_FLOATING_SIZE.y, max_h - new_pos.y)
	if (_resize_mask & EDGE_TOP) != 0:
		var target_h := clampf(_drag_start_size.y - delta_m.y, MIN_FLOATING_SIZE.y, _drag_start_pos.y + _drag_start_size.y - 8.0)
		new_pos.y = _drag_start_pos.y + (_drag_start_size.y - target_h)
		new_size.y = target_h

	_desired_floating_size = new_size
	position = new_pos
	size = new_size
	_clamp_floating_to_viewport()


func _on_header_gui_input(event: InputEvent) -> void:
	if not _floating_resizable:
		return
	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT:
		var mb := event as InputEventMouseButton
		if mb.double_click:
			reset_floating_layout()
			accept_event()
			return
		if mb.pressed:
			_dragging_move = true
			_resize_mask = EDGE_NONE
			_drag_start_mouse = get_viewport().get_mouse_position()
			_drag_start_pos = position
			accept_event()
		elif _dragging_move:
			_dragging_move = false
			_save_floating_layout()
			accept_event()


func _on_grip_gui_input(event: InputEvent) -> void:
	if not _floating_resizable:
		return
	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT:
		var mb := event as InputEventMouseButton
		if mb.pressed:
			_resize_mask = EDGE_RIGHT | EDGE_BOTTOM
			_dragging_move = false
			_drag_start_mouse = get_viewport().get_mouse_position()
			_drag_start_pos = position
			_drag_start_size = size
			accept_event()
		elif _resize_mask != EDGE_NONE:
			_resize_mask = EDGE_NONE
			_save_floating_layout()
			accept_event()


func _load_floating_layout() -> bool:
	if DisplayServer.get_name().to_lower().contains("headless"):
		return false
	if not FileAccess.file_exists(LAYOUT_SETTINGS_PATH):
		return false
	var f := FileAccess.open(LAYOUT_SETTINGS_PATH, FileAccess.READ)
	if f == null:
		return false
	var parsed = JSON.parse_string(f.get_as_text())
	f.close()
	if typeof(parsed) != TYPE_DICTIONARY:
		return false
	var d := parsed as Dictionary
	var w := float(d.get("w", 0.0))
	var h := float(d.get("h", 0.0))
	if w < MIN_FLOATING_SIZE.x or h < MIN_FLOATING_SIZE.y:
		return false
	var vp_size := _get_viewport_size()
	w = clampf(w, MIN_FLOATING_SIZE.x, maxf(MIN_FLOATING_SIZE.x, vp_size.x - 24.0))
	h = clampf(h, MIN_FLOATING_SIZE.y, maxf(MIN_FLOATING_SIZE.y, vp_size.y - 24.0))
	_ui_scale = clampf(float(d.get("ui_scale", d.get("font_zoom", 1.15))), MIN_UI_SCALE, MAX_UI_SCALE)
	_desired_floating_size = Vector2(w, h)
	_apply_ui_scale(true)
	size = _desired_floating_size
	position = Vector2(float(d.get("x", 24.0)), float(d.get("y", 24.0)))
	return true


func _save_floating_layout() -> void:
	if not _floating_resizable or DisplayServer.get_name().to_lower().contains("headless"):
		return
	var f := FileAccess.open(LAYOUT_SETTINGS_PATH, FileAccess.WRITE)
	if f == null:
		return
	f.store_string(JSON.stringify({
		"x": position.x,
		"y": position.y,
		"w": size.x,
		"h": size.y,
		"ui_scale": _ui_scale,
	}, "  "))
	f.close()


func sync_from_controller() -> void:
	if _visual_env != null and _visual_env.has_method("get_profile"):
		_profile = (_visual_env.call("get_profile") as Dictionary).duplicate(true)
	else:
		_profile = {}
	_refresh_controls_from_profile()


func is_capturing_shortcut() -> bool:
	return _capturing_camera_key


func cancel_shortcut_capture() -> void:
	_capturing_camera_key = false
	_refresh_camera_control_labels()


func set_camera_mode_state(is_first_person: bool) -> void:
	_camera_is_first_person = is_first_person
	_refresh_camera_control_labels()


func sync_camera_controls() -> void:
	if _player_node != null and _player_node.get("is_first_person") != null:
		_camera_is_first_person = bool(_player_node.get("is_first_person"))
	_refresh_camera_control_labels()


func apply_camera_shortcut_keycode(keycode: int, persist: bool = true) -> bool:
	if not ControlBindings.set_toggle_camera_keycode(keycode, persist):
		return false
	_capturing_camera_key = false
	var label := ControlBindings.get_toggle_camera_key_label()
	_refresh_camera_control_labels()
	camera_shortcut_changed.emit(label)
	return true


func reset_camera_shortcut(persist: bool = true) -> void:
	ControlBindings.reset_toggle_camera_keycode(persist)
	_capturing_camera_key = false
	var label := ControlBindings.get_toggle_camera_key_label()
	_refresh_camera_control_labels()
	camera_shortcut_changed.emit(label)


func _refresh_camera_control_labels() -> void:
	var key_lbl := ControlBindings.get_toggle_camera_key_label()
	if _camera_mode_btn != null:
		_camera_mode_btn.text = "第一人称 → 切回第三人称" if _camera_is_first_person else "第三人称 → 切换第一人称"
	if _camera_key_btn != null:
		_camera_key_btn.text = "请按新按键... (Esc 取消)" if _capturing_camera_key else ("快捷键: %s（点击改键）" % key_lbl)


func sync_audio_controls() -> void:
	if _audio_manager == null or not _audio_manager.has_method("get_audio_settings"):
		return
	var st: Dictionary = _audio_manager.call("get_audio_settings")
	_syncing_audio = true
	if _mute_check != null:
		_mute_check.button_pressed = bool(st.get("muted", false))
	var pairs := [
		[_master_slider, _master_val_lbl, float(st.get("master_volume", 1.0))],
		[_sfx_slider, _sfx_val_lbl, float(st.get("sfx_volume", 1.0))],
		[_ambient_slider, _ambient_val_lbl, float(st.get("ambient_volume", 1.0))],
		[_bgm_slider, _bgm_val_lbl, float(st.get("bgm_volume", 0.75))],
	]
	for item in pairs:
		var sl: HSlider = item[0]
		var lb: Label = item[1]
		var pct := roundf(clampf(float(item[2]), 0.0, 1.0) * 100.0)
		if sl != null:
			sl.value = pct
		if lb != null:
			lb.text = "%d%%" % int(pct)
	_syncing_audio = false


func get_working_profile() -> Dictionary:
	return _profile.duplicate(true)


func set_field(section: String, key: String, value: Variant) -> void:
	if section.is_empty():
		_profile[key] = value
	else:
		if not _profile.has(section) or typeof(_profile[section]) != TYPE_DICTIONARY:
			_profile[section] = {}
		(_profile[section] as Dictionary)[key] = value
	_refresh_controls_from_profile()
	_push_to_controller()


func save_to_project(target_path: String = "") -> Dictionary:
	_push_to_controller()
	if _visual_env == null or not _visual_env.has_method("save_profile_to_path"):
		return {"ok": false, "error": "VisualEnvironmentController not bound"}
	var res: Dictionary = _visual_env.call("save_profile_to_path", target_path)
	if bool(res.get("ok", false)):
		var saved_path := str(res.get("path", ""))
		_set_status("已保存: " + saved_path.get_file())
		profile_saved.emit(saved_path)
	else:
		_set_status("保存失败: " + str(res.get("error", "unknown")))
	return res


func _on_external_profile_applied(_p: Dictionary) -> void:
	if _syncing:
		return
	sync_from_controller()


func _push_to_controller() -> void:
	if _visual_env == null or not _visual_env.has_method("apply_profile_dict"):
		return
	_syncing = true
	_visual_env.call("apply_profile_dict", _profile)
	_syncing = false


func _set_status(msg: String) -> void:
	if _status_label != null:
		_status_label.text = msg


func _send_world_command(cmd: String, toast_label: String = "") -> void:
	if _world_node != null and _world_node.has_method("execute_command"):
		_world_node.call("execute_command", cmd)
	command_requested.emit(cmd)
	if not toast_label.is_empty():
		_set_status(toast_label)


func _apply_panel_style() -> void:
	var sb := StyleBoxFlat.new()
	sb.bg_color = Color(0.169, 0.141, 0.114, 0.95) # Deep Cedar Espresso
	sb.border_color = Color(0.560, 0.468, 0.376, 0.95)
	sb.set_border_width_all(2)
	sb.set_corner_radius_all(10)
	sb.content_margin_left = 14
	sb.content_margin_right = 14
	sb.content_margin_top = 10
	sb.content_margin_bottom = 10
	_panel_style = sb
	add_theme_stylebox_override("panel", sb)


static func _make_btn_style(bg: Color, radius: int = 6) -> StyleBoxFlat:
	var sb := StyleBoxFlat.new()
	sb.bg_color = bg
	sb.set_corner_radius_all(radius)
	sb.content_margin_left = 10
	sb.content_margin_right = 10
	sb.content_margin_top = 5
	sb.content_margin_bottom = 5
	return sb


static func _make_card_style(bg: Color) -> StyleBoxFlat:
	var sb := StyleBoxFlat.new()
	sb.bg_color = bg
	sb.border_color = Color(0.45, 0.38, 0.31, 0.65)
	sb.set_border_width_all(1)
	sb.set_corner_radius_all(8)
	sb.content_margin_left = 12
	sb.content_margin_right = 12
	sb.content_margin_top = 10
	sb.content_margin_bottom = 10
	return sb


func _reg_scaled(node: Control, kind: String, base_font: int = 0) -> void:
	_scaled_nodes.append({"node": node, "kind": kind, "base_font": base_font})


func _refresh_tab_visibility() -> void:
	var show_game := _include_game_tab and _active_tab == 0
	if _game_tab_scroll != null:
		_game_tab_scroll.visible = show_game
	if _visual_tab_root != null:
		_visual_tab_root.visible = not show_game
	if _fps_label != null:
		_fps_label.visible = not show_game
	if _tab_game_btn != null and _tab_visual_btn != null:
		var active_sb := _make_btn_style(Color(0.784, 0.353, 0.196, 1.0), 6) # Terracotta
		var idle_sb := _make_btn_style(Color(0.245, 0.205, 0.168, 0.95), 6)
		_tab_game_btn.add_theme_stylebox_override("normal", active_sb if show_game else idle_sb)
		_tab_visual_btn.add_theme_stylebox_override("normal", idle_sb if show_game else active_sb)


func _build_ui() -> void:
	if get_child_count() > 0:
		return
	clip_contents = true
	custom_minimum_size = MIN_FLOATING_SIZE if _floating_resizable else Vector2(440, 420)

	var root_vb := VBoxContainer.new()
	root_vb.add_theme_constant_override("separation", 8)
	_root_vb = root_vb
	add_child(root_vb)

	# 1. Draggable Unified Header Bar
	_header_bar = HBoxContainer.new()
	_header_bar.add_theme_constant_override("separation", 6)
	_header_bar.mouse_default_cursor_shape = Control.CURSOR_MOVE if _floating_resizable else Control.CURSOR_ARROW
	_header_bar.gui_input.connect(_on_header_gui_input)
	root_vb.add_child(_header_bar)

	if _include_game_tab:
		_tab_game_btn = Button.new()
		_tab_game_btn.text = "游戏与声音 (Esc)"
		_tab_game_btn.add_theme_color_override("font_color", Color(0.97, 0.95, 0.92, 1.0))
		_tab_game_btn.pressed.connect(func() -> void: set_active_tab(0))
		_header_bar.add_child(_tab_game_btn)
		_reg_scaled(_tab_game_btn, "tab_btn", 14)

		_tab_visual_btn = Button.new()
		_tab_visual_btn.text = "画面、天气与手感 (F4)"
		_tab_visual_btn.add_theme_color_override("font_color", Color(0.97, 0.95, 0.92, 1.0))
		_tab_visual_btn.pressed.connect(func() -> void: set_active_tab(1))
		_header_bar.add_child(_tab_visual_btn)
		_reg_scaled(_tab_visual_btn, "tab_btn", 14)

		var h_spacer := Control.new()
		h_spacer.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		h_spacer.mouse_filter = Control.MOUSE_FILTER_IGNORE
		_header_bar.add_child(h_spacer)
	else:
		var title := Label.new()
		title.text = "画面、天气与手感实时调参"
		title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		title.clip_text = true
		title.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
		title.mouse_filter = Control.MOUSE_FILTER_IGNORE
		title.add_theme_color_override("font_color", Color(0.969, 0.953, 0.922, 1.0))
		_header_bar.add_child(title)
		_reg_scaled(title, "title", 16)

	_fps_label = Label.new()
	_fps_label.text = "-- FPS"
	_fps_label.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_fps_label.add_theme_color_override("font_color", Color(0.68, 0.85, 0.62, 1.0))
	_header_bar.add_child(_fps_label)
	_reg_scaled(_fps_label, "fps", 12)

	if _floating_resizable:
		var fit_btn := Button.new()
		fit_btn.text = "重置"
		fit_btn.tooltip_text = "恢复默认面板尺寸与缩放"
		fit_btn.pressed.connect(reset_floating_layout)
		_header_bar.add_child(fit_btn)
		_reg_scaled(fit_btn, "header_btn", 13)

	if _show_close_button:
		var close_btn := Button.new()
		close_btn.text = "关闭"
		close_btn.pressed.connect(func() -> void:
			cancel_shortcut_capture()
			visible = false
			panel_closed.emit()
		)
		_header_bar.add_child(close_btn)
		_reg_scaled(close_btn, "header_btn", 13)

	# 2. Direct Draggable UI Scale Slider Strip (80% - 250%, scales BOTH tabs crisply!)
	var scale_row := HBoxContainer.new()
	scale_row.add_theme_constant_override("separation", 10)
	root_vb.add_child(scale_row)
	_reg_scaled(scale_row, "slider_row")

	var scale_lbl := Label.new()
	scale_lbl.text = "界面缩放"
	scale_lbl.add_theme_color_override("font_color", Color(0.92, 0.78, 0.52, 1.0))
	scale_row.add_child(scale_lbl)
	_reg_scaled(scale_lbl, "audio_label", 13)

	_scale_slider = HSlider.new()
	_scale_slider.min_value = MIN_UI_SCALE * 100.0
	_scale_slider.max_value = MAX_UI_SCALE * 100.0
	_scale_slider.step = 5.0
	_scale_slider.value = round(_ui_scale * 100.0)
	_scale_slider.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_scale_slider.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	_scale_slider.value_changed.connect(func(v: float) -> void:
		if _scaling_guard:
			return
		set_ui_scale(v / 100.0, true)
	)
	scale_row.add_child(_scale_slider)
	_reg_scaled(_scale_slider, "slider")

	_scale_val_lbl = Label.new()
	_scale_val_lbl.text = "%d%%" % int(round(_ui_scale * 100.0))
	_scale_val_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	_scale_val_lbl.add_theme_color_override("font_color", Color(0.95, 0.90, 0.80, 1.0))
	scale_row.add_child(_scale_val_lbl)
	_reg_scaled(_scale_val_lbl, "slider_val", 13)

	# 3. Tab 0: Unified Game & Audio Menu (when include_game_tab == true)
	if _include_game_tab:
		_build_game_tab(root_vb)

	# 4. Tab 1: Visual, Weather & Game-Feel Live Tuning Lab
	_build_visual_tab(root_vb)

	# 5. Footer bar with resize handle
	var footer := HBoxContainer.new()
	footer.add_theme_constant_override("separation", 6)
	root_vb.add_child(footer)
	var foot_hint := Label.new()
	foot_hint.text = "拖标题栏移动 · 拖上方「界面缩放」调字号大小 · 拖边缘/右下角调窗口大小" if _floating_resizable else "拖上方「界面缩放」调字号 · Studio 分隔条可调宽"
	foot_hint.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	foot_hint.clip_text = true
	foot_hint.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	foot_hint.add_theme_color_override("font_color", Color(0.70, 0.65, 0.58, 1.0))
	footer.add_child(foot_hint)
	_reg_scaled(foot_hint, "footer", 12)

	var grip := Label.new()
	grip.text = "◢ 缩放"
	grip.mouse_filter = Control.MOUSE_FILTER_STOP
	grip.mouse_default_cursor_shape = Control.CURSOR_FDIAGSIZE
	grip.add_theme_color_override("font_color", Color(0.90, 0.74, 0.48, 0.95))
	grip.gui_input.connect(_on_grip_gui_input)
	grip.visible = _floating_resizable
	footer.add_child(grip)
	_resize_grip = grip
	_reg_scaled(grip, "footer", 13)

	_refresh_tab_visibility()
	_apply_ui_scale(true)
	_refresh_controls_from_profile()


func _build_game_tab(parent: VBoxContainer) -> void:
	_game_tab_scroll = ScrollContainer.new()
	_game_tab_scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_game_tab_scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	parent.add_child(_game_tab_scroll)

	_game_tab_vb = VBoxContainer.new()
	_game_tab_vb.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_game_tab_vb.add_theme_constant_override("separation", 10)
	_game_tab_scroll.add_child(_game_tab_vb)

	var resume_btn := Button.new()
	resume_btn.text = "继续游玩"
	resume_btn.add_theme_stylebox_override("normal", _make_btn_style(Color(0.784, 0.353, 0.196, 1.0), 8))
	resume_btn.add_theme_color_override("font_color", Color(0.97, 0.95, 0.92, 1.0))
	resume_btn.pressed.connect(func() -> void:
		cancel_shortcut_capture()
		resume_requested.emit()
	)
	_game_tab_vb.add_child(resume_btn)
	_reg_scaled(resume_btn, "hero_btn", 16)

	# Camera Perspective & Shortcut Card
	var cam_card := PanelContainer.new()
	cam_card.add_theme_stylebox_override("panel", _make_card_style(Color(0.220, 0.184, 0.150, 0.94)))
	_game_tab_vb.add_child(cam_card)

	var cam_vb := VBoxContainer.new()
	cam_vb.add_theme_constant_override("separation", 8)
	cam_card.add_child(cam_vb)

	var cam_title := Label.new()
	cam_title.text = "视角与快捷键"
	cam_title.add_theme_color_override("font_color", Color(0.94, 0.80, 0.54, 1.0))
	cam_vb.add_child(cam_title)
	_reg_scaled(cam_title, "section", 15)

	var mode_row := HBoxContainer.new()
	mode_row.add_theme_constant_override("separation", 10)
	cam_vb.add_child(mode_row)
	_reg_scaled(mode_row, "option_row")

	var mode_lbl := Label.new()
	mode_lbl.text = "人物视角"
	mode_lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	mode_row.add_child(mode_lbl)
	_reg_scaled(mode_lbl, "audio_label", 14)

	_camera_mode_btn = Button.new()
	_camera_mode_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_camera_mode_btn.add_theme_stylebox_override("normal", _make_btn_style(Color(0.36, 0.28, 0.20, 1.0), 6))
	_camera_mode_btn.add_theme_color_override("font_color", Color(0.97, 0.95, 0.92, 1.0))
	_camera_mode_btn.pressed.connect(func() -> void:
		cancel_shortcut_capture()
		camera_toggle_requested.emit()
	)
	mode_row.add_child(_camera_mode_btn)
	_reg_scaled(_camera_mode_btn, "action_btn", 14)

	var key_row := HBoxContainer.new()
	key_row.add_theme_constant_override("separation", 8)
	cam_vb.add_child(key_row)
	_reg_scaled(key_row, "option_row")

	var key_lbl := Label.new()
	key_lbl.text = "切换快捷键"
	key_lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	key_row.add_child(key_lbl)
	_reg_scaled(key_lbl, "audio_label", 14)

	_camera_key_btn = Button.new()
	_camera_key_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_camera_key_btn.add_theme_stylebox_override("normal", _make_btn_style(Color(0.30, 0.25, 0.20, 1.0), 6))
	_camera_key_btn.add_theme_color_override("font_color", Color(0.95, 0.88, 0.72, 1.0))
	_camera_key_btn.pressed.connect(func() -> void:
		_capturing_camera_key = not _capturing_camera_key
		_refresh_camera_control_labels()
	)
	key_row.add_child(_camera_key_btn)
	_reg_scaled(_camera_key_btn, "action_btn", 13)

	_camera_key_reset_btn = Button.new()
	_camera_key_reset_btn.text = "默认(V)"
	_camera_key_reset_btn.add_theme_stylebox_override("normal", _make_btn_style(Color(0.26, 0.22, 0.18, 1.0), 6))
	_camera_key_reset_btn.add_theme_color_override("font_color", Color(0.88, 0.84, 0.78, 1.0))
	_camera_key_reset_btn.pressed.connect(func() -> void:
		reset_camera_shortcut(true)
	)
	key_row.add_child(_camera_key_reset_btn)
	_reg_scaled(_camera_key_reset_btn, "action_btn", 13)
	_refresh_camera_control_labels()

	# Audio & Quality Card
	var card := PanelContainer.new()
	card.add_theme_stylebox_override("panel", _make_card_style(Color(0.220, 0.184, 0.150, 0.94)))
	_game_tab_vb.add_child(card)

	var cvb := VBoxContainer.new()
	cvb.add_theme_constant_override("separation", 8)
	card.add_child(cvb)

	var audio_hdr := HBoxContainer.new()
	audio_hdr.add_theme_constant_override("separation", 8)
	cvb.add_child(audio_hdr)

	var audio_title := Label.new()
	audio_title.text = "声音与画质设置"
	audio_title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	audio_title.add_theme_color_override("font_color", Color(0.94, 0.80, 0.54, 1.0))
	audio_hdr.add_child(audio_title)
	_reg_scaled(audio_title, "section", 15)

	_mute_check = CheckBox.new()
	_mute_check.text = "静音"
	_mute_check.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	_mute_check.toggled.connect(func(p: bool) -> void:
		if _syncing_audio:
			return
		if _audio_manager != null and _audio_manager.has_method("set_muted"):
			_audio_manager.call("set_muted", p)
	)
	audio_hdr.add_child(_mute_check)
	_reg_scaled(_mute_check, "check", 14)

	var test_btn := Button.new()
	test_btn.text = "试听"
	test_btn.add_theme_stylebox_override("normal", _make_btn_style(Color(0.32, 0.27, 0.22, 1.0), 6))
	test_btn.add_theme_color_override("font_color", Color(0.97, 0.95, 0.92, 1.0))
	test_btn.pressed.connect(func() -> void:
		if _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.call("play_sfx", "interact_chime", -2.0)
	)
	audio_hdr.add_child(test_btn)
	_reg_scaled(test_btn, "action_btn", 13)

	var r_master := _add_audio_slider(cvb, "总音量", func(v: float) -> void:
		if not _syncing_audio and _audio_manager != null and _audio_manager.has_method("set_master_volume"):
			_audio_manager.call("set_master_volume", v / 100.0)
	)
	_master_slider = r_master["slider"]
	_master_val_lbl = r_master["val"]

	var r_sfx := _add_audio_slider(cvb, "动作音效", func(v: float) -> void:
		if not _syncing_audio and _audio_manager != null and _audio_manager.has_method("set_sfx_volume"):
			_audio_manager.call("set_sfx_volume", v / 100.0)
	)
	_sfx_slider = r_sfx["slider"]
	_sfx_val_lbl = r_sfx["val"]

	var r_amb := _add_audio_slider(cvb, "环境风雨声", func(v: float) -> void:
		if not _syncing_audio and _audio_manager != null and _audio_manager.has_method("set_ambient_volume"):
			_audio_manager.call("set_ambient_volume", v / 100.0)
	)
	_ambient_slider = r_amb["slider"]
	_ambient_val_lbl = r_amb["val"]

	var r_bgm := _add_audio_slider(cvb, "背景音乐", func(v: float) -> void:
		if not _syncing_audio and _audio_manager != null and _audio_manager.has_method("set_bgm_volume"):
			_audio_manager.call("set_bgm_volume", v / 100.0)
	)
	_bgm_slider = r_bgm["slider"]
	_bgm_val_lbl = r_bgm["val"]

	var q_row := HBoxContainer.new()
	q_row.add_theme_constant_override("separation", 10)
	cvb.add_child(q_row)
	_reg_scaled(q_row, "option_row")
	var q_lbl := Label.new()
	q_lbl.text = "画面品质"
	q_lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	q_row.add_child(q_lbl)
	_reg_scaled(q_lbl, "audio_label", 14)

	_game_tier_opt = OptionButton.new()
	for lbl in QUALITY_LABELS:
		_game_tier_opt.add_item(lbl)
	_game_tier_opt.selected = 1
	_game_tier_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_game_tier_opt.item_selected.connect(func(idx: int) -> void:
		if _syncing:
			return
		var tier := QUALITY_TIERS[clampi(idx, 0, QUALITY_TIERS.size() - 1)]
		_profile["quality_tier"] = tier
		if _visual_env != null and _visual_env.has_method("set_quality_tier"):
			_syncing = true
			_visual_env.call("set_quality_tier", tier, true)
			_syncing = false
		if _tier_opt != null:
			_tier_opt.selected = idx
	)
	q_row.add_child(_game_tier_opt)
	_reg_scaled(_game_tier_opt, "opt_inline", 14)

	# Action buttons
	var save_btn := Button.new()
	save_btn.text = "保存世界"
	save_btn.add_theme_stylebox_override("normal", _make_btn_style(Color(0.357, 0.478, 0.369, 1.0), 8))
	save_btn.add_theme_color_override("font_color", Color(0.97, 0.95, 0.92, 1.0))
	save_btn.pressed.connect(func() -> void: save_world_requested.emit())
	_game_tab_vb.add_child(save_btn)
	_reg_scaled(save_btn, "hero_btn", 15)

	var wb_btn := Button.new()
	wb_btn.text = "打开制作台与背包"
	wb_btn.add_theme_stylebox_override("normal", _make_btn_style(Color(0.28, 0.23, 0.18, 1.0), 8))
	wb_btn.add_theme_color_override("font_color", Color(0.97, 0.95, 0.92, 1.0))
	wb_btn.pressed.connect(func() -> void: open_workbench_requested.emit())
	_game_tab_vb.add_child(wb_btn)
	_reg_scaled(wb_btn, "hero_btn", 15)

	var goto_vis_btn := Button.new()
	goto_vis_btn.text = "天气、光影与手感高级调参  →"
	goto_vis_btn.add_theme_stylebox_override("normal", _make_btn_style(Color(0.36, 0.28, 0.20, 1.0), 8))
	goto_vis_btn.add_theme_color_override("font_color", Color(0.95, 0.84, 0.58, 1.0))
	goto_vis_btn.pressed.connect(func() -> void: set_active_tab(1))
	_game_tab_vb.add_child(goto_vis_btn)
	_reg_scaled(goto_vis_btn, "hero_btn", 15)

	var lic_btn := Button.new()
	lic_btn.text = "开源许可与声明"
	lic_btn.add_theme_stylebox_override("normal", _make_btn_style(Color(0.25, 0.21, 0.17, 1.0), 8))
	lic_btn.add_theme_color_override("font_color", Color(0.88, 0.84, 0.78, 1.0))
	lic_btn.pressed.connect(func() -> void: open_licenses_requested.emit())
	_game_tab_vb.add_child(lic_btn)
	_reg_scaled(lic_btn, "hero_btn", 14)


func _add_audio_slider(parent: VBoxContainer, label_text: String, cb: Callable) -> Dictionary:
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 10)
	parent.add_child(row)
	_reg_scaled(row, "slider_row")

	var lbl := Label.new()
	lbl.text = label_text
	lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	row.add_child(lbl)
	_reg_scaled(lbl, "audio_label", 14)

	var sl := HSlider.new()
	sl.min_value = 0.0
	sl.max_value = 100.0
	sl.step = 1.0
	sl.value = 100.0
	sl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	sl.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	row.add_child(sl)
	_reg_scaled(sl, "slider")

	var val := Label.new()
	val.text = "100%"
	val.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	val.add_theme_color_override("font_color", Color(0.82, 0.77, 0.70, 1.0))
	row.add_child(val)
	_reg_scaled(val, "slider_val", 13)

	sl.value_changed.connect(func(v: float) -> void:
		val.text = "%d%%" % int(roundf(v))
		cb.call(v)
	)
	return {"slider": sl, "val": val}


func _build_visual_tab(parent: VBoxContainer) -> void:
	_visual_tab_root = VBoxContainer.new()
	_visual_tab_root.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_visual_tab_root.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_visual_tab_root.add_theme_constant_override("separation", 8)
	parent.add_child(_visual_tab_root)

	# Quick Preset / A-B Compare / Save Bar
	var action_row := HFlowContainer.new()
	action_row.add_theme_constant_override("h_separation", 8)
	action_row.add_theme_constant_override("v_separation", 6)
	_action_flow = action_row
	_visual_tab_root.add_child(action_row)

	_tier_opt = OptionButton.new()
	for lbl in QUALITY_LABELS:
		_tier_opt.add_item(lbl)
	_tier_opt.selected = 1
	_tier_opt.item_selected.connect(func(idx: int) -> void:
		if _syncing:
			return
		var tier := QUALITY_TIERS[clampi(idx, 0, QUALITY_TIERS.size() - 1)]
		_profile["quality_tier"] = tier
		if _visual_env != null and _visual_env.has_method("set_quality_tier"):
			_syncing = true
			_visual_env.call("set_quality_tier", tier, false)
			_syncing = false
		if _game_tier_opt != null:
			_game_tier_opt.selected = idx
		_set_status("已切换画质预设: " + QUALITY_LABELS[clampi(idx, 0, QUALITY_LABELS.size() - 1)])
	)
	action_row.add_child(_tier_opt)
	_reg_scaled(_tier_opt, "tier_opt", 14)

	_bypass_check = CheckBox.new()
	_bypass_check.text = "原画对比"
	_bypass_check.toggled.connect(func(pressed: bool) -> void:
		if _visual_env != null and _visual_env.has_method("set_bypass_polish"):
			_syncing = true
			_visual_env.call("set_bypass_polish", pressed)
			_syncing = false
		_set_status("已开启原画对照（关闭增强）" if pressed else "已恢复增强渲染")
	)
	action_row.add_child(_bypass_check)
	_reg_scaled(_bypass_check, "check", 14)

	var reset_btn := Button.new()
	reset_btn.text = "重置默认"
	reset_btn.pressed.connect(func() -> void:
		if _visual_env != null and _visual_env.has_method("reset_to_defaults"):
			_profile = _visual_env.call("reset_to_defaults")
			_refresh_controls_from_profile()
			_set_status("已重置为默认预设")
	)
	action_row.add_child(reset_btn)
	_reg_scaled(reset_btn, "action_btn", 14)

	var save_btn := Button.new()
	save_btn.text = "保存到项目"
	save_btn.pressed.connect(func() -> void: save_to_project())
	action_row.add_child(save_btn)
	_reg_scaled(save_btn, "action_btn", 14)

	_status_label = Label.new()
	_status_label.text = "拖动滑块实时生效，点「保存到项目」写入 visual_profile.json"
	_status_label.clip_text = true
	_status_label.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	_status_label.add_theme_color_override("font_color", Color(0.831, 0.608, 0.220, 1.0))
	_visual_tab_root.add_child(_status_label)
	_reg_scaled(_status_label, "hint", 13)

	var scroll := ScrollContainer.new()
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_visual_tab_root.add_child(scroll)

	var body := VBoxContainer.new()
	body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body.add_theme_constant_override("separation", 8)
	_visual_body_vb = body
	scroll.add_child(body)

	# Section 0: Minecraft-style Sky & Weather
	_add_section_header(body, "零、天气与天空 (Weather & Sky)")
	var quick_weather := HFlowContainer.new()
	quick_weather.add_theme_constant_override("h_separation", 6)
	quick_weather.add_theme_constant_override("v_separation", 6)
	body.add_child(quick_weather)
	for pair in [
		["晴天", "/weather clear", "已切换为晴天"],
		["下雨", "/weather rain", "已切换为下雨天"],
		["雷暴", "/weather thunder", "已切换为雷暴天气"],
		["清晨", "/time set day", "时间已设为清晨"],
		["正午", "/time set noon", "时间已设为正午"],
		["黄昏", "/time set sunset", "时间已设为黄昏"],
		["午夜星空", "/time set midnight", "时间已设为午夜星空"],
	]:
		var qb := Button.new()
		qb.text = str(pair[0])
		var cmd_s := str(pair[1])
		var msg_s := str(pair[2])
		qb.pressed.connect(func() -> void: _send_world_command(cmd_s, msg_s))
		quick_weather.add_child(qb)
		_reg_scaled(qb, "action_btn", 13)

	_add_bool(body, "weather", "enabled", "启用天气系统")
	_add_option(body, "weather", "default_weather", "默认初始天气", WEATHER_MODES)
	_add_bool(body, "weather", "auto_cycle_enabled", "自动天气循环 (MC 规则)")
	_add_bool(body, "weather", "clouds_enabled", "3D 块状体素云层")
	_add_slider(body, "weather", "cloud_height", "云层高度 Y", 28.0, 160.0, 2.0)
	_add_slider(body, "weather", "cloud_coverage", "晴天云量覆盖率", 0.0, 1.0, 0.02)
	_add_slider(body, "weather", "cloud_speed", "云层飘移速度", 0.0, 3.0, 0.05)
	_add_bool(body, "weather", "stars_enabled", "黑夜像素星空")
	_add_slider(body, "weather", "star_density", "星空密度", 0.0, 1.5, 0.05)
	_add_bool(body, "weather", "moon_phases_enabled", "8 阶段月相循环")
	_add_slider(body, "weather", "rain_intensity", "降雨粒子密度", 0.0, 2.0, 0.05)
	_add_bool(body, "weather", "wet_ground_enabled", "雨天地面湿润与水洼")
	_add_slider(body, "weather", "wet_ground_gloss", "地面湿润反光强度", 0.0, 1.0, 0.02)
	_add_bool(body, "weather", "lightning_enabled", "雷暴闪电与闪光")

	_add_section_header(body, "一、光影与大气 (Lighting & Post)")
	_add_option(body, "post_process", "tonemap_mode", "色调映射", TONEMAP_MODES)
	_add_slider(body, "post_process", "exposure", "曝光 Exposure", 0.4, 2.2, 0.02)
	_add_slider(body, "lighting", "sun_energy_day", "日光强度", 0.2, 3.0, 0.05)
	_add_slider(body, "lighting", "shadow_softness", "阴影柔化", 0.0, 4.0, 0.1)
	_add_slider(body, "post_process", "distance_fog_density", "远景雾浓度", 0.0, 0.03, 0.0005)
	_add_bool_tristate(body, "post_process", "ssao_enabled", "环境光遮蔽 SSAO")
	_add_option(body, "post_process", "gi_mode", "全局光照 GI", GI_MODES)
	_add_bool_tristate(body, "post_process", "volumetric_fog_enabled", "体积雾 Volumetric Fog")

	_add_section_header(body, "二、调色与泛光 (Grading & Bloom)")
	_add_slider(body, "post_process", "contrast", "对比度", 0.7, 1.5, 0.01)
	_add_slider(body, "post_process", "saturation", "饱和度", 0.4, 1.8, 0.02)
	_add_slider(body, "post_process", "brightness", "亮度", 0.6, 1.5, 0.01)
	_add_slider(body, "post_process", "color_temperature", "色温 (冷↔暖)", -0.6, 0.6, 0.02)
	_add_bool(body, "post_process", "bloom_enabled", "自发光泛光 Bloom")
	_add_slider(body, "post_process", "bloom_intensity", "泛光强度", 0.0, 1.5, 0.02)
	_add_slider(body, "post_process", "bloom_threshold", "泛光阈值", 0.4, 2.0, 0.05)

	_add_section_header(body, "三、体素 PBR 材质与树叶")
	_add_bool(body, "terrain_material", "pbr_enabled", "启用材质 PBR")
	_add_slider(body, "terrain_material", "micro_normal_strength", "像素微法线强度", 0.0, 1.2, 0.02)
	_add_slider(body, "terrain_material", "world_noise_strength", "地表程序化噪点", 0.0, 0.25, 0.005)
	_add_slider(body, "terrain_material", "foliage_wind_strength", "树叶风摆幅度", 0.0, 0.16, 0.005)
	_add_slider(body, "terrain_material", "foliage_sss_strength", "树叶透光 SSS", 0.0, 1.2, 0.02)

	_add_section_header(body, "四、水体三件套 (Water)")
	_add_slider(body, "water", "wave_amplitude", "波浪幅度", 0.0, 0.18, 0.005)
	_add_slider(body, "water", "wave_speed", "波浪速度", 0.0, 3.0, 0.05)
	_add_slider(body, "water", "caustics_strength", "水底焦散强度", 0.0, 1.2, 0.02)
	_add_slider(body, "water", "foam_depth_fade", "岸边泡沫宽度", 0.05, 2.0, 0.05)
	_add_slider(body, "water", "fresnel_strength", "菲涅尔反射", 0.0, 1.2, 0.02)

	_add_section_header(body, "五、生态与动作手感 (Ecology & Feel)")
	_add_slider(body, "ecology", "foliage_density", "GPU 实例化草花密度", 0.0, 1.0, 0.05)
	_add_bool_tristate(body, "ecology", "ambient_particles_enabled", "GPU 氛围粒子")
	_add_bool_tristate(body, "ecology", "decals_enabled", "脚印与交互贴花")
	_add_bool(body, "character_and_feel", "fresnel_rim_enabled", "角色菲涅尔边缘光")
	_add_slider(body, "character_and_feel", "fresnel_rim_strength", "边缘光强度", 0.0, 1.2, 0.02)
	_add_slider(body, "character_and_feel", "hit_stop_ms", "表现层顿帧 (ms)", 0.0, 120.0, 2.0)
	_add_slider(body, "character_and_feel", "screen_shake_strength", "打击微震屏", 0.0, 0.5, 0.01)
	_add_slider(body, "character_and_feel", "squash_stretch_strength", "挤压与拉伸幅度", 0.0, 1.5, 0.05)
	_add_slider(body, "character_and_feel", "secondary_motion_strength", "次级运动摆动", 0.0, 1.5, 0.05)
	_add_slider(body, "character_and_feel", "camera_damping", "镜头阻尼系数", 4.0, 30.0, 0.5)
	_add_bool(body, "character_and_feel", "dof_in_dialogue_enabled", "对话/特写景深 DoF")


func _add_section_header(parent: VBoxContainer, title_text: String) -> void:
	var sep := HSeparator.new()
	parent.add_child(sep)
	var lbl := Label.new()
	lbl.text = title_text
	lbl.add_theme_color_override("font_color", Color(0.92, 0.76, 0.50, 1.0))
	parent.add_child(lbl)
	_reg_scaled(lbl, "section", 15)


func _add_slider(parent: VBoxContainer, section: String, key: String, label_text: String, min_v: float, max_v: float, step_v: float) -> void:
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 10)
	parent.add_child(row)
	_reg_scaled(row, "slider_row")

	var lbl := Label.new()
	lbl.text = label_text
	lbl.clip_text = true
	lbl.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	row.add_child(lbl)
	_reg_scaled(lbl, "slider_label", 14)

	var slider := HSlider.new()
	slider.min_value = min_v
	slider.max_value = max_v
	slider.step = step_v
	slider.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	slider.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	row.add_child(slider)
	_reg_scaled(slider, "slider")

	var val_lbl := Label.new()
	val_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	val_lbl.add_theme_color_override("font_color", Color(0.80, 0.75, 0.68, 1.0))
	row.add_child(val_lbl)
	_reg_scaled(val_lbl, "slider_val", 14)

	var fk := section + "." + key
	_controls[fk] = {"kind": "slider", "slider": slider, "value_label": val_lbl, "step": step_v}
	slider.value_changed.connect(func(v: float) -> void:
		val_lbl.text = _format_float(v, step_v)
		if _syncing:
			return
		if not _profile.has(section) or typeof(_profile[section]) != TYPE_DICTIONARY:
			_profile[section] = {}
		(_profile[section] as Dictionary)[key] = v
		_push_to_controller()
	)


func _add_bool(parent: VBoxContainer, section: String, key: String, label_text: String) -> void:
	var chk := CheckBox.new()
	chk.text = label_text
	chk.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	parent.add_child(chk)
	_reg_scaled(chk, "check", 14)
	var fk := section + "." + key
	_controls[fk] = {"kind": "bool", "check": chk}
	chk.toggled.connect(func(v: bool) -> void:
		if _syncing:
			return
		if not _profile.has(section) or typeof(_profile[section]) != TYPE_DICTIONARY:
			_profile[section] = {}
		(_profile[section] as Dictionary)[key] = v
		_push_to_controller()
	)


func _add_bool_tristate(parent: VBoxContainer, section: String, key: String, label_text: String) -> void:
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 10)
	parent.add_child(row)
	_reg_scaled(row, "option_row")

	var lbl := Label.new()
	lbl.text = label_text
	lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	lbl.clip_text = true
	lbl.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	row.add_child(lbl)
	_reg_scaled(lbl, "label", 14)

	var opt := OptionButton.new()
	opt.add_item("随档位")
	opt.add_item("开启")
	opt.add_item("关闭")
	row.add_child(opt)
	_reg_scaled(opt, "opt_inline", 14)
	var fk := section + "." + key
	_controls[fk] = {"kind": "tristate", "opt": opt}
	opt.item_selected.connect(func(idx: int) -> void:
		if _syncing:
			return
		if not _profile.has(section) or typeof(_profile[section]) != TYPE_DICTIONARY:
			_profile[section] = {}
		var sec: Dictionary = _profile[section]
		if idx == 0:
			sec.erase(key)
		else:
			sec[key] = (idx == 1)
		_push_to_controller()
	)


func _add_option(parent: VBoxContainer, section: String, key: String, label_text: String, items: Array[String]) -> void:
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 10)
	parent.add_child(row)
	_reg_scaled(row, "option_row")

	var lbl := Label.new()
	lbl.text = label_text
	lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	lbl.clip_text = true
	lbl.text_overrun_behavior = TextServer.OVERRUN_TRIM_ELLIPSIS
	lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	row.add_child(lbl)
	_reg_scaled(lbl, "label", 14)

	var opt := OptionButton.new()
	for it in items:
		opt.add_item(it)
	row.add_child(opt)
	_reg_scaled(opt, "opt_inline", 14)
	var fk := section + "." + key
	_controls[fk] = {"kind": "option", "opt": opt, "items": items}
	opt.item_selected.connect(func(idx: int) -> void:
		if _syncing:
			return
		if not _profile.has(section) or typeof(_profile[section]) != TYPE_DICTIONARY:
			_profile[section] = {}
		var sec: Dictionary = _profile[section]
		var chosen := items[clampi(idx, 0, items.size() - 1)]
		if chosen == "auto":
			sec.erase(key)
		else:
			sec[key] = chosen
		_push_to_controller()
	)


func _refresh_controls_from_profile() -> void:
	_syncing = true
	var tier := str(_profile.get("quality_tier", "medium")).to_lower()
	var tidx := QUALITY_TIERS.find(tier)
	var sel_idx := tidx if tidx >= 0 else 1
	if _tier_opt != null:
		_tier_opt.selected = sel_idx
	if _game_tier_opt != null:
		_game_tier_opt.selected = sel_idx
	if _bypass_check != null and _visual_env != null and _visual_env.has_method("is_bypass_polish"):
		_bypass_check.button_pressed = bool(_visual_env.call("is_bypass_polish"))

	for fk in _controls.keys():
		var parts := str(fk).split(".")
		if parts.size() != 2:
			continue
		var sec_name := parts[0]
		var key_name := parts[1]
		var sec: Dictionary = _profile.get(sec_name, {}) if typeof(_profile.get(sec_name, null)) == TYPE_DICTIONARY else {}
		var entry: Dictionary = _controls[fk]
		var kind := str(entry.get("kind", ""))
		if kind == "slider":
			var slider := entry["slider"] as HSlider
			var val_lbl := entry["value_label"] as Label
			var v := float(sec.get(key_name, slider.value))
			slider.value = v
			val_lbl.text = _format_float(v, float(entry.get("step", 0.01)))
		elif kind == "bool":
			var chk := entry["check"] as CheckBox
			chk.button_pressed = bool(sec.get(key_name, false))
		elif kind == "tristate":
			var opt := entry["opt"] as OptionButton
			if not sec.has(key_name) or sec[key_name] == null:
				opt.selected = 0
			else:
				opt.selected = 1 if bool(sec[key_name]) else 2
		elif kind == "option":
			var opt := entry["opt"] as OptionButton
			var items: Array[String] = entry["items"]
			var cur := "auto" if (not sec.has(key_name) or sec[key_name] == null) else str(sec[key_name]).to_lower()
			var idx := items.find(cur)
			opt.selected = idx if idx >= 0 else 0
	_syncing = false


static func _format_float(v: float, step_v: float) -> String:
	if step_v >= 1.0:
		return "%d" % int(round(v))
	if step_v >= 0.05:
		return "%.2f" % v
	if step_v >= 0.005:
		return "%.3f" % v
	return "%.4f" % v
