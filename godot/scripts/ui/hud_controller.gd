extends CanvasLayer

## Sunlit Cedar & Terracotta Fieldcraft HUD Controller.
## Zero programmer jargon on default player-facing surfaces; dev telemetry hidden behind F3.

signal command_bar_toggled(is_open: bool)
signal ui_blocking_changed(is_blocking: bool)

var _world: Node = null
var _our_world: Node = null
var _player: Node = null

var _root: Control
var _status_pill: PanelContainer
var _status_label: Label
var _hint_pill: PanelContainer
var _held_item_label: Label
var _hotbar_container: HBoxContainer
var _hotbar_slots: Array[PanelContainer] = []
var _hotbar_icons: Array[TextureRect] = []
var _hotbar_counts: Array[Label] = []
var _crosshair: ColorRect

var _toast_panel: PanelContainer
var _toast_label: Label
var _toast_timer: float = 0.0

var _workbench_modal: PanelContainer
var _recipe_list: VBoxContainer
var _backpack_grid: GridContainer
var _menu_modal: PanelContainer
var _command_bar_panel: PanelContainer
var _command_input: LineEdit
var _debug_panel: PanelContainer
var _debug_label: Label

var _snapshot_data: Dictionary = {}
var _debug_visible: bool = false
var _workbench_open: bool = false
var _menu_open: bool = false
var _command_open: bool = false

func _ready() -> void:
	_world = get_parent().get_node_or_null("WorldController")
	_our_world = get_parent().get_node_or_null("OurWorld")
	_player = get_parent().get_node_or_null("PlayerController")

	_build_ui()

	if _our_world != null:
		if _our_world.has_signal("snapshot_updated"):
			_our_world.snapshot_updated.connect(_on_snapshot_updated)
		if _our_world.has_signal("command_output"):
			_our_world.command_output.connect(_on_command_output)
		if _our_world.has_signal("sim_error"):
			_our_world.sim_error.connect(_on_sim_error)

	_refresh_hotbar()

func _process(delta: float) -> void:
	if _toast_timer > 0.0:
		_toast_timer -= delta
		if _toast_timer <= 0.0 and _toast_panel != null:
			_toast_panel.visible = false

	_update_status_pill()
	_refresh_hotbar()
	if _debug_visible:
		_update_debug_panel()

func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == KEY_F3:
			toggle_debug()
			get_viewport().set_input_as_handled()
		elif event.keycode == KEY_SLASH or event.keycode == KEY_T:
			if not _workbench_open and not _menu_open and not _command_open:
				open_command_bar()
				get_viewport().set_input_as_handled()

func _build_ui() -> void:
	_root = Control.new()
	_root.set_anchors_preset(Control.PRESET_FULL_RECT)
	_root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.theme = UiTheme.build_theme()
	add_child(_root)

	# Center 2px crosshair
	_crosshair = ColorRect.new()
	_crosshair.color = Color(0.97, 0.95, 0.92, 0.85)
	_crosshair.custom_minimum_size = Vector2(4, 4)
	_crosshair.size = Vector2(4, 4)
	_crosshair.set_anchors_preset(Control.PRESET_CENTER)
	_crosshair.offset_left = -2
	_crosshair.offset_top = -2
	_crosshair.offset_right = 2
	_crosshair.offset_bottom = 2
	_crosshair.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(_crosshair)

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

	_status_label = Label.new()
	_status_label.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	_status_label.add_theme_font_size_override("font_size", 13)
	_status_label.text = "%s · 坐标 0, 0, 0" % _resolve_map_display_name()
	status_margin.add_child(_status_label)

	# Bottom-right subtle keycap hint pill
	_hint_pill = PanelContainer.new()
	_hint_pill.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_HUD_PILL, 8))
	_hint_pill.set_anchors_preset(Control.PRESET_BOTTOM_RIGHT)
	_hint_pill.offset_left = -260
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

	var hint_label := Label.new()
	hint_label.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	hint_label.add_theme_font_size_override("font_size", 12)
	hint_label.text = "E 背包与制作  |  V 视角  |  Esc 菜单"
	hint_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	hint_margin.add_child(hint_label)

	# Bottom-center hotbar + held item label
	var hotbar_vbox := VBoxContainer.new()
	hotbar_vbox.set_anchors_preset(Control.PRESET_BOTTOM_WIDE)
	hotbar_vbox.offset_top = -104
	hotbar_vbox.offset_bottom = -16
	hotbar_vbox.alignment = BoxContainer.ALIGNMENT_END
	hotbar_vbox.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_root.add_child(hotbar_vbox)

	_held_item_label = Label.new()
	_held_item_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_held_item_label.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
	_held_item_label.add_theme_font_size_override("font_size", 14)
	hotbar_vbox.add_child(_held_item_label)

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
		var slot := PanelContainer.new()
		slot.custom_minimum_size = Vector2(48, 48)
		slot.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_SLOT, 6))
		_hotbar_container.add_child(slot)

		var overlay := Control.new()
		overlay.set_anchors_preset(Control.PRESET_FULL_RECT)
		slot.add_child(overlay)

		var icon := TextureRect.new()
		icon.set_anchors_preset(Control.PRESET_FULL_RECT)
		icon.offset_left = 6
		icon.offset_top = 6
		icon.offset_right = -6
		icon.offset_bottom = -6
		icon.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		icon.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		overlay.add_child(icon)

		var key_lbl := Label.new()
		key_lbl.text = str(i + 1)
		key_lbl.position = Vector2(4, 2)
		key_lbl.add_theme_font_size_override("font_size", 10)
		key_lbl.add_theme_color_override("font_color", UiTheme.TEXT_MUTED)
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
		overlay.add_child(count_lbl)

		_hotbar_slots.append(slot)
		_hotbar_icons.append(icon)
		_hotbar_counts.append(count_lbl)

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
	_menu_modal.offset_left = -160
	_menu_modal.offset_top = -130
	_menu_modal.offset_right = 160
	_menu_modal.offset_bottom = 130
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
	_status_label.text = "%s · 位置 %d, %d, %d" % [_resolve_map_display_name(), int(round(pos.x)), int(round(pos.y)), int(round(pos.z))]

