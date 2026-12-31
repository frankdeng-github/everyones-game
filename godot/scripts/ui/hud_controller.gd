extends CanvasLayer

## Sunlit Cedar & Terracotta Fieldcraft HUD Controller.
## Zero programmer jargon on default player-facing surfaces; dev telemetry hidden behind F3.

signal command_bar_toggled(is_open: bool)
signal ui_blocking_changed(is_blocking: bool)
signal dialogue_focus_changed(is_open: bool)

const VisualTuningPanelScript = preload("res://runtime/visual_tuning_panel.gd")
const ControlBindings = preload("res://runtime/control_bindings.gd")

var _world: Node = null
var _our_world: Node = null
var _player: Node = null
var _audio_manager: Node = null

var _root: Control
var _status_pill: PanelContainer
var _status_label: Label
var _hp_label: Label
var _hp_bar: ProgressBar
var _mode_badge_label: Label
var _vitals_row: HBoxContainer
var _heart_fills: Array[ColorRect] = []
var _hunger_fills: Array[ColorRect] = []
var _air_row: HBoxContainer
var _air_fills: Array[ColorRect] = []
var _cooldown_bg: ColorRect
var _cooldown_fill: ColorRect
var _eat_bar_bg: ColorRect
var _eat_bar_fill: ColorRect
var _hint_pill: PanelContainer
var _hint_label: Label
var _camera_pill: PanelContainer
var _camera_btn: Button
var _camera_mode_initialized: bool = false
var _held_item_label: Label
var _hotbar_container: HBoxContainer
var _hotbar_slots: Array[PanelContainer] = []
var _hotbar_icons: Array[TextureRect] = []
var _hotbar_counts: Array[Label] = []
var _hotbar_dur_bgs: Array[ColorRect] = []
var _hotbar_dur_fills: Array[ColorRect] = []
var _crosshair: Control
var _underwater_overlay: ColorRect
var _is_underwater: bool = false
var _underwater_alpha: float = 0.0

var _toast_panel: PanelContainer
var _toast_label: Label
var _toast_timer: float = 0.0

var _workbench_modal: PanelContainer
var _recipe_list: VBoxContainer
var _backpack_grid: GridContainer
var _menu_modal: PanelContainer
var _mute_check: CheckBox
var _master_slider: HSlider
var _master_val_lbl: Label
var _sfx_slider: HSlider
var _sfx_val_lbl: Label
var _ambient_slider: HSlider
var _ambient_val_lbl: Label
var _bgm_slider: HSlider
var _bgm_val_lbl: Label
var _syncing_audio_ui: bool = false
var _licenses_modal: PanelContainer
var _licenses_text: TextEdit
var _dialogue_modal: PanelContainer
var _dialogue_speaker_label: Label
var _dialogue_body_label: Label
var _command_bar_panel: PanelContainer
var _command_input: LineEdit
var _debug_panel: PanelContainer
var _debug_label: Label
var _visual_tuning_panel: PanelContainer
var _quality_tier_opt: OptionButton

var _snapshot_data: Dictionary = {}
var _debug_visible: bool = false
var _visual_lab_open: bool = false
var _workbench_open: bool = false
var _menu_open: bool = false
var _licenses_open: bool = false
var _dialogue_open: bool = false
var _command_open: bool = false
var _seen_combat_events: Dictionary = {}
var _dismissed_dialogue_entity_id: int = -1
var _active_dialogue_entity_id: int = -1
var _cached_active_map: String = ""
var _cached_map_display_name: String = "阳光林地"
var _last_workbench_inv_sig: String = ""
var _slot_style_normal: StyleBoxFlat = null
var _slot_style_hover: StyleBoxFlat = null
var _slot_style_selected: StyleBoxFlat = null
var _hovered_hotbar_slot: int = -1
var _last_status_pos: Vector3i = Vector3i(999999, 999999, 999999)
var _last_status_map_name: String = ""
var _last_vitals_sig: String = ""

func _ready() -> void:
	_world = get_parent().get_node_or_null("WorldController")
	_our_world = get_parent().get_node_or_null("OurWorld")
	_player = get_parent().get_node_or_null("PlayerRig")
	_audio_manager = get_parent().get_node_or_null("AudioManager")

	_slot_style_normal = UiTheme.make_panel_style(UiTheme.BG_SLOT, 6, UiTheme.BORDER_SUBTLE, 1)
	_slot_style_hover = UiTheme.make_panel_style(UiTheme.BG_SLOT_HOVER, 6, UiTheme.BORDER_SUBTLE, 1)
	_slot_style_selected = UiTheme.make_panel_style(UiTheme.BG_SLOT, 6, UiTheme.ACCENT_TERRACOTTA, 2)

	_build_ui()

	if _our_world != null:
		if _our_world.has_signal("snapshot_updated"):
			_our_world.snapshot_updated.connect(_on_snapshot_updated)
		if _our_world.has_signal("command_output"):
			_our_world.command_output.connect(_on_command_output)
		if _our_world.has_signal("sim_error"):
			_our_world.sim_error.connect(_on_sim_error)

	if _player != null:
		if _player.has_signal("craft_toggled"):
			_player.craft_toggled.connect(toggle_workbench)
		if _player.has_signal("world_saved"):
			_player.world_saved.connect(show_toast.bind("世界已保存"))
		if _player.has_signal("hotbar_selected"):
			_player.hotbar_selected.connect(func(_idx: int): _refresh_hotbar())
		if _player.has_signal("camera_mode_changed"):
			_player.camera_mode_changed.connect(_on_camera_mode_changed)
		if _player.has_signal("underwater_changed"):
			_player.underwater_changed.connect(_on_underwater_changed)
		_on_camera_mode_changed(bool(_player.get("is_first_person")))

	_refresh_hotbar()
	_refresh_camera_ui(bool(_player.get("is_first_person")) if _player != null else false)

func _on_underwater_changed(is_underwater: bool) -> void:
	_is_underwater = is_underwater

func _process(delta: float) -> void:
	if _toast_timer > 0.0:
		_toast_timer -= delta
		if _toast_timer <= 0.0 and _toast_panel != null:
			_toast_panel.visible = false

	if _underwater_overlay != null:
		var target_alpha := 0.30 if _is_underwater else 0.0
		_underwater_alpha = move_toward(_underwater_alpha, target_alpha, delta * 2.4)
		_underwater_overlay.visible = _underwater_alpha > 0.005
		if _underwater_overlay.visible:
			_underwater_overlay.color = Color(0.08, 0.36, 0.46, _underwater_alpha)

	_update_status_pill()
	if _debug_visible:
		_update_debug_panel()

func _unhandled_input(event: InputEvent) -> void:
	if _visual_tuning_panel != null and _visual_tuning_panel.has_method("is_capturing_shortcut") and bool(_visual_tuning_panel.call("is_capturing_shortcut")):
		return
	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == KEY_ESCAPE:
			if _command_open or _dialogue_open or _workbench_open or _menu_open or _licenses_open or _visual_lab_open:
				close_all_modals()
			else:
				open_menu()
			get_viewport().set_input_as_handled()
			return
		if _dialogue_open and event.keycode == KEY_E:
			close_all_modals()
			get_viewport().set_input_as_handled()
			return
		if event.keycode == KEY_F3:
			toggle_debug()
			get_viewport().set_input_as_handled()
		elif event.keycode == KEY_F4:
			toggle_visual_tuning()
			get_viewport().set_input_as_handled()
		elif event.keycode == KEY_SLASH or event.keycode == KEY_T:
			if not _workbench_open and not _menu_open and not _command_open and not _dialogue_open and not _visual_lab_open:
				open_command_bar()
				get_viewport().set_input_as_handled()

