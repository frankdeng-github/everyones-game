class_name StudioExportDialog
extends AcceptDialog

signal export_completed(ok: bool, response: Variant)

const MODES: Array[String] = ["game_data", "pck"]
const PLATFORMS: Array[String] = ["linux-x86_64", "windows-x86_64", "macos-universal"]

var _ctx: Node = null
var _api: Node = null

var _mode_option: OptionButton = null
var _platform_option: OptionButton = null
var _output_dir_input: LineEdit = null
var _smoke_test_checkbox: CheckBox = null
var _status_label: Label = null


func _init() -> void:
	title = "Export Game"
	ok_button_text = "Export"
	min_size = Vector2i(460, 280)
	_build_ui()


func _build_ui() -> void:
	var root := VBoxContainer.new()
	root.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	root.size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_child(root)

	var grid := GridContainer.new()
	grid.columns = 2
	grid.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	root.add_child(grid)

	var mode_lbl := Label.new()
	mode_lbl.text = "Export Mode"
	grid.add_child(mode_lbl)

	_mode_option = OptionButton.new()
	_mode_option.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	for m in MODES:
		_mode_option.add_item(m)
	_mode_option.selected = 0
	grid.add_child(_mode_option)

	var plat_lbl := Label.new()
	plat_lbl.text = "Target Platform"
	grid.add_child(plat_lbl)

	_platform_option = OptionButton.new()
	_platform_option.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	for p in PLATFORMS:
		_platform_option.add_item(p)
	_platform_option.selected = 0
	grid.add_child(_platform_option)

	var out_lbl := Label.new()
	out_lbl.text = "Output Directory"
	grid.add_child(out_lbl)

	_output_dir_input = LineEdit.new()
	_output_dir_input.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_output_dir_input.placeholder_text = "outputs/export"
	_output_dir_input.text = "outputs/export"
	grid.add_child(_output_dir_input)

	var smoke_lbl := Label.new()
	smoke_lbl.text = "Run Smoke Test"
	grid.add_child(smoke_lbl)

	_smoke_test_checkbox = CheckBox.new()
	_smoke_test_checkbox.text = "Verify exported bundle"
	_smoke_test_checkbox.button_pressed = true
	grid.add_child(_smoke_test_checkbox)

	_status_label = Label.new()
	_status_label.text = "Ready to export."
	_status_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	root.add_child(_status_label)

	confirmed.connect(_on_export_confirmed)


func setup(ctx: Node, api: Node) -> void:
	_ctx = ctx
	_api = api


func set_export_mode(mode: String) -> void:
	var idx: int = MODES.find(mode)
	if idx >= 0 and _mode_option != null:
		_mode_option.selected = idx


func set_platform(platform: String) -> void:
	var idx: int = PLATFORMS.find(platform)
	if idx >= 0 and _platform_option != null:
		_platform_option.selected = idx


func set_output_dir(path: String) -> void:
	if _output_dir_input != null:
		_output_dir_input.text = path


func set_smoke_test(enabled: bool) -> void:
	if _smoke_test_checkbox != null:
		_smoke_test_checkbox.button_pressed = enabled


func build_export_payload() -> Dictionary:
	var mode_idx: int = _mode_option.selected if _mode_option != null else 0
	var mode: String = MODES[clampi(mode_idx, 0, MODES.size() - 1)]
	var plat_idx: int = _platform_option.selected if _platform_option != null else 0
	var platform: String = PLATFORMS[clampi(plat_idx, 0, PLATFORMS.size() - 1)]
	var out_dir: String = _output_dir_input.text.strip_edges() if _output_dir_input != null else ""
	if out_dir.is_empty():
		out_dir = "outputs/export"
	var smoke: bool = _smoke_test_checkbox.button_pressed if _smoke_test_checkbox != null else false
	return {
		"mode": mode,
		"platform": platform,
		"output_dir": out_dir,
		"smoke_test": smoke,
	}


func _resolve_project_id() -> String:
	if _ctx != null and _ctx.get("active_project_id") != null:
		var pid: String = str(_ctx.get("active_project_id"))
		if not pid.is_empty():
			return pid
	return "sample_project"


func _on_export_confirmed() -> void:
	var payload: Dictionary = build_export_payload()
	if _api == null or not _api.has_method("export_project"):
		if _status_label != null:
			_status_label.text = "Export API unavailable."
		export_completed.emit(false, {"error": "api_unavailable"})
		return
	var project_id: String = _resolve_project_id()
	if _status_label != null:
		_status_label.text = "Exporting %s (%s)..." % [project_id, str(payload.get("mode", "game_data"))]
	_api.call("export_project", project_id, payload, func(ok: bool, _code: int, data: Variant) -> void:
		if _status_label != null:
			_status_label.text = "Export succeeded." if ok else "Export failed."
		export_completed.emit(ok, data)
	)
