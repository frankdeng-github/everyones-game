extends CanvasLayer
class_name RuntimeHudAndMenus

signal ui_blocking_changed(is_blocking: bool)

const VisualTuningPanelScript = preload("res://runtime/visual_tuning_panel.gd")
const ControlBindings = preload("res://runtime/control_bindings.gd")

@export var world_bridge_path: NodePath = NodePath("../VoxelWorldBridge")

var _hp_label: Label
var _hotbar_container: HBoxContainer
var _hotbar_slots: Array[PanelContainer] = []
var _toast_label: Label
var _toast_timer: float = 0.0
var _container_panel: PanelContainer
var _container_grid: GridContainer
var _licenses_panel: PanelContainer
var _licenses_text: TextEdit
var _visual_tuning_panel: PanelContainer
var _audio_btn: Button
var _camera_btn: Button
var _crosshair: Control
var _player: Node = null
var _camera_mode_initialized: bool = false
var _selected_slot: int = 0
var _underwater_overlay: ColorRect
var _underwater_target_alpha: float = 0.0

func _ready() -> void:
	_build_ui()
	var world_bridge := get_node_or_null(world_bridge_path)
	if world_bridge != null:
		if world_bridge.has_signal("snapshot_updated"):
			world_bridge.connect("snapshot_updated", Callable(self, "_on_snapshot_updated"))
		if world_bridge.has_signal("ui_event"):
			world_bridge.connect("ui_event", Callable(self, "_on_ui_event"))
	_player = get_node_or_null("../RuntimePlayerController")
	if _player != null:
		if _player.has_signal("hotbar_selected"):
			_player.connect("hotbar_selected", Callable(self, "set_selected_slot"))
		if _player.has_signal("underwater_changed"):
			_player.connect("underwater_changed", Callable(self, "_on_underwater_changed"))
		if _player.has_signal("camera_mode_changed"):
			_player.connect("camera_mode_changed", Callable(self, "_on_camera_mode_changed"))
		_on_camera_mode_changed(bool(_player.get("is_first_person")))
	else:
		_refresh_camera_ui(false)

