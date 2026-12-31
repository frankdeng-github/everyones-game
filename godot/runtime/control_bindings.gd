extends RefCounted
class_name ControlBindings

## Shared runtime keybinding registry and persistence for player camera shortcuts.
## Self-contained inside godot/runtime/ so both OurWorld.tscn and exported main_runtime.tscn share it.

const ACTION_TOGGLE_CAMERA: String = "toggle_camera"
const DEFAULT_TOGGLE_CAMERA_KEY: int = KEY_V
const SETTINGS_PATH: String = "user://control_bindings.json"

const BLOCKED_KEYS: Array[int] = [
	KEY_NONE,
	KEY_ESCAPE,
	KEY_SHIFT,
	KEY_CTRL,
	KEY_ALT,
	KEY_META,
	KEY_CAPSLOCK,
	KEY_NUMLOCK,
	KEY_SCROLLLOCK,
	KEY_ENTER,
	KEY_KP_ENTER,
	KEY_BACKSPACE,
]

static var _loaded_default: bool = false


static func is_bindable_keycode(keycode: int) -> bool:
	if keycode <= 0:
		return false
	return not BLOCKED_KEYS.has(keycode)


static func ensure_default_action() -> void:
	if not InputMap.has_action(ACTION_TOGGLE_CAMERA):
		InputMap.add_action(ACTION_TOGGLE_CAMERA)
	if InputMap.action_get_events(ACTION_TOGGLE_CAMERA).is_empty():
		_apply_action_keycode(DEFAULT_TOGGLE_CAMERA_KEY)


static func _apply_action_keycode(keycode: int) -> void:
	if not InputMap.has_action(ACTION_TOGGLE_CAMERA):
		InputMap.add_action(ACTION_TOGGLE_CAMERA)
	InputMap.action_erase_events(ACTION_TOGGLE_CAMERA)
	var ev := InputEventKey.new()
	ev.physical_keycode = keycode as Key
	InputMap.action_add_event(ACTION_TOGGLE_CAMERA, ev)


static func get_toggle_camera_keycode() -> int:
	ensure_default_action()
	for ev in InputMap.action_get_events(ACTION_TOGGLE_CAMERA):
		if ev is InputEventKey:
			var ke := ev as InputEventKey
			if ke.physical_keycode != KEY_NONE:
				return int(ke.physical_keycode)
			if ke.keycode != KEY_NONE:
				return int(ke.keycode)
	return DEFAULT_TOGGLE_CAMERA_KEY


static func format_keycode(keycode: int) -> String:
	if keycode == KEY_QUOTELEFT:
		return "`"
	var label := OS.get_keycode_string(keycode as Key).strip_edges()
	return label if not label.is_empty() else "V"


static func get_toggle_camera_key_label() -> String:
	return format_keycode(get_toggle_camera_keycode())


static func set_toggle_camera_keycode(keycode: int, persist: bool = true, path: String = SETTINGS_PATH) -> bool:
	if not is_bindable_keycode(keycode):
		return false
	_apply_action_keycode(keycode)
	_loaded_default = true
	if persist:
		save_bindings(keycode, path)
	return true


static func reset_toggle_camera_keycode(persist: bool = true, path: String = SETTINGS_PATH) -> int:
	_apply_action_keycode(DEFAULT_TOGGLE_CAMERA_KEY)
	_loaded_default = true
	if persist:
		save_bindings(DEFAULT_TOGGLE_CAMERA_KEY, path)
	return DEFAULT_TOGGLE_CAMERA_KEY


static func load_bindings(path: String = SETTINGS_PATH, force: bool = false) -> int:
	ensure_default_action()
	var using_default_path := (path == SETTINGS_PATH)
	if using_default_path and DisplayServer.get_name().to_lower().contains("headless"):
		return get_toggle_camera_keycode()
	if using_default_path and _loaded_default and not force:
		return get_toggle_camera_keycode()
	if using_default_path:
		_loaded_default = true
	if not FileAccess.file_exists(path):
		return get_toggle_camera_keycode()
	var f := FileAccess.open(path, FileAccess.READ)
	if f == null:
		return get_toggle_camera_keycode()
	var parsed = JSON.parse_string(f.get_as_text())
	f.close()
	if typeof(parsed) != TYPE_DICTIONARY:
		return get_toggle_camera_keycode()
	var kc := int((parsed as Dictionary).get("toggle_camera_keycode", DEFAULT_TOGGLE_CAMERA_KEY))
	if is_bindable_keycode(kc):
		_apply_action_keycode(kc)
	return get_toggle_camera_keycode()


static func save_bindings(keycode: int = -1, path: String = SETTINGS_PATH) -> bool:
	var target_kc := keycode if keycode > 0 else get_toggle_camera_keycode()
	if not is_bindable_keycode(target_kc):
		return false
	if path == SETTINGS_PATH and DisplayServer.get_name().to_lower().contains("headless"):
		return true
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f == null:
		return false
	f.store_string(JSON.stringify({
		"toggle_camera_keycode": target_kc,
		"toggle_camera_label": format_keycode(target_kc),
	}, "  "))
	f.close()
	return true


static func event_keycode(event: InputEventKey) -> int:
	if event == null:
		return KEY_NONE
	if event.physical_keycode != KEY_NONE:
		return int(event.physical_keycode)
	return int(event.keycode)


static func is_toggle_camera_pressed(event: InputEvent) -> bool:
	if event == null or event.is_echo():
		return false
	ensure_default_action()
	if event.is_action_pressed(ACTION_TOGGLE_CAMERA, false, true):
		return true
	if event is InputEventKey and event.pressed:
		var ke := event as InputEventKey
		if ke.alt_pressed or ke.ctrl_pressed or ke.meta_pressed or ke.shift_pressed:
			return false
		var bound := get_toggle_camera_keycode()
		if bound != KEY_NONE and (int(ke.physical_keycode) == bound or (ke.physical_keycode == KEY_NONE and int(ke.keycode) == bound)):
			return true
	return false
