extends PanelContainer
class_name VisualTuningPanel

## Real-time visual & game-feel tuning lab shared by in-game F4 overlay and Studio Viewport.
## Supports drag-to-move title bar and smooth edge/corner resizing in floating F4 mode.
## Self-contained runtime UI module with zero editor/studio dependencies.

signal profile_saved(path: String)
signal panel_closed

const QUALITY_TIERS: Array[String] = ["low", "medium", "high"]
const QUALITY_LABELS: Array[String] = ["低 (Low)", "中 (Medium)", "高 (High)"]
const TONEMAP_MODES: Array[String] = ["agx", "aces", "filmic", "linear"]
const GI_MODES: Array[String] = ["auto", "none", "ssil", "sdfgi"]
const LAYOUT_SETTINGS_PATH: String = "user://visual_lab_layout.json"
const RESIZE_MARGIN: float = 10.0
const MIN_FLOATING_SIZE: Vector2 = Vector2(400.0, 340.0)
const DEFAULT_FLOATING_MIN_WIDTH: float = 540.0
const DEFAULT_FLOATING_MAX_WIDTH: float = 760.0
const DEFAULT_FLOATING_MAX_HEIGHT: float = 960.0

const EDGE_NONE: int = 0
const EDGE_LEFT: int = 1
const EDGE_RIGHT: int = 2
const EDGE_TOP: int = 4
const EDGE_BOTTOM: int = 8

var _visual_env: Node = null
var _profile: Dictionary = {}
var _controls: Dictionary = {} # "section.key" -> Control
var _syncing: bool = false
var _status_label: Label = null
var _fps_label: Label = null
var _tier_opt: OptionButton = null
var _bypass_check: CheckBox = null
var _header_bar: HBoxContainer = null
var _resize_grip: Control = null
var _show_close_button: bool = true
var _floating_resizable: bool = true
var _layout_initialized: bool = false
var _fps_accum: float = 0.0
var _smoothed_frame_ms: float = 16.6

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


func configure_mode(show_close_button: bool, floating_resizable: bool = true) -> void:
	_show_close_button = show_close_button
	_floating_resizable = floating_resizable
	if not _floating_resizable:
		custom_minimum_size = Vector2(440, 420)
		if _resize_grip != null:
			_resize_grip.visible = false
	else:
		custom_minimum_size = MIN_FLOATING_SIZE
		if _resize_grip != null:
			_resize_grip.visible = true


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
	var max_w := maxf(MIN_FLOATING_SIZE.x, vp_size.x - 36.0)
	var max_h := maxf(MIN_FLOATING_SIZE.y, vp_size.y - 32.0)
	var target_w := clampf(vp_size.x * 0.38, DEFAULT_FLOATING_MIN_WIDTH, DEFAULT_FLOATING_MAX_WIDTH)
	var target_h := clampf(vp_size.y * 0.88, 480.0, DEFAULT_FLOATING_MAX_HEIGHT)
	var w := clampf(target_w, MIN_FLOATING_SIZE.x, max_w)
	var h := clampf(target_h, MIN_FLOATING_SIZE.y, max_h)
	size = Vector2(w, h)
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
	position = pos
	size = sz
	_clamp_floating_to_viewport()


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
	# Larger bottom-right grip corner for effortless grabbing.
	if local_pos.x >= size.x - 22.0 and local_pos.y >= size.y - 22.0:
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
			var delta_m := get_viewport().get_mouse_position() - _drag_start_mouse
			position = _drag_start_pos + delta_m
			_clamp_floating_to_viewport()
			accept_event()
		else:
			mouse_default_cursor_shape = _cursor_for_edge_mask(_hit_resize_edges(mm.position))


func _input(event: InputEvent) -> void:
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
	size = Vector2(w, h)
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
	}, "  "))
	f.close()


func bind_controller(visual_env: Node) -> void:
	_visual_env = visual_env
	if _visual_env != null and _visual_env.has_signal("profile_applied"):
		var cb := Callable(self, "_on_external_profile_applied")
		if not _visual_env.is_connected("profile_applied", cb):
			_visual_env.connect("profile_applied", cb)
	sync_from_controller()


func sync_from_controller() -> void:
	if _visual_env != null and _visual_env.has_method("get_profile"):
		_profile = (_visual_env.call("get_profile") as Dictionary).duplicate(true)
	else:
		_profile = {}
	_refresh_controls_from_profile()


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