func _build_ui() -> void:
	_root = Control.new()
	_root.set_anchors_preset(Control.PRESET_FULL_RECT)
	_root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.theme = UiTheme.build_theme()
	add_child(_root)

	# Soft underwater teal-blue tint behind all HUD panels when camera is submerged
	_underwater_overlay = ColorRect.new()
	_underwater_overlay.color = Color(0.08, 0.36, 0.46, 0.0)
	_underwater_overlay.set_anchors_preset(Control.PRESET_FULL_RECT)
	_underwater_overlay.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_underwater_overlay.visible = false
	_root.add_child(_underwater_overlay)

	# Center crisp + crosshair (shown only in 1st-person)
	_crosshair = Control.new()
	_crosshair.name = "Crosshair"
	_crosshair.set_anchors_preset(Control.PRESET_CENTER)
	_crosshair.offset_left = -10
	_crosshair.offset_top = -10
	_crosshair.offset_right = 10
	_crosshair.offset_bottom = 10
	_crosshair.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(_crosshair)

	for bar_cfg in [
		[Rect2(2, 8, 16, 4), Color(0.10, 0.08, 0.07, 0.65)],
		[Rect2(8, 2, 4, 16), Color(0.10, 0.08, 0.07, 0.65)],
		[Rect2(3, 9, 14, 2), Color(0.97, 0.95, 0.92, 0.92)],
		[Rect2(9, 3, 2, 14), Color(0.97, 0.95, 0.92, 0.92)],
	]:
		var bar := ColorRect.new()
		var r: Rect2 = bar_cfg[0]
		bar.position = r.position
		bar.size = r.size
		bar.color = bar_cfg[1]
		bar.mouse_filter = Control.MOUSE_FILTER_IGNORE
		_crosshair.add_child(bar)

	# Top-right compact perspective indicator & quick toggle button
	_camera_pill = PanelContainer.new()
	_camera_pill.name = "CameraModePill"
	_camera_pill.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_HUD_PILL, 8))
	_camera_pill.set_anchors_preset(Control.PRESET_TOP_RIGHT)
	_camera_pill.offset_left = -224
	_camera_pill.offset_top = 16
	_camera_pill.offset_right = -16
	_camera_pill.offset_bottom = 50
	_root.add_child(_camera_pill)

	_camera_btn = Button.new()
	_camera_btn.name = "CameraModeButton"
	_camera_btn.flat = true
	_camera_btn.focus_mode = Control.FOCUS_NONE
	_camera_btn.mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND
	_camera_btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	_camera_btn.add_theme_color_override("font_hover_color", UiTheme.ACCENT_AMBER)
	_camera_btn.add_theme_font_size_override("font_size", 13)
	_camera_btn.text = "视角：第三人称 [%s]" % ControlBindings.get_toggle_camera_key_label()
	_camera_btn.tooltip_text = "点击或按快捷键切换第三人称 / 第一人称视角"
	_camera_btn.pressed.connect(_on_camera_toggle_requested)
	_camera_pill.add_child(_camera_btn)

	# Top-left compact player status pill (no programmer jargon)
	_status_pill = PanelContainer.new()
	_status_pill.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_HUD_PILL, 8))
	_status_pill.position = Vector2(16, 16)
	_status_pill.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(_status_pill)

	var status_margin := MarginContainer.new()
	status_margin.add_theme_constant_override("margin_left", 12)
	status_margin.add_theme_constant_override("margin_right", 12)
	status_margin.add_theme_constant_override("margin_top", 6)
	status_margin.add_theme_constant_override("margin_bottom", 6)
	_status_pill.add_child(status_margin)

	var status_vbox := VBoxContainer.new()
	status_vbox.add_theme_constant_override("separation", 4)
	status_margin.add_child(status_vbox)

	_status_label = Label.new()
	_status_label.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	_status_label.add_theme_font_size_override("font_size", 13)
	_status_label.text = "%s · 坐标 0, 0, 0" % _resolve_map_display_name()
	status_vbox.add_child(_status_label)

	var hp_row := HBoxContainer.new()
	hp_row.add_theme_constant_override("separation", 8)
	status_vbox.add_child(hp_row)

	_hp_label = Label.new()
	_hp_label.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	_hp_label.add_theme_font_size_override("font_size", 12)
	_hp_label.text = "♥ 20 / 20"
	hp_row.add_child(_hp_label)

	_hp_bar = ProgressBar.new()
	_hp_bar.custom_minimum_size = Vector2(120, 10)
	_hp_bar.min_value = 0.0
	_hp_bar.max_value = 20.0
	_hp_bar.value = 20.0
	_hp_bar.show_percentage = false
	var hp_bg := StyleBoxFlat.new()
	hp_bg.bg_color = Color(0.18, 0.14, 0.12, 0.8)
	hp_bg.set_corner_radius_all(4)
	var hp_fill := StyleBoxFlat.new()
	hp_fill.bg_color = UiTheme.ACCENT_TERRACOTTA
	hp_fill.set_corner_radius_all(4)
	_hp_bar.add_theme_stylebox_override("background", hp_bg)
	_hp_bar.add_theme_stylebox_override("fill", hp_fill)
	hp_row.add_child(_hp_bar)

	_mode_badge_label = Label.new()
	_mode_badge_label.add_theme_color_override("font_color", UiTheme.ACCENT_AMBER)
	_mode_badge_label.add_theme_font_size_override("font_size", 12)
	_mode_badge_label.text = "✦ 创造模式 · 双击空格飞行"
	_mode_badge_label.visible = false
	status_vbox.add_child(_mode_badge_label)

	# Attack cooldown gauge under center crosshair
	_cooldown_bg = ColorRect.new()
	_cooldown_bg.color = Color(0.12, 0.10, 0.09, 0.78)
	_cooldown_bg.set_anchors_preset(Control.PRESET_CENTER)
	_cooldown_bg.offset_left = -22
	_cooldown_bg.offset_top = 12
	_cooldown_bg.offset_right = 22
	_cooldown_bg.offset_bottom = 16
	_cooldown_bg.visible = false
	_cooldown_bg.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(_cooldown_bg)

	_cooldown_fill = ColorRect.new()
	_cooldown_fill.color = Color(0.97, 0.90, 0.62, 0.95)
	_cooldown_fill.position = Vector2(0, 0)
	_cooldown_fill.size = Vector2(44, 4)
	_cooldown_fill.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_cooldown_bg.add_child(_cooldown_fill)

	# Bottom-right subtle keycap hint pill (kept clear of bottom-center hotbar on 1280x720)
	_hint_pill = PanelContainer.new()
	_hint_pill.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_HUD_PILL, 8))
	_hint_pill.set_anchors_preset(Control.PRESET_BOTTOM_RIGHT)
	_hint_pill.offset_left = -364
	_hint_pill.offset_top = -52
	_hint_pill.offset_right = -16
	_hint_pill.offset_bottom = -16
	_hint_pill.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(_hint_pill)

	var hint_margin := MarginContainer.new()
	hint_margin.add_theme_constant_override("margin_left", 10)
	hint_margin.add_theme_constant_override("margin_right", 10)
	hint_margin.add_theme_constant_override("margin_top", 6)
	hint_margin.add_theme_constant_override("margin_bottom", 6)
	_hint_pill.add_child(hint_margin)

	_hint_label = Label.new()
	_hint_label.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	_hint_label.add_theme_font_size_override("font_size", 12)
	_hint_label.text = "左键 挖/打  |  右键 放/吃  |  Q 丢弃  |  C 制作  |  %s 视角" % ControlBindings.get_toggle_camera_key_label()
	_hint_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	hint_margin.add_child(_hint_label)

	# Bottom-center hotbar + MC 10-heart / 10-hunger / 10-bubble survival vitals + held item label
	var hotbar_vbox := VBoxContainer.new()
	hotbar_vbox.set_anchors_preset(Control.PRESET_BOTTOM_WIDE)
	hotbar_vbox.offset_top = -152
	hotbar_vbox.offset_bottom = -16
	hotbar_vbox.alignment = BoxContainer.ALIGNMENT_END
	hotbar_vbox.add_theme_constant_override("separation", 4)
	hotbar_vbox.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(hotbar_vbox)

	_held_item_label = Label.new()
	_held_item_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_held_item_label.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	_held_item_label.add_theme_font_size_override("font_size", 14)
	hotbar_vbox.add_child(_held_item_label)

	var eat_center := CenterContainer.new()
	eat_center.mouse_filter = Control.MOUSE_FILTER_IGNORE
	hotbar_vbox.add_child(eat_center)

	_eat_bar_bg = ColorRect.new()
	_eat_bar_bg.custom_minimum_size = Vector2(120, 6)
	_eat_bar_bg.color = Color(0.14, 0.11, 0.09, 0.85)
	_eat_bar_bg.visible = false
	_eat_bar_bg.mouse_filter = Control.MOUSE_FILTER_IGNORE
	eat_center.add_child(_eat_bar_bg)

	_eat_bar_fill = ColorRect.new()
	_eat_bar_fill.color = Color(0.92, 0.68, 0.24, 1.0)
	_eat_bar_fill.position = Vector2(0, 0)
	_eat_bar_fill.size = Vector2(0, 6)
	_eat_bar_fill.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_eat_bar_bg.add_child(_eat_bar_fill)

	var vitals_center := CenterContainer.new()
	vitals_center.mouse_filter = Control.MOUSE_FILTER_IGNORE
	hotbar_vbox.add_child(vitals_center)

	var vitals_col := VBoxContainer.new()
	vitals_col.add_theme_constant_override("separation", 3)
	vitals_col.mouse_filter = Control.MOUSE_FILTER_IGNORE
	vitals_center.add_child(vitals_col)

	_air_row = HBoxContainer.new()
	_air_row.alignment = BoxContainer.ALIGNMENT_END
	_air_row.custom_minimum_size = Vector2(496, 12)
	_air_row.add_theme_constant_override("separation", 4)
	_air_row.visible = false
	_air_row.mouse_filter = Control.MOUSE_FILTER_IGNORE
	vitals_col.add_child(_air_row)
	for _ai in range(10):
		var b_bg := PanelContainer.new()
		b_bg.custom_minimum_size = Vector2(12, 12)
		b_bg.add_theme_stylebox_override("panel", UiTheme.make_panel_style(Color(0.08, 0.22, 0.30, 0.82), 6, Color(0.28, 0.68, 0.82, 0.7), 1))
		b_bg.mouse_filter = Control.MOUSE_FILTER_IGNORE
		_air_row.add_child(b_bg)
		var b_fill := ColorRect.new()
		b_fill.color = Color(0.32, 0.82, 0.94, 0.95)
		b_fill.set_anchors_preset(Control.PRESET_FULL_RECT)
		b_fill.mouse_filter = Control.MOUSE_FILTER_IGNORE
		b_bg.add_child(b_fill)
		_air_fills.append(b_fill)

	_vitals_row = HBoxContainer.new()
	_vitals_row.custom_minimum_size = Vector2(496, 14)
	_vitals_row.add_theme_constant_override("separation", 12)
	_vitals_row.mouse_filter = Control.MOUSE_FILTER_IGNORE
	vitals_col.add_child(_vitals_row)

	var hearts_box := HBoxContainer.new()
	hearts_box.add_theme_constant_override("separation", 4)
	hearts_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	hearts_box.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_vitals_row.add_child(hearts_box)
	for _hi in range(10):
		var h_slot := Control.new()
		h_slot.custom_minimum_size = Vector2(14, 12)
		h_slot.mouse_filter = Control.MOUSE_FILTER_IGNORE
		hearts_box.add_child(h_slot)
		var h_bg := ColorRect.new()
		h_bg.color = Color(0.18, 0.13, 0.11, 0.88)
		h_bg.size = Vector2(14, 12)
		h_bg.mouse_filter = Control.MOUSE_FILTER_IGNORE
		h_slot.add_child(h_bg)
		var h_fill := ColorRect.new()
		h_fill.color = Color(0.86, 0.28, 0.22, 1.0)
		h_fill.position = Vector2(1, 1)
		h_fill.size = Vector2(12, 10)
		h_fill.mouse_filter = Control.MOUSE_FILTER_IGNORE
		h_slot.add_child(h_fill)
		_heart_fills.append(h_fill)

	var hunger_box := HBoxContainer.new()
	hunger_box.add_theme_constant_override("separation", 4)
	hunger_box.alignment = BoxContainer.ALIGNMENT_END
	hunger_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	hunger_box.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_vitals_row.add_child(hunger_box)
	for _fi in range(10):
		var f_slot := Control.new()
		f_slot.custom_minimum_size = Vector2(14, 12)
		f_slot.mouse_filter = Control.MOUSE_FILTER_IGNORE
		hunger_box.add_child(f_slot)
		var f_bg := ColorRect.new()
		f_bg.color = Color(0.18, 0.14, 0.10, 0.88)
		f_bg.size = Vector2(14, 12)
		f_bg.mouse_filter = Control.MOUSE_FILTER_IGNORE
		f_slot.add_child(f_bg)
		var f_fill := ColorRect.new()
		f_fill.color = Color(0.88, 0.62, 0.20, 1.0)
		f_fill.position = Vector2(1, 1)
		f_fill.size = Vector2(12, 10)
		f_fill.mouse_filter = Control.MOUSE_FILTER_IGNORE
		f_slot.add_child(f_fill)
		_hunger_fills.append(f_fill)

	var hotbar_center := CenterContainer.new()
	hotbar_center.mouse_filter = Control.MOUSE_FILTER_IGNORE
	hotbar_vbox.add_child(hotbar_center)

	var hotbar_bg := PanelContainer.new()
	hotbar_bg.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_HUD_PILL, 8))
	hotbar_center.add_child(hotbar_bg)

	var hb_margin := MarginContainer.new()
	hb_margin.add_theme_constant_override("margin_left", 8)
	hb_margin.add_theme_constant_override("margin_right", 8)
	hb_margin.add_theme_constant_override("margin_top", 8)
	hb_margin.add_theme_constant_override("margin_bottom", 8)
	hotbar_bg.add_child(hb_margin)

	_hotbar_container = HBoxContainer.new()
	_hotbar_container.add_theme_constant_override("separation", 6)
	hb_margin.add_child(_hotbar_container)

	for i in range(9):
		var slot_idx := i
		var slot := PanelContainer.new()
		slot.custom_minimum_size = Vector2(48, 48)
		slot.mouse_filter = Control.MOUSE_FILTER_STOP
		slot.mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND
		slot.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_SLOT, 6))
		slot.mouse_entered.connect(func():
			_hovered_hotbar_slot = slot_idx
			_refresh_hotbar()
		)
		slot.mouse_exited.connect(func():
			if _hovered_hotbar_slot == slot_idx:
				_hovered_hotbar_slot = -1
				_refresh_hotbar()
		)
		slot.gui_input.connect(func(ev: InputEvent): _on_hotbar_slot_gui_input(ev, slot_idx, slot))
		_hotbar_container.add_child(slot)

		var overlay := Control.new()
		overlay.set_anchors_preset(Control.PRESET_FULL_RECT)
		overlay.mouse_filter = Control.MOUSE_FILTER_IGNORE
		slot.add_child(overlay)

		var icon := TextureRect.new()
		icon.set_anchors_preset(Control.PRESET_FULL_RECT)
		icon.offset_left = 6
		icon.offset_top = 6
		icon.offset_right = -6
		icon.offset_bottom = -6
		icon.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		icon.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		icon.mouse_filter = Control.MOUSE_FILTER_IGNORE
		overlay.add_child(icon)

		var key_lbl := Label.new()
		key_lbl.text = str(i + 1)
		key_lbl.position = Vector2(4, 2)
		key_lbl.add_theme_font_size_override("font_size", 10)
		key_lbl.add_theme_color_override("font_color", UiTheme.TEXT_MUTED)
		key_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
		overlay.add_child(key_lbl)

		var count_lbl := Label.new()
		count_lbl.set_anchors_preset(Control.PRESET_BOTTOM_RIGHT)
		count_lbl.offset_left = -28
		count_lbl.offset_top = -18
		count_lbl.offset_right = -4
		count_lbl.offset_bottom = -2
		count_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
		count_lbl.add_theme_font_size_override("font_size", 12)
		count_lbl.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
		count_lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
		overlay.add_child(count_lbl)

		var dur_bg := ColorRect.new()
		dur_bg.position = Vector2(6, 41)
		dur_bg.size = Vector2(36, 4)
		dur_bg.color = Color(0.08, 0.08, 0.08, 0.85)
		dur_bg.visible = false
		dur_bg.mouse_filter = Control.MOUSE_FILTER_IGNORE
		overlay.add_child(dur_bg)

		var dur_fill := ColorRect.new()
		dur_fill.position = Vector2(0, 0)
		dur_fill.size = Vector2(36, 4)
		dur_fill.color = Color(0.28, 0.85, 0.32, 1.0)
		dur_fill.mouse_filter = Control.MOUSE_FILTER_IGNORE
		dur_bg.add_child(dur_fill)

		_hotbar_slots.append(slot)
		_hotbar_icons.append(icon)
		_hotbar_counts.append(count_lbl)
		_hotbar_dur_bgs.append(dur_bg)
		_hotbar_dur_fills.append(dur_fill)

	# Toast notification
	_toast_panel = PanelContainer.new()
	_toast_panel.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_HUD_PILL, 8, UiTheme.ACCENT_AMBER, 1))
	_toast_panel.set_anchors_preset(Control.PRESET_CENTER_TOP)
	_toast_panel.offset_left = -180
	_toast_panel.offset_top = 20
	_toast_panel.offset_right = 180
	_toast_panel.offset_bottom = 56
	_toast_panel.visible = false
	_root.add_child(_toast_panel)

	_toast_label = Label.new()
	_toast_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_toast_label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	_toast_label.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	_toast_panel.add_child(_toast_label)

	# Workbench & Backpack Modal
	_build_workbench_modal()

	# Game Menu Modal
	_build_menu_modal()

	# Open-Source Licenses & AI Disclosure Modal
	_build_licenses_modal()

	# NPC Dialogue Modal
	_build_dialogue_modal()

	# Command Bar (hidden by default, opened with / or T)
	_build_command_bar()

	# F3 Developer Telemetry (hidden by default)
	_debug_panel = PanelContainer.new()
	_debug_panel.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_HUD_PILL, 8))
	_debug_panel.position = Vector2(16, 60)
	_debug_panel.visible = false
	_root.add_child(_debug_panel)

	var dbg_margin := MarginContainer.new()
	dbg_margin.add_theme_constant_override("margin_left", 10)
	dbg_margin.add_theme_constant_override("margin_right", 10)
	dbg_margin.add_theme_constant_override("margin_top", 8)
	dbg_margin.add_theme_constant_override("margin_bottom", 8)
	_debug_panel.add_child(dbg_margin)

	_debug_label = Label.new()
	_debug_label.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	_debug_label.add_theme_font_size_override("font_size", 12)
	dbg_margin.add_child(_debug_label)

	# Unified Game Menu (Esc) & Visual/Weather Tuning Lab (F4)
	_visual_tuning_panel = VisualTuningPanelScript.new()
	_visual_tuning_panel.name = "VisualTuningPanel"
	_visual_tuning_panel.configure_mode(true, true, true)
	_visual_tuning_panel.visible = false
	_visual_tuning_panel.panel_closed.connect(func() -> void:
		_menu_open = false
		_visual_lab_open = false
		_emit_blocking_state()
	)
	_visual_tuning_panel.resume_requested.connect(close_all_modals)
	_visual_tuning_panel.save_world_requested.connect(_on_save_pressed)
	_visual_tuning_panel.open_workbench_requested.connect(open_workbench)
	_visual_tuning_panel.open_licenses_requested.connect(open_licenses)
	_visual_tuning_panel.camera_toggle_requested.connect(_on_camera_toggle_requested)
	_visual_tuning_panel.camera_shortcut_changed.connect(_on_camera_shortcut_changed)
	_visual_tuning_panel.profile_saved.connect(func(_p: String) -> void:
		show_toast("画面与天气预设已保存")
	)
	_root.add_child(_visual_tuning_panel)
	call_deferred("_bind_visual_tuning_controller")

