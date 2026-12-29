class_name AiDockPanel
extends VBoxContainer

const StudioContextScript = preload("res://studio/studio_context.gd")
const StudioApiClientScript = preload("res://studio/studio_api_client.gd")

var _ctx: StudioContextScript = null
var _api: StudioApiClientScript = null

var _composer: TextEdit = null
var _send_btn: Button = null
var _abort_btn: Button = null
var _transcript: RichTextLabel = null
var _status_label: Label = null

var _current_session_id: String = ""
var _last_snapshot_id: String = ""


func _ready() -> void:
	_build_ui()


func _build_ui() -> void:
	add_theme_constant_override("separation", 8)

	var header := Label.new()
	header.text = "AI Dock"
	add_child(header)

	_transcript = RichTextLabel.new()
	_transcript.bbcode_enabled = false
	_transcript.scroll_following = true
	_transcript.size_flags_vertical = Control.SIZE_EXPAND_FILL
	add_child(_transcript)

	_composer = TextEdit.new()
	_composer.placeholder_text = "Ask AI to inspect or edit this project..."
	_composer.custom_minimum_size = Vector2(0, 72)
	add_child(_composer)

	var btn_row := HBoxContainer.new()
	btn_row.add_theme_constant_override("separation", 6)
	add_child(btn_row)

	_send_btn = Button.new()
	_send_btn.text = "Send"
	_send_btn.pressed.connect(_on_send_pressed)
	btn_row.add_child(_send_btn)

	_abort_btn = Button.new()
	_abort_btn.text = "Abort"
	_abort_btn.pressed.connect(_on_abort_pressed)
	btn_row.add_child(_abort_btn)

	_status_label = Label.new()
	_status_label.text = "Ready"
	add_child(_status_label)


func setup(ctx: StudioContextScript, api: StudioApiClientScript) -> void:
	_ctx = ctx
	_api = api
	if _ctx != null and not _ctx.ai_context_requested.is_connected(ask_ai_for_sector):
		_ctx.ai_context_requested.connect(ask_ai_for_sector)
	if _api != null:
		if not _api.sse_event_received.is_connected(apply_sse_event):
			_api.sse_event_received.connect(apply_sse_event)
		if not _api.sse_finished.is_connected(_on_sse_finished):
			_api.sse_finished.connect(_on_sse_finished)


func ask_ai_for_sector(sector: String, target_id: String, context_summary: String) -> void:
	if _composer == null:
		return
	var prompt := "[%s:%s] %s" % [sector, target_id, context_summary]
	_composer.text = prompt


func get_composer_text() -> String:
	return _composer.text if _composer != null else ""


func get_last_snapshot_id() -> String:
	return _last_snapshot_id


func apply_sse_event(ev: Dictionary) -> void:
	var kind := str(ev.get("type", ev.get("event", "")))
	match kind:
		"session":
			_current_session_id = str(ev.get("session_id", ev.get("id", "")))
			_set_status("Session: " + _current_session_id)
		"snapshot":
			_last_snapshot_id = str(ev.get("snapshot_id", ev.get("id", "")))
			if _ctx != null and not _last_snapshot_id.is_empty():
				_ctx.notify_snapshot(_last_snapshot_id)
		"thinking_delta":
			_append_text(str(ev.get("delta", "")))
		"text_delta":
			_append_text(str(ev.get("delta", "")))
		"tool_start":
			_append_text("\n[tool_start] " + str(ev.get("tool", ev.get("name", ""))) + "\n")
		"tool_end":
			_append_text("\n[tool_end] " + str(ev.get("tool", ev.get("name", ""))) + "\n")
		"error":
			var msg := str(ev.get("message", ev.get("error", "unknown_error")))
			_append_text("\n[error] " + msg + "\n")
			_set_status("Error: " + msg)
		"done":
			_set_status("Done")
			if _ctx != null:
				_ctx.notify_project_mutated("ai_turn_done")


func _on_send_pressed() -> void:
	if _api == null or _ctx == null:
		return
	var msg := get_composer_text().strip_edges()
	if msg.is_empty() or _ctx.active_project_id.is_empty():
		return
	_append_text("\n> " + msg + "\n")
	var payload := {
		"message": msg,
		"session_id": _current_session_id,
	}
	_api.start_ai_stream(_ctx.active_project_id, payload)
	_set_status("Streaming...")


func _on_abort_pressed() -> void:
	if _api == null or _ctx == null:
		return
	_api.stop_ai_stream()
	if not _ctx.active_project_id.is_empty() and not _current_session_id.is_empty():
		_api.abort_ai_chat(_ctx.active_project_id, _current_session_id, func(_ok: bool, _status: int, _data: Variant) -> void:
			_set_status("Aborted")
		)


func _on_sse_finished(ok: bool, error: String) -> void:
	if not ok and not error.is_empty():
		_set_status("Stream ended: " + error)


func _append_text(text: String) -> void:
	if _transcript != null and not text.is_empty():
		_transcript.append_text(text)


func _set_status(msg: String) -> void:
	if _status_label != null:
		_status_label.text = msg