func _apply_panel_style() -> void:
	var sb := StyleBoxFlat.new()
	sb.bg_color = Color(0.169, 0.141, 0.114, 0.94) # Deep Cedar Espresso
	sb.border_color = Color(0.540, 0.455, 0.370, 0.95)
	sb.set_border_width_all(2)
	sb.set_corner_radius_all(10)
	sb.content_margin_left = 16
	sb.content_margin_right = 16
	sb.content_margin_top = 12
	sb.content_margin_bottom = 12
	add_theme_stylebox_override("panel", sb)


func _build_ui() -> void:
	if get_child_count() > 0:
		return
	custom_minimum_size = MIN_FLOATING_SIZE if _floating_resizable else Vector2(440, 420)

	var root_vb := VBoxContainer.new()
	root_vb.add_theme_constant_override("separation", 10)
	add_child(root_vb)

	# Draggable Header Bar
	_header_bar = HBoxContainer.new()
	_header_bar.add_theme_constant_override("separation", 8)
	_header_bar.mouse_default_cursor_shape = Control.CURSOR_MOVE if _floating_resizable else Control.CURSOR_ARROW
	_header_bar.gui_input.connect(_on_header_gui_input)
	root_vb.add_child(_header_bar)

	var title := Label.new()
	title.text = "画面与手感实时调参实验室 (F4)"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.mouse_filter = Control.MOUSE_FILTER_IGNORE
	title.add_theme_font_size_override("font_size", 16)
	title.add_theme_color_override("font_color", Color(0.969, 0.953, 0.922, 1.0))
	_header_bar.add_child(title)

	_fps_label = Label.new()
	_fps_label.text = "-- FPS"
	_fps_label.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_fps_label.add_theme_font_size_override("font_size", 12)
	_fps_label.add_theme_color_override("font_color", Color(0.68, 0.85, 0.62, 1.0))
	_header_bar.add_child(_fps_label)

	if _floating_resizable:
		var fit_btn := Button.new()
		fit_btn.text = "重置尺寸"
		fit_btn.add_theme_font_size_override("font_size", 12)
		fit_btn.pressed.connect(reset_floating_layout)
		_header_bar.add_child(fit_btn)

	if _show_close_button:
		var close_btn := Button.new()
		close_btn.text = "关闭"
		close_btn.add_theme_font_size_override("font_size", 12)
		close_btn.pressed.connect(func() -> void:
			visible = false
			panel_closed.emit()
		)
		_header_bar.add_child(close_btn)

	# Quick Preset / A-B Compare / Save Bar
	var action_row := HBoxContainer.new()
	action_row.add_theme_constant_override("separation", 10)
	root_vb.add_child(action_row)

	_tier_opt = OptionButton.new()
	_tier_opt.custom_minimum_size = Vector2(148, 30)
	_tier_opt.add_theme_font_size_override("font_size", 13)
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
		_set_status("已切换画质预设: " + QUALITY_LABELS[clampi(idx, 0, QUALITY_LABELS.size() - 1)])
	)
	action_row.add_child(_tier_opt)

	_bypass_check = CheckBox.new()
	_bypass_check.text = "原画对比"
	_bypass_check.add_theme_font_size_override("font_size", 13)
	_bypass_check.toggled.connect(func(pressed: bool) -> void:
		if _visual_env != null and _visual_env.has_method("set_bypass_polish"):
			_syncing = true
			_visual_env.call("set_bypass_polish", pressed)
			_syncing = false
		_set_status("已开启原画对照（关闭增强）" if pressed else "已恢复增强渲染")
	)
	action_row.add_child(_bypass_check)

	var spacer := Control.new()
	spacer.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	action_row.add_child(spacer)

	var reset_btn := Button.new()
	reset_btn.text = "重置默认"
	reset_btn.custom_minimum_size = Vector2(88, 30)
	reset_btn.add_theme_font_size_override("font_size", 13)
	reset_btn.pressed.connect(func() -> void:
		if _visual_env != null and _visual_env.has_method("reset_to_defaults"):
			_profile = _visual_env.call("reset_to_defaults")
			_refresh_controls_from_profile()
			_set_status("已重置为默认预设")
	)
	action_row.add_child(reset_btn)

	var save_btn := Button.new()
	save_btn.text = "保存到项目"
	save_btn.custom_minimum_size = Vector2(98, 30)
	save_btn.add_theme_font_size_override("font_size", 13)
	save_btn.pressed.connect(func() -> void:
		save_to_project()
	)
	action_row.add_child(save_btn)

	_status_label = Label.new()
	_status_label.text = "拖动标题栏移动 · 拖动边缘或右下角缩放 · 滑块实时生效" if _floating_resizable else "拖动滑块实时预览，保存后热重载生效"
	_status_label.add_theme_font_size_override("font_size", 12)
	_status_label.add_theme_color_override("font_color", Color(0.831, 0.608, 0.220, 1.0))
	root_vb.add_child(_status_label)

	# Scrollable tuning sections
	var scroll := ScrollContainer.new()
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	root_vb.add_child(scroll)

	var body := VBoxContainer.new()
	body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body.add_theme_constant_override("separation", 10)
	scroll.add_child(body)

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

	# Footer bar with visible corner resize grip in floating mode
	var footer := HBoxContainer.new()
	footer.add_theme_constant_override("separation", 6)
	root_vb.add_child(footer)
	var foot_hint := Label.new()
	foot_hint.text = "快捷键：F4 开关 · Esc 关闭 · 双击标题栏复原大小" if _floating_resizable else "Studio 侧栏可拖动分隔条调宽"
	foot_hint.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	foot_hint.add_theme_font_size_override("font_size", 11)
	foot_hint.add_theme_color_override("font_color", Color(0.68, 0.63, 0.56, 1.0))
	footer.add_child(foot_hint)

	var grip := Label.new()
	grip.text = "◢ 缩放"
	grip.mouse_filter = Control.MOUSE_FILTER_STOP
	grip.mouse_default_cursor_shape = Control.CURSOR_FDIAGSIZE
	grip.add_theme_font_size_override("font_size", 12)
	grip.add_theme_color_override("font_color", Color(0.88, 0.72, 0.48, 0.95))
	grip.gui_input.connect(_on_grip_gui_input)
	grip.visible = _floating_resizable
	footer.add_child(grip)
	_resize_grip = grip

	_refresh_controls_from_profile()