func _build_workbench_modal() -> void:
	_workbench_modal = PanelContainer.new()
	_workbench_modal.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_SURFACE, 10))
	_workbench_modal.set_anchors_preset(Control.PRESET_CENTER)
	_workbench_modal.offset_left = -360
	_workbench_modal.offset_top = -220
	_workbench_modal.offset_right = 360
	_workbench_modal.offset_bottom = 220
	_workbench_modal.visible = false
	_root.add_child(_workbench_modal)

	var margin := MarginContainer.new()
	margin.add_theme_constant_override("margin_left", 20)
	margin.add_theme_constant_override("margin_right", 20)
	margin.add_theme_constant_override("margin_top", 18)
	margin.add_theme_constant_override("margin_bottom", 18)
	_workbench_modal.add_child(margin)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 14)
	margin.add_child(vbox)

	var header := HBoxContainer.new()
	vbox.add_child(header)

	var title := Label.new()
	title.text = "制作台与背包"
	title.add_theme_font_size_override("font_size", 20)
	title.add_theme_color_override("font_color", UiTheme.TEXT_DARK)
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	header.add_child(title)

	var close_btn := Button.new()
	close_btn.text = "关闭 (Esc)"
	close_btn.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.BG_SLOT))
	close_btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	close_btn.pressed.connect(close_all_modals)
	header.add_child(close_btn)

	var cols := HBoxContainer.new()
	cols.add_theme_constant_override("separation", 20)
	cols.size_flags_vertical = Control.SIZE_EXPAND_FILL
	vbox.add_child(cols)

	# Left column: Workbench recipes
	var left_col := VBoxContainer.new()
	left_col.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	left_col.add_theme_constant_override("separation", 8)
	cols.add_child(left_col)

	var craft_hdr := Label.new()
	craft_hdr.text = "可制作配方"
	craft_hdr.add_theme_font_size_override("font_size", 14)
	craft_hdr.add_theme_color_override("font_color", UiTheme.TEXT_MUTED)
	left_col.add_child(craft_hdr)

	_recipe_list = VBoxContainer.new()
	_recipe_list.add_theme_constant_override("separation", 8)
	left_col.add_child(_recipe_list)

	# Right column: Backpack summary
	var right_col := VBoxContainer.new()
	right_col.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right_col.add_theme_constant_override("separation", 8)
	cols.add_child(right_col)

	var bag_hdr := Label.new()
	bag_hdr.text = "背包物品"
	bag_hdr.add_theme_font_size_override("font_size", 14)
	bag_hdr.add_theme_color_override("font_color", UiTheme.TEXT_MUTED)
	right_col.add_child(bag_hdr)

	_backpack_grid = GridContainer.new()
	_backpack_grid.columns = 4
	_backpack_grid.add_theme_constant_override("h_separation", 8)
	_backpack_grid.add_theme_constant_override("v_separation", 8)
	right_col.add_child(_backpack_grid)