func _build_ui() -> void:
	var root := Control.new()
	root.set_anchors_preset(Control.PRESET_FULL_RECT)
	root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	add_child(root)

	_underwater_overlay = ColorRect.new()
	_underwater_overlay.name = "UnderwaterOverlay"
	_underwater_overlay.set_anchors_preset(Control.PRESET_FULL_RECT)
	_underwater_overlay.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_underwater_overlay.color = Color(0.08, 0.34, 0.44, 0.0)
	_underwater_overlay.visible = false
	root.add_child(_underwater_overlay)

	_crosshair = Control.new()
	_crosshair.name = "Crosshair"
	_crosshair.set_anchors_preset(Control.PRESET_CENTER)
	_crosshair.offset_left = -10
	_crosshair.offset_top = -10
	_crosshair.offset_right = 10
	_crosshair.offset_bottom = 10
	_crosshair.mouse_filter = Control.MOUSE_FILTER_IGNORE
	_crosshair.visible = false
	root.add_child(_crosshair)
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

	_hp_label = Label.new()
	_hp_label.text = "HP: 20 / 20"
	_hp_label.position = Vector2(20, 20)
	root.add_child(_hp_label)

	_toast_label = Label.new()
	_toast_label.visible = false
	_toast_label.set_anchors_preset(Control.PRESET_TOP_WIDE)
	_toast_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_toast_label.position = Vector2(0, 24)
	root.add_child(_toast_label)

	_hotbar_container = HBoxContainer.new()
	_hotbar_container.set_anchors_preset(Control.PRESET_BOTTOM_WIDE)
	_hotbar_container.alignment = BoxContainer.ALIGNMENT_CENTER
	_hotbar_container.offset_top = -68
	_hotbar_container.offset_bottom = -16
	root.add_child(_hotbar_container)

	for i in range(9):
		var slot_idx := i
		var slot := PanelContainer.new()
		slot.custom_minimum_size = Vector2(48, 48)
		slot.mouse_filter = Control.MOUSE_FILTER_STOP
		slot.gui_input.connect(func(ev: InputEvent):
			if ev is InputEventMouseButton and ev.pressed and ev.button_index == MOUSE_BUTTON_LEFT:
				var p := get_node_or_null("../RuntimePlayerController")
				if p != null and p.has_method("select_hotbar_slot"):
					p.select_hotbar_slot(slot_idx)
				else:
					set_selected_slot(slot_idx)
				slot.accept_event()
		)
		var lbl := Label.new()
		lbl.name = "SlotLabel"
		lbl.text = str(i + 1)
		lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
		lbl.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
		lbl.mouse_filter = Control.MOUSE_FILTER_IGNORE
		slot.add_child(lbl)
		_hotbar_container.add_child(slot)
		_hotbar_slots.append(slot)

	_container_panel = PanelContainer.new()
	_container_panel.visible = false
	_container_panel.set_anchors_preset(Control.PRESET_CENTER)
	_container_panel.custom_minimum_size = Vector2(260, 180)
	root.add_child(_container_panel)

	_container_grid = GridContainer.new()
	_container_grid.columns = 4
	_container_panel.add_child(_container_grid)

	_camera_btn = Button.new()
	_camera_btn.name = "CameraModeButton"
	_camera_btn.focus_mode = Control.FOCUS_NONE
	_camera_btn.text = "视角: 第三人称 [%s]" % ControlBindings.get_toggle_camera_key_label()
	_camera_btn.tooltip_text = "点击或按快捷键切换第三人称 / 第一人称视角"
	_camera_btn.set_anchors_preset(Control.PRESET_TOP_RIGHT)
	_camera_btn.offset_left = -454
	_camera_btn.offset_top = 16
	_camera_btn.offset_right = -264
	_camera_btn.offset_bottom = 48
	_camera_btn.pressed.connect(_on_camera_toggle_requested)
	root.add_child(_camera_btn)

	_audio_btn = Button.new()
	_audio_btn.text = "声音: 开"
	_audio_btn.set_anchors_preset(Control.PRESET_TOP_RIGHT)
	_audio_btn.offset_left = -256
	_audio_btn.offset_top = 16
	_audio_btn.offset_right = -160
	_audio_btn.offset_bottom = 48
	_audio_btn.pressed.connect(_toggle_runtime_mute)
	root.add_child(_audio_btn)

	var licenses_btn := Button.new()
	licenses_btn.text = "开源许可 / 声明"
	licenses_btn.set_anchors_preset(Control.PRESET_TOP_RIGHT)
	licenses_btn.offset_left = -152
	licenses_btn.offset_top = 16
	licenses_btn.offset_right = -16
	licenses_btn.offset_bottom = 48
	licenses_btn.pressed.connect(open_licenses_modal)
	root.add_child(licenses_btn)

	_licenses_panel = PanelContainer.new()
	_licenses_panel.visible = false
	_licenses_panel.set_anchors_preset(Control.PRESET_CENTER)
	_licenses_panel.offset_left = -360
	_licenses_panel.offset_top = -220
	_licenses_panel.offset_right = 360
	_licenses_panel.offset_bottom = 220
	root.add_child(_licenses_panel)

	var lic_vbox := VBoxContainer.new()
	lic_vbox.add_theme_constant_override("separation", 8)
	_licenses_panel.add_child(lic_vbox)

	var lic_hdr := HBoxContainer.new()
	lic_hdr.add_theme_constant_override("separation", 8)
	lic_vbox.add_child(lic_hdr)

	var lic_title := Label.new()
	lic_title.text = "开源许可与素材声明"
	lic_title.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	lic_hdr.add_child(lic_title)

	var tab_oss := Button.new()
	tab_oss.text = "开源许可"
	tab_oss.pressed.connect(func(): _show_licenses_tab("oss"))
	lic_hdr.add_child(tab_oss)

	var tab_ai := Button.new()
	tab_ai.text = "AI 音效与素材声明"
	tab_ai.pressed.connect(func(): _show_licenses_tab("ai"))
	lic_hdr.add_child(tab_ai)

	var lic_close := Button.new()
	lic_close.text = "关闭 (Esc)"
	lic_close.pressed.connect(close_licenses_modal)
	lic_hdr.add_child(lic_close)

	_licenses_text = TextEdit.new()
	_licenses_text.editable = false
	_licenses_text.wrap_mode = TextEdit.LINE_WRAPPING_BOUNDARY
	_licenses_text.size_flags_vertical = Control.SIZE_EXPAND_FILL
	lic_vbox.add_child(_licenses_text)

	_visual_tuning_panel = VisualTuningPanelScript.new()
	_visual_tuning_panel.name = "VisualTuningPanel"
	_visual_tuning_panel.configure_mode(true, true, true)
	_visual_tuning_panel.visible = false
	_visual_tuning_panel.panel_closed.connect(func() -> void:
		_emit_blocking_state()
	)
	_visual_tuning_panel.resume_requested.connect(func() -> void:
		_close_all_modals()
	)
	_visual_tuning_panel.open_licenses_requested.connect(open_licenses_modal)
	_visual_tuning_panel.camera_toggle_requested.connect(_on_camera_toggle_requested)
	_visual_tuning_panel.camera_shortcut_changed.connect(_on_camera_shortcut_changed)
	_visual_tuning_panel.profile_saved.connect(func(_p: String) -> void:
		show_toast("画面预设已保存")
	)
	root.add_child(_visual_tuning_panel)
	call_deferred("_bind_visual_tuning")

