extends Control
class_name StudioMainWindow

const DEFAULT_PROJECT_ID := "sample_project"
const ExportDialogScript := preload("res://studio/export_dialog/export_dialog.gd")

@onready var project_badge: Label = %ProjectBadge
@onready var switch_project_button: Button = %SwitchProjectButton
@onready var hot_reload_button: Button = %HotReloadButton
@onready var run_validate_button: Button = %RunValidateButton
@onready var play_runtime_button: Button = %PlayRuntimeButton
@onready var export_placeholder_button: Button = %ExportPlaceholderButton
@onready var status_label: Label = %StatusLabel

@onready var left_dock: TabContainer = %LeftDock
@onready var project_hub_host: Control = %ProjectHubHost
@onready var center_tabs: TabContainer = %CenterTabs
@onready var viewport_host: PanelContainer = %ViewportHost
@onready var graph_editor_host: PanelContainer = %GraphEditorHost
@onready var inspector_host: PanelContainer = %InspectorHost
@onready var ai_dock_host: PanelContainer = %AiDockHost

var current_project_id: String = DEFAULT_PROJECT_ID
var studio_ctx: Node = null
var api_client: Node = null
var project_hub_panel: Control = null
var viewport_panel: Control = null
var graph_editor_panel: Control = null
var inspector_panel: Control = null
var ai_dock_panel: Control = null
var export_dialog: AcceptDialog = null


func _ready() -> void:
	_init_theme_and_services()
	_dock_panels()
	_wire_panels()
	_connect_toolbar()
	set_active_project(DEFAULT_PROJECT_ID)


func _init_theme_and_services() -> void:
	if ResourceLoader.exists("res://studio/studio_theme.gd"):
		var theme_script := load("res://studio/studio_theme.gd") as GDScript
		if theme_script != null and theme_script.has_method("build_theme"):
			theme = theme_script.call("build_theme") as Theme
	if ResourceLoader.exists("res://studio/studio_context.gd"):
		var ctx_script := load("res://studio/studio_context.gd") as GDScript
		if ctx_script != null:
			studio_ctx = ctx_script.new() as Node
			if studio_ctx != null:
				add_child(studio_ctx)
				studio_ctx.set("base_pack_path", ProjectSettings.globalize_path("res://../data"))
				var default_proj_path: String = ProjectSettings.globalize_path("res://../sample_project")
				if studio_ctx.has_method("set_active_project"):
					studio_ctx.call("set_active_project", {"id": DEFAULT_PROJECT_ID, "path": default_proj_path}, {})
				else:
					studio_ctx.set("active_project_id", DEFAULT_PROJECT_ID)
					studio_ctx.set("active_project_path", default_proj_path)
	if ResourceLoader.exists("res://studio/studio_api_client.gd"):
		var api_script := load("res://studio/studio_api_client.gd") as GDScript
		if api_script != null:
			api_client = api_script.new() as Node
			if api_client != null:
				add_child(api_client)


func _dock_panels() -> void:
	project_hub_panel = _mount_panel(
		project_hub_host,
		"res://studio/project_hub/project_hub.tscn",
		"res://studio/project_hub/project_hub.gd"
	)
	viewport_panel = _mount_panel(
		viewport_host,
		"res://studio/viewport_tools/viewport_panel.tscn",
		"res://studio/viewport_tools/viewport_panel.gd"
	)
	graph_editor_panel = _mount_panel(
		graph_editor_host,
		"",
		"res://studio/graph_editor/graph_editor_panel.gd"
	)
	inspector_panel = _mount_panel(
		inspector_host,
		"res://studio/inspector/inspector_panel.tscn",
		"res://studio/inspector/inspector_panel.gd"
	)
	ai_dock_panel = _mount_panel(
		ai_dock_host,
		"res://studio/ai_dock/ai_dock_panel.tscn",
		"res://studio/ai_dock/ai_dock_panel.gd"
	)
	if left_dock.get_tab_count() > 0:
		left_dock.set_tab_title(0, "Projects")
	if center_tabs != null:
		if center_tabs.get_tab_count() > 0:
			center_tabs.set_tab_title(0, "3D 视口")
		if center_tabs.get_tab_count() > 1:
			center_tabs.set_tab_title(1, "触发器与脚本")