func _build_menu_modal() -> void:
	_menu_modal = PanelContainer.new()
	_menu_modal.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_SURFACE, 10))
	_menu_modal.set_anchors_preset(Control.PRESET_CENTER)
	_menu_modal.offset_left = -210
	_menu_modal.offset_top = -245
	_menu_modal.offset_right = 210
	_menu_modal.offset_bottom = 245
	_menu_modal.visible = false
	_root.add_child(_menu_modal)

	var margin := MarginContainer.new()
	margin.add_theme_constant_override("margin_left", 20)
	margin.add_theme_constant_override("margin_right", 20)
	margin.add_theme_constant_override("margin_top", 20)
	margin.add_theme_constant_override("margin_bottom", 20)
	_menu_modal.add_child(margin)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 12)
	margin.add_child(vbox)

	var title := Label.new()
	title.text = "游戏菜单"
	title.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	title.add_theme_font_size_override("font_size", 20)
	title.add_theme_color_override("font_color", UiTheme.TEXT_DARK)
	vbox.add_child(title)

	var resume_btn := Button.new()
	resume_btn.text = "继续游玩"
	resume_btn.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.ACCENT_TERRACOTTA))
	resume_btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	resume_btn.pressed.connect(close_all_modals)
	vbox.add_child(resume_btn)

	# Audio Settings Card
	var audio_card := PanelContainer.new()
	audio_card.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_CARD, 8))
	vbox.add_child(audio_card)

	var audio_margin := MarginContainer.new()
	audio_margin.add_theme_constant_override("margin_left", 12)
	audio_margin.add_theme_constant_override("margin_right", 12)
	audio_margin.add_theme_constant_override("margin_top", 10)
	audio_margin.add_theme_constant_override("margin_bottom", 10)
	audio_card.add_child(audio_margin)

	var audio_vbox := VBoxContainer.new()
	audio_vbox.add_theme_constant_override("separation", 8)
	audio_margin.add_child(audio_vbox)

	var audio_hdr := HBoxContainer.new()
	audio_hdr.add_theme_constant_override("separation", 8)
	audio_vbox.add_child(audio_hdr)

	var audio_title := Label.new()
	audio_title.text = "声音设置"
	audio_title.add_theme_font_size_override("font_size", 14)
	audio_title.add_theme_color_override("font_color", UiTheme.TEXT_DARK)
	audio_title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	audio_hdr.add_child(audio_title)

	_mute_check = CheckBox.new()
	_mute_check.text = "静音"
	_mute_check.add_theme_color_override("font_color", UiTheme.TEXT_DARK)
	_mute_check.add_theme_color_override("font_pressed_color", UiTheme.ACCENT_TERRACOTTA)
	_mute_check.add_theme_color_override("font_hover_color", UiTheme.TEXT_DARK)
	_mute_check.toggled.connect(_on_mute_toggled)
	audio_hdr.add_child(_mute_check)

	var test_sfx_btn := Button.new()
	test_sfx_btn.text = "试听"
	test_sfx_btn.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.BG_SLOT, 4))
	test_sfx_btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	test_sfx_btn.add_theme_font_size_override("font_size", 12)
	test_sfx_btn.pressed.connect(func():
		if _audio_manager != null and _audio_manager.has_method("play_sfx"):
			_audio_manager.play_sfx("interact_chime", -2.0)
	)
	audio_hdr.add_child(test_sfx_btn)

	var master_row := _make_volume_slider_row("总音量", Callable(self, "_on_master_volume_changed"))
	_master_slider = master_row["slider"]
	_master_val_lbl = master_row["value_label"]
	audio_vbox.add_child(master_row["row"])

	var sfx_row := _make_volume_slider_row("动作音效", Callable(self, "_on_sfx_volume_changed"))
	_sfx_slider = sfx_row["slider"]
	_sfx_val_lbl = sfx_row["value_label"]
	audio_vbox.add_child(sfx_row["row"])

	var amb_row := _make_volume_slider_row("环境风声", Callable(self, "_on_ambient_volume_changed"))
	_ambient_slider = amb_row["slider"]
	_ambient_val_lbl = amb_row["value_label"]
	audio_vbox.add_child(amb_row["row"])

	var bgm_row := _make_volume_slider_row("背景音乐", Callable(self, "_on_bgm_volume_changed"))
	_bgm_slider = bgm_row["slider"]
	_bgm_val_lbl = bgm_row["value_label"]
	audio_vbox.add_child(bgm_row["row"])

	var quality_row := HBoxContainer.new()
	quality_row.add_theme_constant_override("separation", 10)
	var quality_lbl := Label.new()
	quality_lbl.text = "画面品质"
	quality_lbl.custom_minimum_size = Vector2(64, 0)
	quality_lbl.add_theme_font_size_override("font_size", 13)
	quality_lbl.add_theme_color_override("font_color", UiTheme.TEXT_DARK)
	quality_row.add_child(quality_lbl)
	_quality_tier_opt = OptionButton.new()
	_quality_tier_opt.add_item("流畅（低）")
	_quality_tier_opt.add_item("均衡（中）")
	_quality_tier_opt.add_item("精致（高）")
	_quality_tier_opt.selected = 1
	_quality_tier_opt.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_quality_tier_opt.item_selected.connect(_on_quality_tier_selected)
	quality_row.add_child(_quality_tier_opt)
	audio_vbox.add_child(quality_row)

	var save_btn := Button.new()
	save_btn.text = "保存世界"
	save_btn.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.ACCENT_SAGE))
	save_btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	save_btn.pressed.connect(_on_save_pressed)
	vbox.add_child(save_btn)

	var craft_btn := Button.new()
	craft_btn.text = "打开制作台与背包"
	craft_btn.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.BG_SLOT))
	craft_btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	craft_btn.pressed.connect(open_workbench)
	vbox.add_child(craft_btn)

	var licenses_btn := Button.new()
	licenses_btn.text = "开源许可与声明"
	licenses_btn.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.BG_SLOT))
	licenses_btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	licenses_btn.pressed.connect(open_licenses)
	vbox.add_child(licenses_btn)

	_sync_audio_settings_ui()