func _bind_visual_tuning() -> void:
	var parent := get_parent()
	if parent == null or _visual_tuning_panel == null:
		return
	var renderer := parent.get_node_or_null("RuntimeWorldRenderer")
	var venv: Node = renderer.call("get_visual_env") if (renderer != null and renderer.has_method("get_visual_env")) else parent.get_node_or_null("VisualEnvironmentController")
	var audio_mgr := parent.get_node_or_null("AudioManager")
	var world_bridge := get_node_or_null(world_bridge_path)
	if _visual_tuning_panel.has_method("bind_runtime_services"):
		_visual_tuning_panel.call("bind_runtime_services", venv, audio_mgr, world_bridge, _player)
	elif venv != null and _visual_tuning_panel.has_method("bind_controller"):
		_visual_tuning_panel.bind_controller(venv)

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
	if _camera_btn != null:
		_camera_btn.text = "视角: %s [%s]" % ["第一人称" if first_person else "第三人称", ControlBindings.get_toggle_camera_key_label()]

func _on_camera_toggle_requested() -> void:
	if _player != null and _player.has_method("toggle_camera_mode"):
		_player.call("toggle_camera_mode")

func _on_camera_shortcut_changed(key_label: String) -> void:
	var is_fp := bool(_player.get("is_first_person")) if _player != null else false
	_refresh_camera_ui(is_fp)
	show_toast("视角切换快捷键已设为：%s" % key_label, 1.8)

func _close_all_modals() -> void:
	if _visual_tuning_panel != null:
		if _visual_tuning_panel.has_method("cancel_shortcut_capture"):
			_visual_tuning_panel.call("cancel_shortcut_capture")
		_visual_tuning_panel.visible = false
	if _licenses_panel != null:
		_licenses_panel.visible = false
	if _container_panel != null:
		_container_panel.visible = false
	_emit_blocking_state()

func _emit_blocking_state() -> void:
	var blocking := (_visual_tuning_panel != null and _visual_tuning_panel.visible) or (_licenses_panel != null and _licenses_panel.visible) or (_container_panel != null and _container_panel.visible)
	ui_blocking_changed.emit(blocking)
	if not DisplayServer.get_name().to_lower().contains("headless"):
		var want_capture := (not blocking) and _player != null and _player.has_method("wants_captured_mouse") and bool(_player.call("wants_captured_mouse"))
		Input.mouse_mode = Input.MOUSE_MODE_CAPTURED if want_capture else Input.MOUSE_MODE_VISIBLE

func open_game_menu() -> void:
	if _visual_tuning_panel == null:
		return
	_bind_visual_tuning()
	if _licenses_panel != null:
		_licenses_panel.visible = false
	if _visual_tuning_panel.has_method("set_active_tab"):
		_visual_tuning_panel.call("set_active_tab", 0)
	_visual_tuning_panel.visible = true
	_emit_blocking_state()

func toggle_visual_tuning() -> void:
	if _visual_tuning_panel == null:
		return
	if _visual_tuning_panel.visible and _visual_tuning_panel.has_method("get_active_tab") and int(_visual_tuning_panel.call("get_active_tab")) == 1:
		_close_all_modals()
		return
	_bind_visual_tuning()
	if _licenses_panel != null:
		_licenses_panel.visible = false
	if _visual_tuning_panel.has_method("set_active_tab"):
		_visual_tuning_panel.call("set_active_tab", 1)
	_visual_tuning_panel.visible = true
	_emit_blocking_state()

