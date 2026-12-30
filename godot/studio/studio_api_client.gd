class_name StudioApiClient
extends Node

signal sse_event_received(event: Dictionary)
signal sse_finished(ok: bool, error: String)

var base_url: String = "http://127.0.0.1:18080"

var _sse_client: HTTPClient = null
var _sse_active: bool = false
var _sse_host: String = "127.0.0.1"
var _sse_port: int = 18080
var _sse_path: String = ""
var _sse_body: String = ""
var _sse_request_sent: bool = false
var _sse_buffer: String = ""


static func parse_sse_line(line: String) -> Dictionary:
	var trimmed := line.strip_edges()
	if trimmed.is_empty() or trimmed.begins_with(":"):
		return {}
	if not trimmed.begins_with("data:"):
		return {}
	var payload_str := trimmed.substr(5).strip_edges()
	if payload_str.is_empty() or payload_str == "[DONE]":
		return {}
	var parsed: Variant = JSON.parse_string(payload_str)
	if parsed is Dictionary:
		return parsed
	return {}


func _request_json(method: int, path: String, payload: Variant, cb: Callable) -> void:
	var req := HTTPRequest.new()
	add_child(req)
	req.request_completed.connect(func(result: int, response_code: int, _headers: PackedStringArray, body: PackedByteArray) -> void:
		req.queue_free()
		var text := body.get_string_from_utf8()
		var data: Variant = null
		if not text.is_empty():
			var parsed: Variant = JSON.parse_string(text)
			data = parsed if parsed != null else text
		var ok := result == HTTPRequest.RESULT_SUCCESS and response_code >= 200 and response_code < 300
		if cb.is_valid():
			cb.call(ok, response_code, data)
	)
	var url := base_url.trim_suffix("/") + path
	var headers := PackedStringArray(["Content-Type: application/json", "Accept: application/json"])
	var body_str := ""
	if payload != null:
		body_str = JSON.stringify(payload)
	var err := req.request(url, headers, method, body_str)
	if err != OK:
		req.queue_free()
		if cb.is_valid():
			cb.call(false, 0, {"error": "request_failed", "code": err})


func list_projects(cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_GET, "/api/v1/projects", null, cb)


func create_project(payload: Dictionary, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_POST, "/api/v1/projects", payload, cb)


func open_project(path: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_POST, "/api/v1/projects/open", {"path": path}, cb)


func delete_project(id: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_DELETE, "/api/v1/projects/" + id.uri_encode(), null, cb)


func get_manifest(id: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_GET, "/api/v1/projects/" + id.uri_encode() + "/manifest", null, cb)


func validate_project(id: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_POST, "/api/v1/projects/" + id.uri_encode() + "/validate", {}, cb)


func list_snapshots(id: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_GET, "/api/v1/projects/" + id.uri_encode() + "/snapshots", null, cb)


func create_snapshot(id: String, label: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_POST, "/api/v1/projects/" + id.uri_encode() + "/snapshots", {"label": label}, cb)


func restore_snapshot(id: String, snap_id: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_POST, "/api/v1/projects/" + id.uri_encode() + "/snapshots/" + snap_id.uri_encode() + "/restore", {}, cb)


func list_ai_sessions(id: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_GET, "/api/v1/projects/" + id.uri_encode() + "/ai/sessions", null, cb)


static func build_abort_path(id: String) -> String:
	return "/api/v1/projects/" + id.uri_encode() + "/ai/chat/abort"


static func build_export_templates_path() -> String:
	return "/api/v1/projects/export/templates"


static func build_workspace_cards_path(id: String) -> String:
	return "/api/v1/projects/" + id.uri_encode() + "/workspace/cards"


static func build_workspace_gaps_path(id: String) -> String:
	return "/api/v1/projects/" + id.uri_encode() + "/workspace/gaps"


func get_workspace_gaps(id: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_GET, build_workspace_gaps_path(id), null, cb)


static func build_file_activity_path(id: String, session_id: String) -> String:
	var path := "/api/v1/projects/" + id.uri_encode() + "/files/activity"
	if not session_id.is_empty():
		path += "?session_id=" + session_id.uri_encode()
	return path


static func build_handoff_path(id: String, session_id: String) -> String:
	return "/api/v1/projects/" + id.uri_encode() + "/ai/sessions/" + session_id.uri_encode() + "/handoff"