func _make_volume_slider_row(label_text: String, on_changed: Callable) -> Dictionary:
	var row := HBoxContainer.new()
	row.add_theme_constant_override("separation", 10)

	var lbl := Label.new()
	lbl.text = label_text
	lbl.custom_minimum_size = Vector2(64, 0)
	lbl.add_theme_font_size_override("font_size", 13)
	lbl.add_theme_color_override("font_color", UiTheme.TEXT_DARK)
	row.add_child(lbl)

	var slider := HSlider.new()
	slider.min_value = 0.0
	slider.max_value = 100.0
	slider.step = 1.0
	slider.value = 100.0
	slider.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	slider.size_flags_vertical = Control.SIZE_SHRINK_CENTER
	slider.value_changed.connect(on_changed)
	row.add_child(slider)

	var val_lbl := Label.new()
	val_lbl.text = "100%"
	val_lbl.custom_minimum_size = Vector2(42, 0)
	val_lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	val_lbl.add_theme_font_size_override("font_size", 12)
	val_lbl.add_theme_color_override("font_color", UiTheme.TEXT_MUTED)
	row.add_child(val_lbl)

	return {"row": row, "slider": slider, "value_label": val_lbl}

func _sync_audio_settings_ui() -> void:
	if _audio_manager == null or not _audio_manager.has_method("get_audio_settings"):
		return
	var st: Dictionary = _audio_manager.get_audio_settings()
	_syncing_audio_ui = true
	var muted: bool = bool(st.get("muted", false))
	var mv: float = roundf(clampf(float(st.get("master_volume", 1.0)), 0.0, 1.0) * 100.0)
	var sv: float = roundf(clampf(float(st.get("sfx_volume", 1.0)), 0.0, 1.0) * 100.0)
	var av: float = roundf(clampf(float(st.get("ambient_volume", 1.0)), 0.0, 1.0) * 100.0)
	var bv: float = roundf(clampf(float(st.get("bgm_volume", 0.75)), 0.0, 1.0) * 100.0)
	if _mute_check != null:
		_mute_check.button_pressed = muted
	if _master_slider != null:
		_master_slider.value = mv
	if _master_val_lbl != null:
		_master_val_lbl.text = "%d%%" % int(mv)
	if _sfx_slider != null:
		_sfx_slider.value = sv
	if _sfx_val_lbl != null:
		_sfx_val_lbl.text = "%d%%" % int(sv)
	if _ambient_slider != null:
		_ambient_slider.value = av
	if _ambient_val_lbl != null:
		_ambient_val_lbl.text = "%d%%" % int(av)
	if _bgm_slider != null:
		_bgm_slider.value = bv
	if _bgm_val_lbl != null:
		_bgm_val_lbl.text = "%d%%" % int(bv)
	_syncing_audio_ui = false

func _on_mute_toggled(pressed: bool) -> void:
	if _syncing_audio_ui:
		return
	if _audio_manager != null and _audio_manager.has_method("set_muted"):
		_audio_manager.set_muted(pressed)

func _on_master_volume_changed(val: float) -> void:
	if _master_val_lbl != null:
		_master_val_lbl.text = "%d%%" % int(roundf(val))
	if _syncing_audio_ui:
		return
	if _audio_manager != null and _audio_manager.has_method("set_master_volume"):
		_audio_manager.set_master_volume(val / 100.0)

func _on_sfx_volume_changed(val: float) -> void:
	if _sfx_val_lbl != null:
		_sfx_val_lbl.text = "%d%%" % int(roundf(val))
	if _syncing_audio_ui:
		return
	if _audio_manager != null and _audio_manager.has_method("set_sfx_volume"):
		_audio_manager.set_sfx_volume(val / 100.0)

func _on_ambient_volume_changed(val: float) -> void:
	if _ambient_val_lbl != null:
		_ambient_val_lbl.text = "%d%%" % int(roundf(val))
	if _syncing_audio_ui:
		return
	if _audio_manager != null and _audio_manager.has_method("set_ambient_volume"):
		_audio_manager.set_ambient_volume(val / 100.0)

func _on_bgm_volume_changed(val: float) -> void:
	if _bgm_val_lbl != null:
		_bgm_val_lbl.text = "%d%%" % int(roundf(val))
	if _syncing_audio_ui:
		return
	if _audio_manager != null and _audio_manager.has_method("set_bgm_volume"):
		_audio_manager.set_bgm_volume(val / 100.0)

func _build_licenses_modal() -> void:
	_licenses_modal = PanelContainer.new()
	_licenses_modal.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_SURFACE, 10))
	_licenses_modal.set_anchors_preset(Control.PRESET_CENTER)
	_licenses_modal.offset_left = -380
	_licenses_modal.offset_top = -240
	_licenses_modal.offset_right = 380
	_licenses_modal.offset_bottom = 240
	_licenses_modal.visible = false
	_root.add_child(_licenses_modal)

	var margin := MarginContainer.new()
	margin.add_theme_constant_override("margin_left", 20)
	margin.add_theme_constant_override("margin_right", 20)
	margin.add_theme_constant_override("margin_top", 16)
	margin.add_theme_constant_override("margin_bottom", 16)
	_licenses_modal.add_child(margin)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 10)
	margin.add_child(vbox)

	var header := HBoxContainer.new()
	header.add_theme_constant_override("separation", 8)
	vbox.add_child(header)

	var title := Label.new()
	title.text = "开源许可与素材声明"
	title.add_theme_font_size_override("font_size", 18)
	title.add_theme_color_override("font_color", UiTheme.TEXT_DARK)
	title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	header.add_child(title)

	var tab_oss := Button.new()
	tab_oss.text = "开源许可"
	tab_oss.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.ACCENT_TERRACOTTA))
	tab_oss.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	tab_oss.pressed.connect(func(): _show_licenses_tab("oss"))
	header.add_child(tab_oss)

	var tab_ai := Button.new()
	tab_ai.text = "AI 与素材声明"
	tab_ai.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.ACCENT_SAGE))
	tab_ai.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	tab_ai.pressed.connect(func(): _show_licenses_tab("ai"))
	header.add_child(tab_ai)

	var close_btn := Button.new()
	close_btn.text = "关闭 (Esc)"
	close_btn.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.BG_SLOT))
	close_btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	close_btn.pressed.connect(close_all_modals)
	header.add_child(close_btn)

	_licenses_text = TextEdit.new()
	_licenses_text.editable = false
	_licenses_text.wrap_mode = TextEdit.LINE_WRAPPING_BOUNDARY
	_licenses_text.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_licenses_text.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	_licenses_text.add_theme_color_override("font_readonly_color", UiTheme.TEXT_LIGHT)
	_licenses_text.add_theme_stylebox_override("normal", UiTheme.make_panel_style(UiTheme.BG_SLOT, 6))
	vbox.add_child(_licenses_text)

func _build_dialogue_modal() -> void:
	_dialogue_modal = PanelContainer.new()
	_dialogue_modal.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_SURFACE, 12, UiTheme.BORDER_SUBTLE, 2))
	_dialogue_modal.set_anchors_preset(Control.PRESET_CENTER_BOTTOM)
	_dialogue_modal.offset_left = -280
	_dialogue_modal.offset_top = -260
	_dialogue_modal.offset_right = 280
	_dialogue_modal.offset_bottom = -120
	_dialogue_modal.visible = false
	_root.add_child(_dialogue_modal)

	var margin := MarginContainer.new()
	margin.add_theme_constant_override("margin_left", 18)
	margin.add_theme_constant_override("margin_right", 18)
	margin.add_theme_constant_override("margin_top", 14)
	margin.add_theme_constant_override("margin_bottom", 14)
	_dialogue_modal.add_child(margin)

	var vbox := VBoxContainer.new()
	vbox.add_theme_constant_override("separation", 10)
	margin.add_child(vbox)

	_dialogue_speaker_label = Label.new()
	_dialogue_speaker_label.add_theme_font_size_override("font_size", 16)
	_dialogue_speaker_label.add_theme_color_override("font_color", UiTheme.ACCENT_TERRACOTTA)
	vbox.add_child(_dialogue_speaker_label)

	_dialogue_body_label = Label.new()
	_dialogue_body_label.add_theme_font_size_override("font_size", 14)
	_dialogue_body_label.add_theme_color_override("font_color", UiTheme.TEXT_DARK)
	_dialogue_body_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	vbox.add_child(_dialogue_body_label)

	var footer := HBoxContainer.new()
	footer.alignment = BoxContainer.ALIGNMENT_END
	vbox.add_child(footer)

	var close_btn := Button.new()
	close_btn.text = "关闭 (E / Esc)"
	close_btn.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.ACCENT_TERRACOTTA))
	close_btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	close_btn.pressed.connect(close_all_modals)
	footer.add_child(close_btn)

func _build_command_bar() -> void:
	_command_bar_panel = PanelContainer.new()
	_command_bar_panel.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_HUD_PILL, 8))
	_command_bar_panel.set_anchors_preset(Control.PRESET_BOTTOM_WIDE)
	_command_bar_panel.offset_left = 120
	_command_bar_panel.offset_right = -120
	_command_bar_panel.offset_top = -156
	_command_bar_panel.offset_bottom = -114
	_command_bar_panel.visible = false
	_root.add_child(_command_bar_panel)

	_command_input = LineEdit.new()
	_command_input.placeholder_text = "输入指令（例如 /tp 0 24 0 或 /save）..."
	_command_input.text_submitted.connect(_on_command_submitted)
	_command_bar_panel.add_child(_command_input)