func _refresh_hotbar() -> void:
	if _player == null:
		return
	var items: Array = _player.hotbar_items
	var selected: int = _player.selected_hotbar_index
	var inv_map: Dictionary = {}
	for entry in _snapshot_data.get("inventory", []):
		if typeof(entry) == TYPE_DICTIONARY:
			inv_map[str(entry.get("item_key", ""))] = int(entry.get("count", 0))

	for i in range(mini(9, _hotbar_slots.size())):
		var is_selected := (i == selected)
		var border_col := UiTheme.ACCENT_TERRACOTTA if is_selected else UiTheme.BORDER_SUBTLE
		var border_w := 2 if is_selected else 1
		_hotbar_slots[i].add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_SLOT, 6, border_col, border_w))

		if i < items.size():
			var item_id: String = str(items[i])
			_hotbar_icons[i].texture = UiCatalog.get_item_texture(item_id)
			var cnt := int(inv_map.get(item_id, 0))
			_hotbar_counts[i].text = str(cnt) if cnt > 0 else ""
			if is_selected:
				_held_item_label.text = UiCatalog.display_name(item_id)
		else:
			_hotbar_icons[i].texture = null
			_hotbar_counts[i].text = ""

func _populate_workbench() -> void:
	for c in _recipe_list.get_children():
		c.queue_free()
	for c in _backpack_grid.get_children():
		c.queue_free()

	var recipes := [
		{"id": "craft_planks", "out": "planks", "desc": "雪松原木 x1 -> 雪松木板 x4"},
		{"id": "craft_camp_beacon", "out": "camp_beacon", "desc": "雪松木板 x2 + 圆石 x2 -> 营地灯塔 x1"},
		{"id": "craft_stone", "out": "stone", "desc": "泥土 x2 -> 圆石 x1"},
	]
	for r in recipes:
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
		name_lbl.text = UiCatalog.recipe_title(r["id"], r["out"])
		name_lbl.add_theme_color_override("font_color", UiTheme.TEXT_DARK)
		info.add_child(name_lbl)

		var desc_lbl := Label.new()
		desc_lbl.text = r["desc"]
		desc_lbl.add_theme_font_size_override("font_size", 12)
		desc_lbl.add_theme_color_override("font_color", UiTheme.TEXT_MUTED)
		info.add_child(desc_lbl)

		var btn := Button.new()
		btn.text = "制作"
		btn.add_theme_stylebox_override("normal", UiTheme.make_button_style(UiTheme.ACCENT_TERRACOTTA))
		btn.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
		var rid: String = r["id"]
		btn.pressed.connect(func(): _on_craft_pressed(rid))
		hbox.add_child(btn)

	var inv_list: Array = _snapshot_data.get("inventory", [])
	for entry in inv_list:
		if typeof(entry) != TYPE_DICTIONARY:
			continue
		var item_id: String = str(entry.get("item_key", ""))
		var cnt := int(entry.get("count", 0))
		if item_id.is_empty() or cnt <= 0:
			continue
		var slot := PanelContainer.new()
		slot.custom_minimum_size = Vector2(56, 56)
		slot.add_theme_stylebox_override("panel", UiTheme.make_panel_style(UiTheme.BG_SLOT, 6))
		_backpack_grid.add_child(slot)

		var icon := TextureRect.new()
		icon.texture = UiCatalog.get_item_texture(str(item_id))
		icon.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
		icon.stretch_mode = TextureRect.STRETCH_KEEP_ASPECT_CENTERED
		slot.add_child(icon)

		var lbl := Label.new()
		lbl.text = str(cnt)
		lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
		lbl.vertical_alignment = VERTICAL_ALIGNMENT_BOTTOM
		lbl.add_theme_color_override("font_color", UiTheme.TEXT_LIGHT)
		slot.add_child(lbl)

func _on_craft_pressed(recipe_id: String) -> void:
	if _our_world != null and _our_world.has_method("send_command_json"):
		_our_world.send_command_json(JSON.stringify({"Craft": {"recipe_id": recipe_id}}))
		show_toast("已制作：" + UiCatalog.recipe_title(recipe_id, recipe_id))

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
		if _workbench_open:
			_populate_workbench()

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

func is_debug_visible() -> bool:
	return _debug_visible

func toggle_debug() -> void:
	_debug_visible = not _debug_visible
	if _debug_panel != null:
		_debug_panel.visible = _debug_visible

func open_workbench() -> void:
	close_all_modals()
	_workbench_open = true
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
	_menu_open = true
	if _menu_modal != null:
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

func is_command_bar_open() -> bool:
	return _command_open

func close_all_modals() -> void:
	var was_cmd := _command_open
	_workbench_open = false
	_menu_open = false
	_command_open = false
	if _workbench_modal != null:
		_workbench_modal.visible = false
	if _menu_modal != null:
		_menu_modal.visible = false
	if _command_bar_panel != null:
		_command_bar_panel.visible = false
	if was_cmd:
		command_bar_toggled.emit(false)
	_emit_blocking_state()

func _emit_blocking_state() -> void:
	var blocking := _workbench_open or _menu_open or _command_open
	ui_blocking_changed.emit(blocking)
	if not DisplayServer.get_name().to_lower().contains("headless"):
		Input.mouse_mode = Input.MOUSE_MODE_VISIBLE if blocking else Input.MOUSE_MODE_CAPTURED
