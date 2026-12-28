extends CanvasLayer
class_name HudController

var _telemetry_label: Label
var _status_label: Label
var _status_timer: float = 0.0
var _camera_badge: Label
var _stockpile_label: Label
var _crosshair: Label
var _hotbar_container: HBoxContainer
var _hotbar_labels: Array[Label] = []
var _craft_panel: PanelContainer
var _craft_list: VBoxContainer
var _selected_slot: int = 0
var _world_node: Node

const RECIPES: Array[Dictionary] = [
	{"key": "craft_planks", "label": "Oak Planks (1 oak_log -> 4 planks)"},
	{"key": "craft_camp_beacon", "label": "Camp Beacon (4 planks + 1 coal)"},
	{"key": "craft_stone", "label": "Smooth Stone (2 cobblestone + 1 coal)"}
]

func _ready() -> void:
	_world_node = get_node_or_null("../PixelRealmWorld")
	_build_ui()
	_connect_signals()
	call_deferred("_sync_initial_snapshot")

func _build_ui() -> void:
	# Top-left telemetry overlay
	_telemetry_label = Label.new()
	_telemetry_label.position = Vector2(12, 10)
	_telemetry_label.text = "FPS: 0 | Chunks: 0 | Tick: 0"
	add_child(_telemetry_label)

	_status_label = Label.new()
	_status_label.position = Vector2(12, 34)
	_status_label.text = ""
	add_child(_status_label)

	# Top-right camera mode badge + stockpile
	_camera_badge = Label.new()
	_camera_badge.anchor_left = 1.0
	_camera_badge.anchor_right = 1.0
	_camera_badge.offset_left = -220
	_camera_badge.offset_top = 10
	_camera_badge.offset_right = -12
	_camera_badge.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	_camera_badge.text = "CAM: 3P (38 deg) [V]"
	add_child(_camera_badge)

	_stockpile_label = Label.new()
	_stockpile_label.anchor_left = 1.0
	_stockpile_label.anchor_right = 1.0
	_stockpile_label.offset_left = -260
	_stockpile_label.offset_top = 34
	_stockpile_label.offset_right = -12
	_stockpile_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	_stockpile_label.text = "Camp Stockpile: 0"
	add_child(_stockpile_label)

	# Center crosshair
	_crosshair = Label.new()
	_crosshair.anchor_left = 0.5
	_crosshair.anchor_top = 0.5
	_crosshair.anchor_right = 0.5
	_crosshair.anchor_bottom = 0.5
	_crosshair.offset_left = -8
	_crosshair.offset_top = -12
	_crosshair.offset_right = 8
	_crosshair.offset_bottom = 12
	_crosshair.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_crosshair.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	_crosshair.text = "+"
	add_child(_crosshair)

	# Bottom 9-slot hotbar
	_hotbar_container = HBoxContainer.new()
	_hotbar_container.anchor_left = 0.5
	_hotbar_container.anchor_top = 1.0
	_hotbar_container.anchor_right = 0.5
	_hotbar_container.anchor_bottom = 1.0
	_hotbar_container.offset_left = -340
	_hotbar_container.offset_top = -56
	_hotbar_container.offset_right = 340
	_hotbar_container.offset_bottom = -12
	_hotbar_container.alignment = BoxContainer.ALIGNMENT_CENTER
	add_child(_hotbar_container)

	for i in range(9):
		var slot := PanelContainer.new()
		slot.custom_minimum_size = Vector2(72, 48)
		var lbl := Label.new()
		lbl.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
		lbl.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
		lbl.text = "[%d]" % (i + 1)
		slot.add_child(lbl)
		_hotbar_container.add_child(slot)
		_hotbar_labels.append(lbl)
	_refresh_hotbar_highlight()

	# Craft panel (toggled by C)
	_craft_panel = PanelContainer.new()
	_craft_panel.anchor_left = 0.5
	_craft_panel.anchor_top = 0.5
	_craft_panel.anchor_right = 0.5
	_craft_panel.anchor_bottom = 0.5
	_craft_panel.offset_left = -180
	_craft_panel.offset_top = -110
	_craft_panel.offset_right = 180
	_craft_panel.offset_bottom = 110
	_craft_panel.visible = false
	add_child(_craft_panel)

	_craft_list = VBoxContainer.new()
	_craft_panel.add_child(_craft_list)
	var title := Label.new()
	title.text = "Crafting [C to close]"
	_craft_list.add_child(title)
	for r in RECIPES:
		var btn := Button.new()
		btn.text = r["label"]
		var recipe_key: String = r["key"]
		btn.pressed.connect(func(): _on_craft_pressed(recipe_key))
		_craft_list.add_child(btn)