func _resolve_map_display_name() -> String:
	var active_map := OS.get_environment("EVERYONES_GAME_MAP_PRESET").strip_edges()
	if active_map.is_empty():
		var wb_path := "res://../data/workbench.json"
		if FileAccess.file_exists(wb_path):
			var wf := FileAccess.open(wb_path, FileAccess.READ)
			if wf != null:
				var wp = JSON.parse_string(wf.get_as_text())
				if typeof(wp) == TYPE_DICTIONARY:
					active_map = str(wp.get("active_map", "")).strip_edges()
	if active_map.is_empty():
		active_map = "sunlit_grove"
	var map_path := "res://../data/maps/%s.json" % active_map
	if FileAccess.file_exists(map_path):
		var mf := FileAccess.open(map_path, FileAccess.READ)
		if mf != null:
			var mp = JSON.parse_string(mf.get_as_text())
			if typeof(mp) == TYPE_DICTIONARY:
				var friendly := str(mp.get("name", "")).strip_edges()
				if not friendly.is_empty():
					return friendly
	return active_map if not active_map.is_empty() else "阳光林地"

func _update_status_pill() -> void:
	if _status_label == null or _player == null:
		return
	var pos: Vector3 = _player.global_position
	var active_map := str(_snapshot_data.get("active_map", ""))
	if active_map != _cached_active_map:
		_cached_active_map = active_map
		_cached_map_display_name = _resolve_map_display_name()
	var pos_i := Vector3i(int(round(pos.x)), int(round(pos.y)), int(round(pos.z)))
	if pos_i != _last_status_pos or _cached_map_display_name != _last_status_map_name:
		_last_status_pos = pos_i
		_last_status_map_name = _cached_map_display_name
		_status_label.text = "%s · 位置 %d, %d, %d" % [_cached_map_display_name, pos_i.x, pos_i.y, pos_i.z]
	var hp := float(_snapshot_data.get("player_hp", 20.0))
	var max_hp := float(_snapshot_data.get("player_max_hp", 20.0))
	var hunger := int(_snapshot_data.get("player_hunger", 20))
	var air_ticks := int(_snapshot_data.get("player_air_ticks", 300))
	var max_air := maxi(1, int(_snapshot_data.get("player_max_air_ticks", 300)))
	var game_mode := str(_snapshot_data.get("game_mode", "survival"))
	var is_creative := game_mode == "creative"
	var attack_charge := float(_snapshot_data.get("attack_charge", 1.0))
	var eating_progress := float(_snapshot_data.get("eating_progress", 0.0))

	var vitals_sig := "%d|%d|%d|%d|%d|%s|%d|%d" % [
		int(round(hp * 10.0)),
		int(round(max_hp * 10.0)),
		hunger,
		air_ticks,
		max_air,
		game_mode,
		int(round(attack_charge * 100.0)),
		int(round(eating_progress * 100.0)),
	]
	if vitals_sig == _last_vitals_sig:
		return
	_last_vitals_sig = vitals_sig

	if _hp_label != null:
		_hp_label.visible = not is_creative
		_hp_label.text = "♥ %d / %d" % [int(round(hp)), int(round(max_hp))]
	if _hp_bar != null:
		_hp_bar.visible = not is_creative
		_hp_bar.max_value = maxf(1.0, max_hp)
		_hp_bar.value = clampf(hp, 0.0, max_hp)
	if _mode_badge_label != null:
		_mode_badge_label.visible = is_creative

	if _vitals_row != null:
		_vitals_row.visible = not is_creative
	if not is_creative:
		var scaled_hp := clampf(hp / maxf(1.0, max_hp) * 20.0, 0.0, 20.0)
		for hi in range(_heart_fills.size()):
			var slot_hp := clampf(scaled_hp - float(hi * 2), 0.0, 2.0)
			_heart_fills[hi].visible = slot_hp > 0.05
			_heart_fills[hi].size.x = 12.0 if slot_hp >= 1.5 else 6.0
		var hunger_col := Color(0.92, 0.36, 0.18, 1.0) if hunger <= 6 else Color(0.88, 0.62, 0.20, 1.0)
		for fi in range(_hunger_fills.size()):
			var slot_f := clampi(hunger - fi * 2, 0, 2)
			_hunger_fills[fi].visible = slot_f > 0
			_hunger_fills[fi].size.x = 12.0 if slot_f >= 2 else 6.0
			_hunger_fills[fi].color = hunger_col
	if _air_row != null:
		var show_air := (not is_creative) and air_ticks < max_air
		_air_row.visible = show_air
		if show_air:
			var bubbles := int(ceil(float(air_ticks) / float(max_air) * 10.0))
			for ai in range(_air_fills.size()):
				_air_fills[ai].visible = ai < bubbles
	if _cooldown_bg != null and _cooldown_fill != null:
		var show_cd := attack_charge < 0.99
		_cooldown_bg.visible = show_cd
		if show_cd:
			_cooldown_fill.size.x = clampf(attack_charge, 0.0, 1.0) * 44.0
	if _eat_bar_bg != null and _eat_bar_fill != null:
		var show_eat := eating_progress > 0.01
		_eat_bar_bg.visible = show_eat
		if show_eat:
			_eat_bar_fill.size.x = clampf(eating_progress, 0.0, 1.0) * 120.0

func _on_camera_mode_changed(first_person: bool) -> void:
	if _crosshair != null:
		_crosshair.visible = first_person
	_refresh_camera_ui(first_person)
	if _visual_tuning_panel != null and _visual_tuning_panel.has_method("set_camera_mode_state"):
		_visual_tuning_panel.call("set_camera_mode_state", first_person)
	if _camera_mode_initialized:
		var key_lbl := ControlBindings.get_toggle_camera_key_label()
		show_toast(("第一人称视角（按 %s 切回）" if first_person else "第三人称视角（按 %s 切换）") % key_lbl, 1.8)
	_camera_mode_initialized = true

func _refresh_camera_ui(first_person: bool) -> void:
	var key_lbl := ControlBindings.get_toggle_camera_key_label()
	if _camera_btn != null:
		_camera_btn.text = "视角：%s [%s]" % ["第一人称" if first_person else "第三人称", key_lbl]
	if _hint_label != null:
		_hint_label.text = "左键 挖/打  |  右键 放/吃  |  Q 丢弃  |  C 制作  |  %s 视角" % key_lbl

func _on_camera_toggle_requested() -> void:
	if _player != null and _player.has_method("toggle_camera_mode"):
		_player.call("toggle_camera_mode")

func _on_camera_shortcut_changed(key_label: String) -> void:
	var is_fp := bool(_player.get("is_first_person")) if _player != null else false
	_refresh_camera_ui(is_fp)
	show_toast("视角切换快捷键已设为：%s" % key_label, 1.8)

func _on_hotbar_slot_gui_input(ev: InputEvent, slot_idx: int, slot_ctrl: Control) -> void:
	if ev is InputEventMouseButton and ev.pressed and ev.button_index == MOUSE_BUTTON_LEFT:
		if _player != null and _player.has_method("select_hotbar_slot"):
			_player.select_hotbar_slot(slot_idx)
		slot_ctrl.accept_event()

func _refresh_hotbar() -> void:
	if _player == null:
		return
	var items: Array = _player.hotbar_items
	var selected: int = _player.selected_hotbar_index
	var inv_map: Dictionary = {}
	for entry in _snapshot_data.get("inventory", []):
		if typeof(entry) == TYPE_DICTIONARY:
			inv_map[str(entry.get("item_key", ""))] = int(entry.get("count", 0))

	var hotbar_snaps: Array = _snapshot_data.get("hotbar", []) if typeof(_snapshot_data.get("hotbar", null)) == TYPE_ARRAY else []

	for i in range(mini(9, _hotbar_slots.size())):
		var is_selected := (i == selected)
		var style := _slot_style_selected if is_selected else (_slot_style_hover if i == _hovered_hotbar_slot else _slot_style_normal)
		_hotbar_slots[i].add_theme_stylebox_override("panel", style)

		var dur_bg := _hotbar_dur_bgs[i] if i < _hotbar_dur_bgs.size() else null
		var dur_fill := _hotbar_dur_fills[i] if i < _hotbar_dur_fills.size() else null
		var hb_entry: Dictionary = hotbar_snaps[i] if i < hotbar_snaps.size() and typeof(hotbar_snaps[i]) == TYPE_DICTIONARY else {}

		if i < items.size():
			var item_id: String = str(items[i])
			_hotbar_icons[i].texture = UiCatalog.get_item_texture(item_id)
			var slot_cnt := int(hb_entry.get("count", inv_map.get(item_id, 0)))
			_hotbar_counts[i].text = str(slot_cnt) if slot_cnt > 1 else ""
			var cur_dur := int(hb_entry.get("durability", -1))
			var max_dur := int(hb_entry.get("max_durability", 0))
			if dur_bg != null and dur_fill != null:
				if max_dur > 0 and cur_dur >= 0 and cur_dur < max_dur:
					var ratio := clampf(float(cur_dur) / float(max_dur), 0.0, 1.0)
					dur_bg.visible = true
					dur_fill.size.x = maxf(2.0, 36.0 * ratio)
					dur_fill.color = Color(0.28, 0.85, 0.32) if ratio > 0.5 else (Color(0.95, 0.78, 0.22) if ratio > 0.2 else Color(0.92, 0.26, 0.22))
				else:
					dur_bg.visible = false
			if is_selected:
				var display := UiCatalog.display_name(item_id)
				var dmg := UiCatalog.get_attack_damage(item_id)
				var ikind := UiCatalog.get_item_kind(item_id)
				if (ikind == "weapon" or ikind == "tool") and max_dur > 0 and cur_dur >= 0:
					_held_item_label.text = "%s · 耐久 %d/%d" % [display, cur_dur, max_dur]
				elif ikind == "weapon" and dmg > 0.0:
					_held_item_label.text = "%s · 攻击 %d" % [display, int(round(dmg))]
				else:
					_held_item_label.text = display
		else:
			_hotbar_icons[i].texture = null
			_hotbar_counts[i].text = ""
			if dur_bg != null:
				dur_bg.visible = false