func _add_section_header(parent: VBoxContainer, title_text: String) -> void:
	var sep := HSeparator.new()
	parent.add_child(sep)
	var lbl := Label.new()
	lbl.text = title_text
	lbl.add_theme_font_size_override("font_size", 14)
	lbl.add_theme_color_override("font_color", Color(0.92, 0.76, 0.50, 1.0))
	parent.add_child(lbl)


func _add_slider(parent: VBoxContainer, section: String, key: String, label_text: String, min_v: float, max_v: float, step_v: float) -> void:
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 10)
	row.custom_minimum_size = Vector2(0, 26)
	parent.add_child(row)

	var lbl := Label.new()
	lbl.text = label_text
	lbl.custom_minimum_size = Vector2(174, 0)
	lbl.add_theme_font_size_override("font_size", 13)
	lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	row.add_child(lbl)

	var slider := HSlider.new()
	slider.min_value = min_v
	slider.max_value = max_v
	slider.step = step_v
	slider.custom_minimum_size = Vector2(120, 22)
	slider.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	slider.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	row.add_child(slider)

	var val_lbl := Label.new()
	val_lbl.custom_minimum_size = Vector2(54, 0)
	val_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	val_lbl.add_theme_font_size_override("font_size", 13)
	val_lbl.add_theme_color_override("font_color", Color(0.80, 0.75, 0.68, 1.0))
	row.add_child(val_lbl)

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
	chk.custom_minimum_size = Vector2(0, 26)
	chk.add_theme_font_size_override("font_size", 13)
	chk.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	parent.add_child(chk)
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
	row.custom_minimum_size = Vector2(0, 28)
	parent.add_child(row)

	var lbl := Label.new()
	lbl.text = label_text
	lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	lbl.add_theme_font_size_override("font_size", 13)
	lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	row.add_child(lbl)

	var opt := OptionButton.new()
	opt.custom_minimum_size = Vector2(128, 28)
	opt.add_theme_font_size_override("font_size", 13)
	opt.add_item("随档位")
	opt.add_item("开启")
	opt.add_item("关闭")
	row.add_child(opt)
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
	row.custom_minimum_size = Vector2(0, 28)
	parent.add_child(row)

	var lbl := Label.new()
	lbl.text = label_text
	lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	lbl.add_theme_font_size_override("font_size", 13)
	lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	row.add_child(lbl)

	var opt := OptionButton.new()
	opt.custom_minimum_size = Vector2(128, 28)
	opt.add_theme_font_size_override("font_size", 13)
	for it in items:
		opt.add_item(it)
	row.add_child(opt)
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
	if _tier_opt != null:
		var tier := str(_profile.get("quality_tier", "medium")).to_lower()
		var tidx := QUALITY_TIERS.find(tier)
		_tier_opt.selected = tidx if tidx >= 0 else 1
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