func _connect_signals() -> void:
	var wc := get_node_or_null("../WorldController")
	if wc != null and wc.has_signal("telemetry_updated"):
		wc.connect("telemetry_updated", Callable(self, "_on_telemetry_updated"))
	var player := get_node_or_null("../PlayerRig")
	if player != null:
		if player.has_signal("camera_mode_changed"):
			player.connect("camera_mode_changed", Callable(self, "_on_camera_mode_changed"))
		if player.has_signal("hotbar_selected"):
			player.connect("hotbar_selected", Callable(self, "_on_hotbar_selected"))
		if player.has_signal("craft_toggled"):
			player.connect("craft_toggled", Callable(self, "_on_craft_toggled"))
		if player.has_signal("world_saved"):
			player.connect("world_saved", Callable(self, "_on_world_saved"))
	if _world_node != null and _world_node.has_signal("snapshot_updated"):
		_world_node.connect("snapshot_updated", Callable(self, "_on_snapshot_updated"))

func _sync_initial_snapshot() -> void:
	if _world_node != null and _world_node.has_method("get_snapshot_json"):
		_on_snapshot_updated(_world_node.get_snapshot_json())

func _on_world_saved() -> void:
	if _status_label != null:
		_status_label.text = "World saved (F5)"
		_status_timer = 2.5

func _process(delta: float) -> void:
	if _status_timer > 0.0:
		_status_timer = max(0.0, _status_timer - delta)
		if _status_timer == 0.0 and _status_label != null:
			_status_label.text = ""

func _on_telemetry_updated(chunk_count: int, _vertex_count: int, tick_count: int) -> void:
	if _telemetry_label != null:
		_telemetry_label.text = "FPS: %d | Chunks: %d | Tick: %d" % [Engine.get_frames_per_second(), chunk_count, tick_count]

func _on_camera_mode_changed(is_first_person: bool) -> void:
	if _camera_badge != null:
		_camera_badge.text = "CAM: 1P [V]" if is_first_person else "CAM: 3P (38 deg) [V]"

func _on_hotbar_selected(slot_index: int) -> void:
	_selected_slot = clamp(slot_index, 0, 8)
	_refresh_hotbar_highlight()

func _refresh_hotbar_highlight() -> void:
	for i in range(_hotbar_labels.size()):
		if i == _selected_slot:
			_hotbar_labels[i].modulate = Color(1.0, 0.9, 0.3, 1.0)
		else:
			_hotbar_labels[i].modulate = Color(0.85, 0.85, 0.85, 1.0)

func _on_craft_toggled() -> void:
	if _craft_panel != null:
		_craft_panel.visible = not _craft_panel.visible
		if _craft_panel.visible:
			Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
		else:
			Input.mouse_mode = Input.MOUSE_MODE_CAPTURED

func _on_craft_pressed(recipe_key: String) -> void:
	if _world_node != null and _world_node.has_method("send_command_json"):
		_world_node.send_command_json(JSON.stringify({"type": "craft", "recipe_key": recipe_key}))

func _on_snapshot_updated(snapshot_json: String) -> void:
	var parsed = JSON.parse_string(snapshot_json)
	if typeof(parsed) != TYPE_DICTIONARY:
		return
	var slots: Array = []
	if parsed.has("hotbar") and typeof(parsed["hotbar"]) == TYPE_ARRAY:
		slots = parsed["hotbar"]
	elif parsed.has("inventory") and typeof(parsed["inventory"]) == TYPE_ARRAY:
		slots = parsed["inventory"]

	for i in range(9):
		var placed := false
		if i < slots.size() and typeof(slots[i]) == TYPE_DICTIONARY:
			var raw_key = slots[i].get("item_key", null)
			var c := int(slots[i].get("count", 0))
			if typeof(raw_key) == TYPE_STRING and not raw_key.is_empty() and c > 0:
				_hotbar_labels[i].text = "%s\nx%d" % [raw_key.substr(0, 7), c]
				placed = true
		if not placed:
			_hotbar_labels[i].text = "[%d]" % (i + 1)

	if parsed.has("camp_stockpile") and typeof(parsed["camp_stockpile"]) == TYPE_ARRAY:
		var parts: PackedStringArray = PackedStringArray()
		for s in parsed["camp_stockpile"]:
			if typeof(s) == TYPE_DICTIONARY:
				var k := str(s.get("item_key", ""))
				var c := int(s.get("count", 0))
				if not k.is_empty() and c > 0:
					parts.append("%s x%d" % [k, c])
		_stockpile_label.text = "Camp Stockpile: 0" if parts.is_empty() else "Camp Stockpile: " + ", ".join(parts)