func _populate_workbench() -> void:
	for c in _recipe_list.get_children():
		c.queue_free()
	for c in _backpack_grid.get_children():
		c.queue_free()

	var recipes := UiCatalog.get_recipes()
	for r in recipes:
		if typeof(r) != TYPE_DICTIONARY:
			continue
		var rid: String = str(r.get("key", ""))
		var out_dict: Dictionary = r.get("output", {})
		var out_item: String = str(out_dict.get("item", ""))
		var out_count: int = int(out_dict.get("count", 1))
		var inputs: Array = r.get("inputs", [])
		var input_parts: PackedStringArray = []
		for inp in inputs:
			if typeof(inp) == TYPE_DICTIONARY:
				var in_item: String = str(inp.get("item", ""))
				var in_cnt: int = int(inp.get("count", 1))
				input_parts.append("%s x%d" % [UiCatalog.display_name(in_item), in_cnt])
		var desc_text := "%s -> %s x%d" % [" + ".join(input_parts), UiCatalog.display_name(out_item), out_count]

		var card := PanelContainer.new()
		card.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_CARD, 8))
		_recipe_list.add_child(card)

		var hbox := HBoxContainer.new()
		hbox.add_theme_constant_override("separation", 10)
		card.add_child(hbox)

		var info := VBoxContainer.new()
		info.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		hbox.add_child(info)

		var name_lbl := Label.new()
		name_lbl.text = UiCatalog.recipe_title(rid, out_item)
		name_lbl.add_theme_color_override("font_color", UiTheme.TEXT_DARK)
		info.add_child(name_lbl)

		var desc_lbl := Label.new()
		desc_lbl.text = desc_text
		desc_lbl.add_theme_font_size_override("font_size", 12)
		desc_lbl.add_theme_color_override("font_color", UiTheme.TEXT_MUTED)
		info.add_child(desc_lbl)

		var btn := Button.new()
		btn.text = "制作"
		btn.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.ACCENT_TERRACOTTA))
		btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
		btn.pressed.connect(func(): _on_craft_pressed(rid))
		hbox.add_child(btn)

	var inv_list: Array = _snapshot_data.get("inventory", [])
	var bag_slot_idx := 0
	for entry in inv_list:
		if typeof(entry) != TYPE_DICTIONARY:
			continue
		var item_id: String = str(entry.get("item_key", ""))
		var cnt := int(entry.get("count", 0))
		if item_id.is_empty() or cnt <= 0:
			continue
		var cur_slot := bag_slot_idx
		bag_slot_idx += 1
		var slot := PanelContainer.new()
		slot.custom_minimum_size = Vector2(56, 56)
		slot.tooltip_text = UiCatalog.display_name(item_id)
		var is_sel := (_player != null and cur_slot < 9 and int(_player.selected_hotbar_index) == cur_slot)
		slot.add_theme_stylebox_override("panel", _slot_style_selected if is_sel else UiTheme.make_panel_style(UiTheme.BG_SLOT, 6))
		if cur_slot < 9:
			slot.mouse_filter = Control.MOUSE_FILTER_STOP
			slot.mouse_default_cursor_shape = Control.CURSOR_POINTING_HAND
			slot.gui_input.connect(func(ev: InputEvent):
				if ev is InputEventMouseButton and ev.pressed and ev.button_index == MOUSE_BUTTON_LEFT:
					if _player != null and _player.has_method("select_hotbar_slot"):
						_player.select_hotbar_slot(cur_slot)
						_populate_workbench()
						show_toast("已选定：%s" % UiCatalog.display_name(item_id), 1.4)
					slot.accept_event()
			)
		_backpack_grid.add_child(slot)

		var icon := TextureRect.new()
		icon.texture = UiCatalog.get_item_texture(str(item_id))
		icon.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		icon.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		icon.mouse_filter = Control.MOUSE_FILTER_IGNORE
		slot.add_child(icon)

		var lbl := Label.new()
		lbl.text = str(cnt)
		lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
		lbl.vertical_alignment = VERTICAL_ALIGNMENT_BOTTOM
		lbl.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
		lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
		slot.add_child(lbl)

func _on_craft_pressed(recipe_id: String) -> void:
	if _our_world != null and _our_world.has_method("send_command_json"):
		_our_world.send_command_json(JSON.stringify({"type": "craft", "recipe_key": recipe_id}))

func _on_save_pressed() -> void:
	if _our_world != null and _our_world.has_method("save_all_dirty"):
		_our_world.save_all_dirty()
		show_toast("世界已保存")
	close_all_modals()

func _on_command_submitted(text: String) -> void:
	var trimmed := text.strip_edges()
	if not trimmed.is_empty() and _our_world != null and _our_world.has_method("execute_command"):
		_our_world.execute_command(trimmed)
	_command_input.clear()
	close_all_modals()

func _on_snapshot_updated(snapshot_json: String) -> void:
	var parsed = JSON.parse_string(snapshot_json)
	if typeof(parsed) == TYPE_DICTIONARY:
		_snapshot_data = parsed
		_refresh_hotbar()
		if _workbench_open:
			var inv_sig := str(parsed.get("inventory", []))
			if inv_sig != _last_workbench_inv_sig:
				_last_workbench_inv_sig = inv_sig
				_populate_workbench()

		var dlg = parsed.get("active_dialogue", null)
		if typeof(dlg) == TYPE_DICTIONARY and not dlg.is_empty():
			var dlg_eid := int(dlg.get("entity_id", -1))
			if dlg_eid != _dismissed_dialogue_entity_id:
				_active_dialogue_entity_id = dlg_eid
				var speaker := str(dlg.get("speaker", "村民"))
				var lines_arr: Array = dlg.get("lines", [])
				var lines_str := "\n".join(PackedStringArray(lines_arr))
				if _dialogue_speaker_label != null:
					_dialogue_speaker_label.text = speaker
				if _dialogue_body_label != null:
					_dialogue_body_label.text = lines_str
				if not _dialogue_open:
					close_all_modals()
					_dialogue_open = true
					if _dialogue_modal != null:
						_dialogue_modal.visible = true
					_emit_blocking_state()
		else:
			_dismissed_dialogue_entity_id = -1
			_active_dialogue_entity_id = -1
			if _dialogue_open:
				_dialogue_open = false
				if _dialogue_modal != null:
					_dialogue_modal.visible = false
				_emit_blocking_state()

		var combat_events: Array = parsed.get("recent_combat_events", [])
		if _seen_combat_events.size() > 64:
			_seen_combat_events.clear()
		for ev in combat_events:
			if typeof(ev) != TYPE_DICTIONARY:
				continue
			var ev_key := str(ev)
			if _seen_combat_events.has(ev_key):
				continue
			_seen_combat_events[ev_key] = true
			var ev_kind := str(ev.get("kind", ""))
			if ev_kind == "entity_hit_player":
				show_toast("受到攻击 -%d 生命" % int(round(float(ev.get("damage", 0)))))
				if _audio_manager != null:
					var attacker_id := int(ev.get("attacker_id", -1))
					var attacker_key: String = ""
					var attacker_pos := Vector3.ZERO
					var ent_arr: Array = parsed.get("entities", []) if typeof(parsed.get("entities", null)) == TYPE_ARRAY else []
					for ent in ent_arr:
						if typeof(ent) == TYPE_DICTIONARY and int(ent.get("id", -2)) == attacker_id:
							attacker_key = str(ent.get("entity_key", ""))
							attacker_pos = Vector3(float(ent.get("x", 0.0)), float(ent.get("y", 0.0)), float(ent.get("z", 0.0)))
							break
					if not attacker_key.is_empty() and _audio_manager.has_method("play_entity_sfx_3d"):
						_audio_manager.play_entity_sfx_3d(attacker_key, "attack", attacker_pos, -2.0)
					if _audio_manager.has_method("play_entity_sfx"):
						_audio_manager.play_entity_sfx("player", "hurt", -2.0)
			elif ev_kind == "fall_damage":
				show_toast("摔落 -%d 生命" % int(round(float(ev.get("damage", 0)))))
				if _audio_manager != null and _audio_manager.has_method("play_entity_sfx"):
					_audio_manager.play_entity_sfx("player", "hurt", -2.0)
			elif ev_kind == "drown_damage":
				show_toast("溺水 -%d 生命" % int(round(float(ev.get("damage", 0)))))
				if _audio_manager != null and _audio_manager.has_method("play_entity_sfx"):
					_audio_manager.play_entity_sfx("player", "hurt", -2.0)
			elif ev_kind == "suffocate_damage":
				show_toast("窒息 -%d 生命" % int(round(float(ev.get("damage", 0)))))
				if _audio_manager != null and _audio_manager.has_method("play_entity_sfx"):
					_audio_manager.play_entity_sfx("player", "hurt", -2.0)
			elif ev_kind == "starve_damage":
				show_toast("饥饿 -%d 生命" % int(round(float(ev.get("damage", 0)))))
			elif ev_kind == "player_crit_entity":
				show_toast("暴击！-%d" % int(round(float(ev.get("damage", 0)))), 1.4)
			elif ev_kind == "food_eaten":
				show_toast("已进食，恢复饱食度", 1.5)
			elif ev_kind == "loot_drop":
				var msg := str(ev.get("message", ""))
				if not msg.is_empty():
					show_toast(msg)
			elif ev_kind == "player_respawned":
				show_toast("已重生，恢复满生命")

