extends PanelContainer
class_name VisualTuningPanel

## Real-time visual & game-feel tuning lab shared by in-game F4 overlay and Studio Viewport.
## Self-contained runtime UI module with zero editor/studio dependencies.

signal profile_saved(path: String)
signal panel_closed

const QUALITY_TIERS: Array[String] = ["low", "medium", "high"]
const QUALITY_LABELS: Array[String] = ["低 (Low)", "中 (Medium)", "高 (High)"]
const TONEMAP_MODES: Array[String] = ["agx", "aces", "filmic", "linear"]
const GI_MODES: Array[String] = ["auto", "none", "ssil", "sdfgi"]

var _visual_env: Node = null
var _profile: Dictionary = {}
var _controls: Dictionary = {} # "section.key" -> Control
var _syncing: bool = false
var _status_label: Label = null
var _tier_opt: OptionButton = null
var _bypass_check: CheckBox = null
var _show_close_button: bool = true


func _ready() -> void:
	_apply_panel_style()
	_build_ui()


func configure_mode(show_close_button: bool) -> void:
	_show_close_button = show_close_button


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
	sb.bg_color = Color(0.169, 0.141, 0.114, 0.92) # Deep Cedar Espresso
	sb.border_color = Color(0.420, 0.357, 0.294, 0.95)
	sb.set_border_width_all(1)
	sb.set_corner_radius_all(8)
	sb.content_margin_left = 12
	sb.content_margin_right = 12
	sb.content_margin_top = 10
	sb.content_margin_bottom = 10
	add_theme_stylebox_override("panel", sb)


func _build_ui() -> void:
	if get_child_count() > 0:
		return
	custom_minimum_size = Vector2(340, 420)

	var root_vb := VBoxContainer.new()
	root_vb.add_theme_constant_override("separation", 8)
	add_child(root_vb)

	# Header
	var hdr := HBoxContainer.new()
	hdr.add_theme_constant_override("separation", 6)
	root_vb.add_child(hdr)

	var title := Label.new()
	title.text = "画面与手感实时调参实验室 (F4)"
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title.add_theme_font_size_override("font_size", 14)
	title.add_theme_color_override("font_color", Color(0.969, 0.953, 0.922, 1.0))
	hdr.add_child(title)

	if _show_close_button:
		var close_btn := Button.new()
		close_btn.text = "关闭"
		close_btn.pressed.connect(func() -> void:
			visible = false
			panel_closed.emit()
		)
		hdr.add_child(close_btn)

	# Quick Preset / A-B Compare / Save Bar
	var action_row := HBoxContainer.new()
	action_row.add_theme_constant_override("separation", 6)
	root_vb.add_child(action_row)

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
		_set_status("已切换画质预设: " + QUALITY_LABELS[clampi(idx, 0, QUALITY_LABELS.size() - 1)])
	)
	action_row.add_child(_tier_opt)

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

	var btn_row := HBoxContainer.new()
	btn_row.add_theme_constant_override("separation", 6)
	root_vb.add_child(btn_row)

	var reset_btn := Button.new()
	reset_btn.text = "重置默认"
	reset_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	reset_btn.pressed.connect(func() -> void:
		if _visual_env != null and _visual_env.has_method("reset_to_defaults"):
			_profile = _visual_env.call("reset_to_defaults")
			_refresh_controls_from_profile()
			_set_status("已重置为默认预设")
	)
	btn_row.add_child(reset_btn)

	var save_btn := Button.new()
	save_btn.text = "保存到项目"
	save_btn.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	save_btn.pressed.connect(func() -> void:
		save_to_project()
	)
	btn_row.add_child(save_btn)

	_status_label = Label.new()
	_status_label.text = "拖动滑块实时预览，保存后热重载生效"
	_status_label.add_theme_font_size_override("font_size", 11)
	_status_label.add_theme_color_override("font_color", Color(0.831, 0.608, 0.220, 1.0))
	root_vb.add_child(_status_label)

	# Scrollable tuning sections
	var scroll := ScrollContainer.new()
	scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
	scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	root_vb.add_child(scroll)

	var body := VBoxContainer.new()
	body.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	body.add_theme_constant_override("separation", 8)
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

	_refresh_controls_from_profile()


func _add_section_header(parent: VBoxContainer, title_text: String) -> void:
	var sep := HSeparator.new()
	parent.add_child(sep)
	var lbl := Label.new()
	lbl.text = title_text
	lbl.add_theme_font_size_override("font_size", 12)
	lbl.add_theme_color_override("font_color", Color(0.88, 0.72, 0.48, 1.0))
	parent.add_child(lbl)


func _add_slider(parent: VBoxContainer, section: String, key: String, label_text: String, min_v: float, max_v: float, step_v: float) -> void:
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 6)
	parent.add_child(row)

	var lbl := Label.new()
	lbl.text = label_text
	lbl.custom_minimum_size = Vector2(126, 0)
	lbl.add_theme_font_size_override("font_size", 11)
	lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	row.add_child(lbl)

	var slider := HSlider.new()
	slider.min_value = min_v
	slider.max_value = max_v
	slider.step = step_v
	slider.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	slider.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	row.add_child(slider)

	var val_lbl := Label.new()
	val_lbl.custom_minimum_size = Vector2(44, 0)
	val_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	val_lbl.add_theme_font_size_override("font_size", 11)
	val_lbl.add_theme_color_override("font_color", Color(0.75, 0.70, 0.64, 1.0))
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
	chk.add_theme_font_size_override("font_size", 11)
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
	row.add_theme_constant_override("separation", 6)
	parent.add_child(row)

	var lbl := Label.new()
	lbl.text = label_text
	lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	lbl.add_theme_font_size_override("font_size", 11)
	lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	row.add_child(lbl)

	var opt := OptionButton.new()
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
	row.add_theme_constant_override("separation", 6)
	parent.add_child(row)

	var lbl := Label.new()
	lbl.text = label_text
	lbl.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	lbl.add_theme_font_size_override("font_size", 11)
	lbl.add_theme_color_override("font_color", Color(0.95, 0.92, 0.88, 1.0))
	row.add_child(lbl)

	var opt := OptionButton.new()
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