func _wire_panels() -> void:
	if project_hub_panel != null and project_hub_panel.has_method("setup"):
		project_hub_panel.call("setup", studio_ctx, api_client)
	if inspector_panel != null and inspector_panel.has_method("setup"):
		inspector_panel.call("setup", studio_ctx, api_client)
	if ai_dock_panel != null and ai_dock_panel.has_method("setup"):
		ai_dock_panel.call("setup", studio_ctx, api_client)
	if viewport_panel != null and viewport_panel.has_method("setup"):
		viewport_panel.call("setup", studio_ctx)
	if graph_editor_panel != null and graph_editor_panel.has_method("setup"):
		graph_editor_panel.call("setup", studio_ctx, api_client)

	if studio_ctx != null:
		if studio_ctx.has_signal("project_mutated"):
			studio_ctx.connect("project_mutated", Callable(self, "_on_project_mutated"))
		if studio_ctx.has_signal("ai_context_requested"):
			studio_ctx.connect("ai_context_requested", Callable(self, "_on_ai_context_requested"))


func _on_project_mutated(_reason: String = "") -> void:
	if viewport_panel != null and viewport_panel.has_method("hot_reload"):
		viewport_panel.call("hot_reload")
	if inspector_panel != null and inspector_panel.has_method("refresh_catalog"):
		inspector_panel.call("refresh_catalog")


func _on_ai_context_requested(sector: String, item_id: String, prompt_hint: String) -> void:
	if ai_dock_panel != null and ai_dock_panel.has_method("ask_ai_for_sector"):
		ai_dock_panel.call("ask_ai_for_sector", sector, item_id, prompt_hint)


func _mount_panel(host: Control, scene_path: String, script_path: String) -> Control:
	if host == null:
		return null
	var instance: Control = null
	if ResourceLoader.exists(scene_path):
		var packed := load(scene_path) as PackedScene
		if packed != null:
			instance = packed.instantiate() as Control
	elif ResourceLoader.exists(script_path):
		var script_res := load(script_path) as GDScript
		if script_res != null:
			instance = script_res.new() as Control
	if instance != null:
		instance.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
		host.add_child(instance)
	return instance


func _connect_toolbar() -> void:
	switch_project_button.pressed.connect(_on_switch_project_pressed)
	hot_reload_button.pressed.connect(_on_hot_reload_pressed)
	run_validate_button.pressed.connect(_on_run_validate_pressed)
	play_runtime_button.pressed.connect(_on_play_runtime_pressed)
	export_placeholder_button.pressed.connect(_on_export_placeholder_pressed)


func set_active_project(project_id: String) -> void:
	current_project_id = project_id if not project_id.is_empty() else DEFAULT_PROJECT_ID
	project_badge.text = "Project: %s" % current_project_id
	status_label.text = "Active project: %s" % current_project_id


func _on_switch_project_pressed() -> void:
	left_dock.current_tab = 0
	status_label.text = "Select a project in ProjectHubPanel"


func _on_hot_reload_pressed() -> void:
	if viewport_panel != null and viewport_panel.has_method("hot_reload"):
		viewport_panel.call("hot_reload")
	status_label.text = "Hot Reload triggered for %s" % current_project_id


func _on_run_validate_pressed() -> void:
	if project_hub_panel != null and project_hub_panel.has_method("run_validate"):
		project_hub_panel.call("run_validate")
	status_label.text = "Validation requested for %s" % current_project_id


func _on_play_runtime_pressed() -> void:
	status_label.text = "Play Runtime: launch res://runtime/main_runtime.tscn via launcher start"


func _on_export_placeholder_pressed() -> void:
	if export_dialog == null and ExportDialogScript != null:
		export_dialog = ExportDialogScript.new() as AcceptDialog
		if export_dialog != null:
			add_child(export_dialog)
			if export_dialog.has_method("setup"):
				export_dialog.call("setup", studio_ctx, api_client)
	if export_dialog != null:
		export_dialog.popup_centered()
		status_label.text = "Export dialog opened for %s" % current_project_id
	else:
		status_label.text = "Export dialog unavailable"