func get_visual_tuning_panel() -> Control:
	return _visual_tuning_panel

func _unhandled_input(event: InputEvent) -> void:
	if _visual_tuning_panel != null and _visual_tuning_panel.has_method("is_capturing_shortcut") and bool(_visual_tuning_panel.call("is_capturing_shortcut")):
		return
	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == KEY_F4:
			toggle_visual_tuning()
			get_viewport().set_input_as_handled()
			return
		if event.keycode == KEY_ESCAPE:
			if (_visual_tuning_panel != null and _visual_tuning_panel.visible) or (_licenses_panel != null and _licenses_panel.visible) or (_container_panel != null and _container_panel.visible):
				_close_all_modals()
			else:
				open_game_menu()
			get_viewport().set_input_as_handled()

func _on_underwater_changed(is_underwater: bool) -> void:
	_underwater_target_alpha = 0.30 if is_underwater else 0.0

func _process(delta: float) -> void:
	if _underwater_overlay != null:
		var cur_a := _underwater_overlay.color.a
		if absf(cur_a - _underwater_target_alpha) > 0.002:
			var next_a := move_toward(cur_a, _underwater_target_alpha, delta * 2.4)
			_underwater_overlay.color.a = next_a
			_underwater_overlay.visible = next_a > 0.004
		elif _underwater_target_alpha <= 0.001 and _underwater_overlay.visible:
			_underwater_overlay.color.a = 0.0
			_underwater_overlay.visible = false
	if _toast_timer > 0.0:
		_toast_timer -= delta
		if _toast_timer <= 0.0 and _toast_label != null:
			_toast_label.visible = false

func set_selected_slot(idx: int) -> void:
	_selected_slot = clamp(idx, 0, _hotbar_slots.size() - 1)
	for i in range(_hotbar_slots.size()):
		_hotbar_slots[i].modulate = Color(1.2, 1.2, 0.7) if i == _selected_slot else Color(1, 1, 1)

func show_toast(msg: String, duration: float = 2.5) -> void:
	if _toast_label == null:
		return
	_toast_label.text = msg
	_toast_label.visible = true
	_toast_timer = duration

func open_container_grid(items: Array) -> void:
	if _container_panel == null or _container_grid == null:
		return
	for c in _container_grid.get_children():
		c.queue_free()
	for entry in items:
		var lbl := Label.new()
		lbl.text = str(entry)
		lbl.custom_minimum_size = Vector2(56, 36)
		_container_grid.add_child(lbl)
	_container_panel.visible = true
	_emit_blocking_state()

func open_container_from_schema(container_json: String) -> bool:
	if _container_panel == null or _container_grid == null:
		return false
	var parsed: Variant = JSON.parse_string(container_json)
	if typeof(parsed) != TYPE_DICTIONARY:
		return false
	var data: Dictionary = parsed
	var cols: int = max(1, int(data.get("cols", 3)))
	var rows: int = max(1, int(data.get("rows", 1)))
	for c in _container_grid.get_children():
		_container_grid.remove_child(c)
		c.queue_free()
	_container_grid.columns = cols

	var slots_val: Variant = data.get("slots", [])
	var slots_arr: Array = slots_val if typeof(slots_val) == TYPE_ARRAY else []
	var total_slots: int = slots_arr.size() if not slots_arr.is_empty() else (cols * rows)
	for i in range(total_slots):
		var slot_panel := PanelContainer.new()
		slot_panel.custom_minimum_size = Vector2(64, 48)
		var lbl := Label.new()
		lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
		lbl.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
		if i < slots_arr.size() and typeof(slots_arr[i]) == TYPE_DICTIONARY:
			var slot_dict: Dictionary = slots_arr[i]
			var item_id: String = str(slot_dict.get("item_id", ""))
			var count: int = int(slot_dict.get("count", 0))
			var slot_label: String = str(slot_dict.get("label", "Slot %d" % i))
			lbl.text = "%s x%d" % [item_id, count] if not item_id.is_empty() and count > 0 else slot_label
		else:
			lbl.text = "Slot %d" % i
		slot_panel.add_child(lbl)
		_container_grid.add_child(slot_panel)

	_container_panel.visible = true
	_emit_blocking_state()
	return true