func abort_ai_chat(id: String, session_id: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_POST, build_abort_path(id), {"session_id": session_id}, cb)


func get_export_templates(cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_GET, build_export_templates_path(), null, cb)


func list_workspace_cards(id: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_GET, build_workspace_cards_path(id), null, cb)


func get_file_activity(id: String, session_id: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_GET, build_file_activity_path(id, session_id), null, cb)


func create_handoff(id: String, session_id: String, mode: String, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_POST, build_handoff_path(id, session_id), {"mode": mode}, cb)


func export_project(project_id: String, payload: Dictionary, cb: Callable) -> void:
	_request_json(HTTPClient.METHOD_POST, "/api/v1/projects/" + project_id.uri_encode() + "/export", payload, cb)


func start_ai_stream(project_id: String, payload: Dictionary) -> bool:
	stop_ai_stream()
	var parsed_url := _parse_host_port(base_url)
	_sse_host = parsed_url["host"]
	_sse_port = parsed_url["port"]
	_sse_path = "/api/v1/projects/" + project_id.uri_encode() + "/ai/chat/stream"
	_sse_body = JSON.stringify(payload)
	_sse_request_sent = false
	_sse_buffer = ""
	_sse_client = HTTPClient.new()
	var err := _sse_client.connect_to_host(_sse_host, _sse_port)
	if err != OK:
		_sse_client = null
		sse_finished.emit(false, "connect_failed:" + str(err))
		return false
	_sse_active = true
	return true


func stop_ai_stream() -> void:
	_sse_active = false
	_sse_request_sent = false
	_sse_buffer = ""
	if _sse_client != null:
		_sse_client.close()
		_sse_client = null


func _process(_delta: float) -> void:
	if not _sse_active or _sse_client == null:
		return
	_sse_client.poll()
	var status := _sse_client.get_status()
	match status:
		HTTPClient.STATUS_CONNECTING, HTTPClient.STATUS_RESOLVING:
			return
		HTTPClient.STATUS_CONNECTED:
			if not _sse_request_sent:
				var headers := PackedStringArray([
					"Content-Type: application/json",
					"Accept: text/event-stream"
				])
				var err := _sse_client.request(HTTPClient.METHOD_POST, _sse_path, headers, _sse_body)
				if err != OK:
					stop_ai_stream()
					sse_finished.emit(false, "request_failed:" + str(err))
					return
				_sse_request_sent = true
			elif _sse_request_sent:
				_flush_sse_buffer(true)
				stop_ai_stream()
				sse_finished.emit(true, "")
		HTTPClient.STATUS_REQUESTING:
			return
		HTTPClient.STATUS_BODY:
			var chunk := _sse_client.read_response_body_chunk()
			if chunk.size() > 0:
				_sse_buffer += chunk.get_string_from_utf8()
				_flush_sse_buffer(false)
		HTTPClient.STATUS_DISCONNECTED, HTTPClient.STATUS_CONNECTION_ERROR, HTTPClient.STATUS_CANT_CONNECT, HTTPClient.STATUS_CANT_RESOLVE:
			_flush_sse_buffer(true)
			var ok := status == HTTPClient.STATUS_DISCONNECTED and _sse_request_sent
			stop_ai_stream()
			sse_finished.emit(ok, "" if ok else "connection_error:" + str(status))


func _flush_sse_buffer(flush_tail: bool) -> void:
	var lines := _sse_buffer.split("\n", false)
	if not flush_tail and not _sse_buffer.ends_with("\n") and lines.size() > 0:
		_sse_buffer = lines[lines.size() - 1]
		lines.remove_at(lines.size() - 1)
	else:
		_sse_buffer = ""
	for line in lines:
		var ev := parse_sse_line(line)
		if not ev.is_empty():
			sse_event_received.emit(ev)


func _parse_host_port(url: String) -> Dictionary:
	var clean := url.replace("http://", "").replace("https://", "")
	var slash := clean.find("/")
	if slash != -1:
		clean = clean.substr(0, slash)
	var parts := clean.split(":")
	var host := parts[0] if parts.size() > 0 and not parts[0].is_empty() else "127.0.0.1"
	var port := int(parts[1]) if parts.size() > 1 else 18080
	return {"host": host, "port": port}
