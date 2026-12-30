class_name StudioContext
extends Node

signal project_opened(project_record: Dictionary, manifest: Dictionary)
signal schemas_loaded(schemas: Dictionary)
signal ai_context_requested(sector: String, target_id: String, summary: String)
signal project_mutated(reason: String)
signal snapshot_created(snapshot_id: String)

var api_base_url: String = "http://127.0.0.1:18080"
var active_project_id: String = ""
var active_project_path: String = ""
var base_pack_path: String = ""
var manifest: Dictionary = {}
var schemas: Dictionary = {}


func set_active_project(record: Dictionary, manifest_dict: Dictionary) -> void:
	active_project_id = str(record.get("id", ""))
	active_project_path = str(record.get("path", ""))
	var next_base_pack: String = str(record.get("base_pack_path", manifest_dict.get("base_pack_path", "")))
	if not next_base_pack.is_empty():
		base_pack_path = next_base_pack
	manifest = manifest_dict.duplicate(true)
	project_opened.emit(record.duplicate(true), manifest)


func set_schemas(schemas_dict: Dictionary) -> void:
	schemas = schemas_dict.duplicate(true)
	schemas_loaded.emit(schemas)


func request_ai_help(sector: String, target_id: String, summary: String) -> void:
	ai_context_requested.emit(sector, target_id, summary)


func notify_project_mutated(reason: String) -> void:
	project_mutated.emit(reason)


func notify_snapshot(snapshot_id: String) -> void:
	snapshot_created.emit(snapshot_id)