func close_container_grid() -> void:
	if _container_panel != null:
		_container_panel.visible = false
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
		_licenses_text.text = _read_legal_file(
			["res://licenses/AI_DISCLOSURE.md", "res://../AI_DISCLOSURE.md", "AI_DISCLOSURE.md"],
			"AI Audio Disclosure: 6 cues generated with Mirli (mirli-ai/soundbox) + audiocpp-stable-audio-3-sfx (Stability AI Community License)."
		)
	else:
		_licenses_text.text = _read_legal_file(
			["res://licenses/THIRD_PARTY_NOTICES.txt", "res://../THIRD_PARTY_NOTICES.txt", "THIRD_PARTY_NOTICES.txt"],
			"everyones-game uses Godot Engine (MIT), FreeType, ENet, Mbed TLS, gdext (MPL-2.0), and Rust/Go open-source packages."
		)


func _toggle_runtime_mute() -> void:
	var am := get_node_or_null("../AudioManager")
	if am == null or not am.has_method("set_muted") or not am.has_method("is_muted"):
		return
	var next_muted: bool = not bool(am.is_muted())
	am.set_muted(next_muted)
	if _audio_btn != null:
		_audio_btn.text = "声音: 静音" if next_muted else "声音: 开"

func open_licenses_modal() -> void:
	_show_licenses_tab("oss")
	if _visual_tuning_panel != null:
		if _visual_tuning_panel.has_method("cancel_shortcut_capture"):
			_visual_tuning_panel.call("cancel_shortcut_capture")
		_visual_tuning_panel.visible = false
	if _licenses_panel != null:
		_licenses_panel.visible = true
	_emit_blocking_state()


func close_licenses_modal() -> void:
	if _licenses_panel != null:
		_licenses_panel.visible = false
	_emit_blocking_state()


func get_licenses_text() -> String:
	return _licenses_text.text if _licenses_text != null else ""


func _on_ui_event(event_json: String) -> void:
	var parsed: Variant = JSON.parse_string(event_json)
	if typeof(parsed) != TYPE_DICTIONARY:
		return
	var ev: Dictionary = parsed
	var ev_type: String = str(ev.get("type", ""))
	if ev_type == "toast":
		show_toast(str(ev.get("message", "")))
	elif ev_type == "open_container":
		if ev.has("container_json"):
			open_container_from_schema(str(ev["container_json"]))
		elif ev.has("container") and typeof(ev["container"]) == TYPE_DICTIONARY:
			open_container_from_schema(JSON.stringify(ev["container"]))
		else:
			open_container_from_schema(event_json)

func _on_snapshot_updated(snapshot_json: String) -> void:
	var parsed = JSON.parse_string(snapshot_json)
	if typeof(parsed) != TYPE_DICTIONARY:
		return
	if parsed.has("player_hp") and parsed.has("player_max_hp"):
		var gm := str(parsed.get("game_mode", "survival"))
		if gm == "creative":
			_hp_label.text = "✦ 创造模式 · 双击空格飞行"
		else:
			var hp_i := int(round(float(parsed["player_hp"])))
			var max_i := int(round(float(parsed["player_max_hp"])))
			var hunger_i := int(parsed.get("player_hunger", 20))
			var air_i := int(parsed.get("player_air_ticks", 300))
			var max_air := maxi(1, int(parsed.get("player_max_air_ticks", 300)))
			var line := "♥ %d / %d  |  饱食 %d / 20" % [hp_i, max_i, hunger_i]
			if air_i < max_air:
				line += "  |  氧气 %d%%" % int(round(float(air_i) / float(max_air) * 100.0))
			_hp_label.text = line
	if parsed.has("hotbar") and typeof(parsed["hotbar"]) == TYPE_ARRAY:
		var hb: Array = parsed["hotbar"]
		for i in range(min(hb.size(), _hotbar_slots.size())):
			var lbl := _hotbar_slots[i].get_node_or_null("SlotLabel") as Label
			if lbl != null:
				lbl.text = str(hb[i]) if not str(hb[i]).is_empty() else str(i + 1)
