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
var _card_count_label: Label = null
var _gap_count_label: Label = null
var _next_step_btn: Button = null
var _open_board_btn: Button = null
var _handoff_btn: Button = null
var _activity_label: Label = null
var _handoff_banner: HBoxContainer = null
var _handoff_banner_label: Label = null
var _handoff_now_btn: Button = null
var _handoff_dismiss_btn: Button = null

var _current_session_id: String = ""
var _last_snapshot_id: String = ""
var _recent_file_activity: Array = []
var _handoff_recommended: bool = false
var _card_count: int = -1
var _gap_count: int = -1
var _top_suggested_prompt: String = ""
var _active_sector: String = ""
var _active_target_id: String = ""


func _ready() -> void:
	_build_ui()


func _build_ui() -> void:
	add_theme_constant_override("separation", 8)

	var header_row := HBoxContainer.new()
	header_row.add_theme_constant_override("separation", 6)
	add_child(header_row)

	var header := Label.new()
	header.text = "AI Dock"
	header.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	header_row.add_child(header)

	_card_count_label = Label.new()
	_card_count_label.text = "评审卡: --"
	header_row.add_child(_card_count_label)

	_gap_count_label = Label.new()
	_gap_count_label.text = "缺口: --"
	header_row.add_child(_gap_count_label)

	_next_step_btn = Button.new()
	_next_step_btn.text = "下一步"
	_next_step_btn.pressed.connect(_on_next_step_pressed)
	header_row.add_child(_next_step_btn)

	_open_board_btn = Button.new()
	_open_board_btn.text = "打开评审板"
	_open_board_btn.pressed.connect(_on_open_board_pressed)
	header_row.add_child(_open_board_btn)

	_handoff_btn = Button.new()
	_handoff_btn.text = "交接新会话"
	_handoff_btn.pressed.connect(_on_handoff_pressed)
	header_row.add_child(_handoff_btn)

	_activity_label = Label.new()
	_activity_label.text = "最近文件: --"
	_activity_label.visible = false
	add_child(_activity_label)

	_handoff_banner = HBoxContainer.new()
	_handoff_banner.add_theme_constant_override("separation", 6)
	_handoff_banner.visible = false
	add_child(_handoff_banner)

	_handoff_banner_label = Label.new()
	_handoff_banner_label.text = "建议交接至新会话以保持上下文精简"
	_handoff_banner_label.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_handoff_banner.add_child(_handoff_banner_label)

	_handoff_now_btn = Button.new()
	_handoff_now_btn.text = "立即交接"
	_handoff_now_btn.pressed.connect(_on_handoff_pressed)
	_handoff_banner.add_child(_handoff_now_btn)

	_handoff_dismiss_btn = Button.new()
	_handoff_dismiss_btn.text = "忽略"
	_handoff_dismiss_btn.pressed.connect(_on_handoff_dismiss_pressed)
	_handoff_banner.add_child(_handoff_dismiss_btn)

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
	refresh_card_count()
	refresh_workspace_gaps()


func ask_ai_for_sector(sector: String, target_id: String, context_summary: String) -> void:
	_active_sector = sector
	_active_target_id = target_id
	if _composer == null:
		return
	var prompt := "[%s:%s] %s" % [sector, target_id, context_summary]
	_composer.text = prompt


func get_active_sector() -> String:
	return _active_sector


func get_active_target_id() -> String:
	return _active_target_id


func get_composer_text() -> String:
	return _composer.text if _composer != null else ""


func get_last_snapshot_id() -> String:
	return _last_snapshot_id


func get_recent_file_activity() -> Array:
	return _recent_file_activity.duplicate()


func is_handoff_recommended() -> bool:
	return _handoff_recommended


func get_web_cards_url() -> String:
	var base := _api.base_url.trim_suffix("/") if _api != null else "http://127.0.0.1:18080"
	var pid := _ctx.active_project_id.uri_encode() if _ctx != null and not _ctx.active_project_id.is_empty() else ""
	if pid.is_empty():
		return base + "/#cards"
	return base + "/?project=" + pid + "#cards"


func get_card_count() -> int:
	return _card_count


func refresh_card_count() -> void:
	if _api == null or _ctx == null or _ctx.active_project_id.is_empty():
		return
	_api.list_workspace_cards(_ctx.active_project_id, func(ok: bool, _status: int, data: Variant) -> void:
		if not ok:
			return
		var count := 0
		if data is Array:
			count = (data as Array).size()
		elif data is Dictionary and (data as Dictionary).has("cards") and (data as Dictionary)["cards"] is Array:
			count = ((data as Dictionary)["cards"] as Array).size()
		_card_count = count
		if _card_count_label != null:
			_card_count_label.text = "评审卡: %d" % count
	)


func get_gap_count() -> int:
	return _gap_count


func get_top_suggested_prompt() -> String:
	return _top_suggested_prompt