func _on_command_output(ok: bool, message: String) -> void:
	show_toast(message if ok else "指令未生效：" + message)

func _on_sim_error(message: String) -> void:
	show_toast("提示：" + message)

func show_toast(message: String, duration: float = 2.5) -> void:
	if _toast_label == null or _toast_panel == null:
		return
	_toast_label.text = message
	_toast_panel.visible = true
	_toast_timer = duration

func _update_debug_panel() -> void:
	if _debug_label == null:
		return
	var fps: int = int(Engine.get_frames_per_second())
	var chunks: int = int(_world.get_chunk_count()) if _world != null and _world.has_method("get_chunk_count") else 0
	var verts: int = int(_world.get_total_vertices()) if _world != null and _world.has_method("get_total_vertices") else 0
	_debug_label.text = "FPS: %d | Chunks: %d | Verts: %d" % [fps, chunks, verts]

func _bind_visual_tuning_controller() -> void:
	var venv := _get_visual_env()
	if _visual_tuning_panel != null:
		if _visual_tuning_panel.has_method("bind_runtime_services"):
			_visual_tuning_panel.bind_runtime_services(venv, _audio_manager, _our_world, _player)
		elif venv != null and _visual_tuning_panel.has_method("bind_controller"):
			_visual_tuning_panel.bind_controller(venv)
	_sync_quality_tier_ui()


func _get_visual_env() -> Node:
	if _world != null and _world.has_method("get_visual_env"):
		return _world.call("get_visual_env")
	var parent := get_parent()
	return parent.get_node_or_null("VisualEnvironmentController") if parent != null else null


func _sync_quality_tier_ui() -> void:
	if _quality_tier_opt == null:
		return
	var venv := _get_visual_env()
	if venv == null or not venv.has_method("get_effective_quality_tier"):
		return
	var tier := str(venv.call("get_effective_quality_tier")).to_lower()
	var idx := ["low", "medium", "high"].find(tier)
	if idx >= 0:
		_quality_tier_opt.selected = idx


func _on_quality_tier_selected(idx: int) -> void:
	var tiers := ["low", "medium", "high"]
	var chosen: String = tiers[clampi(idx, 0, tiers.size() - 1)]
	var venv := _get_visual_env()
	if venv != null and venv.has_method("set_quality_tier"):
		venv.call("set_quality_tier", chosen, true)
		show_toast("已切换画面品质：" + ["流畅", "均衡", "精致"][clampi(idx, 0, 2)], 1.8)


func toggle_visual_tuning() -> void:
	if _visual_lab_open and _visual_tuning_panel != null and _visual_tuning_panel.visible and int(_visual_tuning_panel.call("get_active_tab")) == 1:
		close_all_modals()
		return
	close_all_modals()
	_bind_visual_tuning_controller()
	_visual_lab_open = true
	if _visual_tuning_panel != null:
		if _visual_tuning_panel.has_method("set_active_tab"):
			_visual_tuning_panel.call("set_active_tab", 1)
		_visual_tuning_panel.visible = true
	_emit_blocking_state()


func get_visual_tuning_panel() -> Control:
	return _visual_tuning_panel


func is_debug_visible() -> bool:
	return _debug_visible

func toggle_debug() -> void:
	_debug_visible = not _debug_visible
	if _debug_panel != null:
		_debug_panel.visible = _debug_visible

func open_workbench() -> void:
	close_all_modals()
	_workbench_open = true
	_last_workbench_inv_sig = str(_snapshot_data.get("inventory", []))
	_populate_workbench()
	if _workbench_modal != null:
		_workbench_modal.visible = true
	_emit_blocking_state()

func toggle_workbench() -> void:
	if _workbench_open:
		close_all_modals()
	else:
		open_workbench()

func open_menu() -> void:
	close_all_modals()
	_bind_visual_tuning_controller()
	_menu_open = true
	_sync_audio_settings_ui()
	_sync_quality_tier_ui()
	if _visual_tuning_panel != null:
		if _visual_tuning_panel.has_method("set_active_tab"):
			_visual_tuning_panel.call("set_active_tab", 0)
		_visual_tuning_panel.visible = true
	elif _menu_modal != null:
		_menu_modal.visible = true
	_emit_blocking_state()

func toggle_menu() -> void:
	if _menu_open or _workbench_open or _command_open:
		close_all_modals()
	else:
		open_menu()

func open_command_bar() -> void:
	close_all_modals()
	_command_open = true
	if _command_bar_panel != null:
		_command_bar_panel.visible = true
	if _command_input != null:
		_command_input.grab_focus()
	command_bar_toggled.emit(true)
	_emit_blocking_state()

func open_licenses() -> void:
	close_all_modals()
	_licenses_open = true
	_show_licenses_tab("oss")
	if _licenses_modal != null:
		_licenses_modal.visible = true
	_emit_blocking_state()

func _read_legal_file(candidates: Array[String], fallback: String) -> String:
	for path in candidates:
		if FileAccess.file_exists(path):
			var f := FileAccess.open(path, FileAccess.READ)
			if f != null:
				return f.get_as_text()
	return fallback

func _show_licenses_tab(tab: String) -> void:
	if _licenses_text == null:
		return
	if tab == "ai":
		var ai_text := _read_legal_file(
			["res://licenses/AI_DISCLOSURE.md", "res://../AI_DISCLOSURE.md", "AI_DISCLOSURE.md"],
			"AI Audio Disclosure: 6 cues (ambient_grove, block_break, block_place, combat_hit, interact_chime, player_footstep) generated with Mirli (mirli-ai/soundbox) + audiocpp-stable-audio-3-sfx (Stability AI Community License)."
		)
		var asset_lic := _read_legal_file(
			["res://licenses/LICENSE-ASSETS.md", "res://../assets/LICENSE-ASSETS.md", "assets/LICENSE-ASSETS.md"],
			""
		)
		_licenses_text.text = ai_text if asset_lic.is_empty() else (ai_text + "\n\n---\n\n" + asset_lic)
	else:
		_licenses_text.text = _read_legal_file(
			["res://licenses/THIRD_PARTY_NOTICES.txt", "res://../THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES.txt"],
			"everyones-game uses Godot Engine (MIT), FreeType, ENet, Mbed TLS, gdext (MPL-2.0), and Rust/Go open-source packages. See THIRD_PARTY_NOTICES.txt."
		)

func close_all_modals() -> void:
	var was_cmd := _command_open
	var was_dlg := _dialogue_open
	if _dialogue_open and _active_dialogue_entity_id >= 0:
		_dismissed_dialogue_entity_id = _active_dialogue_entity_id
	_workbench_open = false
	_menu_open = false
	_licenses_open = false
	_dialogue_open = false
	_command_open = false
	_visual_lab_open = false
	if _workbench_modal != null:
		_workbench_modal.visible = false
	if _menu_modal != null:
		_menu_modal.visible = false
	if _licenses_modal != null:
		_licenses_modal.visible = false
	if _dialogue_modal != null:
		_dialogue_modal.visible = false
	if _command_bar_panel != null:
		_command_bar_panel.visible = false
	if _visual_tuning_panel != null:
		if _visual_tuning_panel.has_method("cancel_shortcut_capture"):
			_visual_tuning_panel.call("cancel_shortcut_capture")
		_visual_tuning_panel.visible = false
	if was_cmd:
		command_bar_toggled.emit(false)
	if was_dlg:
		dialogue_focus_changed.emit(false)
	_emit_blocking_state()

func _emit_blocking_state() -> void:
	var blocking := _workbench_open or _menu_open or _licenses_open or _dialogue_open or _command_open or _visual_lab_open
	dialogue_focus_changed.emit(_dialogue_open)
	ui_blocking_changed.emit(blocking)
	if not DisplayServer.get_name().to_lower().contains("headless"):
		var want_capture: bool = (not blocking) and _player != null and _player.has_method("wants_captured_mouse") and bool(_player.wants_captured_mouse())
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED if want_capture else Input.MOUSE_MODE_VISIBLE