func apply_workspace_gaps(data: Variant) -> void:
	if not (data is Dictionary):
		return
	var dict := data as Dictionary
	var gaps_arr: Array = dict.get("gaps", []) if dict.get("gaps", []) is Array else []
	_gap_count = gaps_arr.size()
	if _gap_count_label != null:
		_gap_count_label.text = "缺口: %d" % _gap_count
	_top_suggested_prompt = ""
	var next_steps: Array = dict.get("next_steps", []) if dict.get("next_steps", []) is Array else []
	if next_steps.size() > 0 and next_steps[0] is Dictionary:
		_top_suggested_prompt = str((next_steps[0] as Dictionary).get("suggested_prompt", (next_steps[0] as Dictionary).get("prompt", "")))
	elif gaps_arr.size() > 0 and gaps_arr[0] is Dictionary:
		_top_suggested_prompt = str((gaps_arr[0] as Dictionary).get("suggested_prompt", (gaps_arr[0] as Dictionary).get("prompt", "")))


func refresh_workspace_gaps() -> void:
	if _api == null or _ctx == null or _ctx.active_project_id.is_empty():
		return
	_api.get_workspace_gaps(_ctx.active_project_id, func(ok: bool, _status: int, data: Variant) -> void:
		if not ok:
			return
		apply_workspace_gaps(data)
	)


func _on_next_step_pressed() -> void:
	if not _top_suggested_prompt.is_empty() and _composer != null:
		_composer.text = _top_suggested_prompt
		_set_status("已填入下一步建议")
	else:
		_on_open_board_pressed()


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
			_append_text(str(ev.get("delta", ev.get("text", ""))))
		"file_activity":
			_handle_file_activity(ev)
		"handoff_recommended":
			_handoff_recommended = true
			if _handoff_banner != null:
				_handoff_banner.visible = true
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
			refresh_card_count()
			refresh_workspace_gaps()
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
		"prompt": msg,
		"message": msg,
		"session_id": _current_session_id,
		"permission": "workspace-write",
		"sector": _active_sector,
		"target_id": _active_target_id,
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


func _handle_file_activity(ev: Dictionary) -> void:
	var entries: Variant = ev.get("entries", null)
	if entries is Array:
		for entry in entries:
			if entry is Dictionary:
				var e_dict: Dictionary = entry
				var e_path := str(e_dict.get("path", e_dict.get("file", "")))
				var e_mode := str(e_dict.get("mode", e_dict.get("op", "read"))).to_upper()
				var e_tag := "[W]" if e_mode.begins_with("W") or e_mode == "EDIT" or e_mode == "CREATE" else "[R]"
				if not e_path.is_empty():
					_recent_file_activity.append({"tag": e_tag, "path": e_path})
					if _recent_file_activity.size() > 5:
						_recent_file_activity.pop_front()
	else:
		var path := str(ev.get("path", ev.get("file", "")))
		var op := str(ev.get("op", ev.get("action", "R"))).to_upper()
		var tag := "[W]" if op.begins_with("W") or op == "EDIT" or op == "CREATE" else "[R]"
		if not path.is_empty():
			_recent_file_activity.append({"tag": tag, "path": path})
			if _recent_file_activity.size() > 5:
				_recent_file_activity.pop_front()
	if _activity_label != null:
		var parts: PackedStringArray = []
		for item in _recent_file_activity:
			if item is Dictionary:
				parts.append("%s %s" % [str(item.get("tag", "[R]")), str(item.get("path", ""))])
		_activity_label.text = "最近文件: " + (", ".join(parts) if not parts.is_empty() else "--")
		_activity_label.visible = not parts.is_empty()


func _on_open_board_pressed() -> void:
	OS.shell_open(get_web_cards_url())


func _on_handoff_pressed() -> void:
	if _api == null or _ctx == null or _ctx.active_project_id.is_empty():
		return
	_api.create_handoff(_ctx.active_project_id, _current_session_id, "auto", func(ok: bool, _status: int, data: Variant) -> void:
		if ok and data is Dictionary:
			var d := data as Dictionary
			var session_obj: Variant = d.get("session", {})
			var new_sid := ""
			if session_obj is Dictionary:
				new_sid = str((session_obj as Dictionary).get("id", ""))
			if new_sid.is_empty():
				new_sid = str(d.get("session_id", d.get("new_session_id", "")))
			if not new_sid.is_empty():
				_current_session_id = new_sid
			_handoff_recommended = false
			if _handoff_banner != null:
				_handoff_banner.visible = false
			_set_status("Handed off to: " + _current_session_id)
		else:
			_set_status("Handoff failed")
	)


func _on_handoff_dismiss_pressed() -> void:
	_handoff_recommended = false
	if _handoff_banner != null:
		_handoff_banner.visible = false


func _set_status(msg: String) -> void:
	if _status_label != null:
		_status_label.text = msg
