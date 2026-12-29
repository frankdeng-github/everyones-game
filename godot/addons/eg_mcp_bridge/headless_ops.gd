extends SceneTree

const DEFAULT_SCENE: String = "res://scenes/OurWorld.tscn"


func _init() -> void:
	var raw_req: String = OS.get_environment("EG_MCP_HEADLESS_REQ")
	if raw_req.is_empty():
		_fail("missing_env_EG_MCP_HEADLESS_REQ")
		return

	var parsed: Variant = JSON.parse_string(raw_req)
	if typeof(parsed) != TYPE_DICTIONARY:
		_fail("invalid_json_request")
		return

	var req: Dictionary = parsed
	var op: String = str(req.get("op", ""))
	var scene_path: String = str(req.get("scene_path", DEFAULT_SCENE))
	if scene_path.is_empty():
		scene_path = DEFAULT_SCENE
	if not scene_path.begins_with("res://") or not scene_path.ends_with(".tscn") or scene_path.contains(".."):
		_fail("invalid_scene_path", {"scene": scene_path})
		return

	var args: Dictionary = req.get("args", {}) if typeof(req.get("args")) == TYPE_DICTIONARY else {}

	match op:
		"scene_tree":
			_op_scene_tree(scene_path)
		"add_node":
			_op_add_node(scene_path, args)
		"update_node":
			_op_update_node(scene_path, args)
		"delete_node":
			_op_delete_node(scene_path, args)
		"save_scene":
			_op_save_scene(scene_path)
		"errors":
			_op_errors(scene_path)
		_:
			_fail("unknown_op", {"op": op})


func _load_root(scene_path: String) -> Node:
	var packed: Resource = load(scene_path)
	if packed == null or not (packed is PackedScene):
		_fail("failed_to_load_scene", {"scene": scene_path})
		return null
	var root: Node = (packed as PackedScene).instantiate()
	if root == null:
		_fail("failed_to_instantiate", {"scene": scene_path})
		return null
	return root


func _save_root(root: Node, scene_path: String) -> bool:
	var packed: PackedScene = PackedScene.new()
	var pack_err: Error = packed.pack(root)
	if pack_err != OK:
		root.free()
		_fail("pack_failed", {"scene": scene_path, "code": pack_err})
		return false
	var save_err: Error = ResourceSaver.save(packed, scene_path)
	root.free()
	if save_err != OK:
		_fail("save_failed", {"scene": scene_path, "code": save_err})
		return false
	return true


func _op_scene_tree(scene_path: String) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	var tree: Dictionary = BridgeOps.serialize_node(root, root, true)
	root.free()
	_ok({"mode": "headless", "scene": scene_path, "tree": tree})


func _op_add_node(scene_path: String, args: Dictionary) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	var res: Dictionary = BridgeOps.add_node_to_root(root, args)
	if not res.get("ok", false):
		var err_code: String = str(res.get("error", "add_node_failed"))
		res.erase("ok")
		res.erase("error")
		root.free()
		_fail(err_code, res)
		return
	var rel_path: String = str(res.get("path", ""))
	if not _save_root(root, scene_path):
		return
	_ok({"mode": "headless", "scene": scene_path, "path": rel_path, "saved": true})


func _op_update_node(scene_path: String, args: Dictionary) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	var res: Dictionary = BridgeOps.update_node_in_root(root, args)
	if not res.get("ok", false):
		var err_code: String = str(res.get("error", "update_node_failed"))
		res.erase("ok")
		res.erase("error")
		root.free()
		_fail(err_code, res)
		return
	var updated: Array = res.get("updated", [])
	if not _save_root(root, scene_path):
		return
	_ok({"mode": "headless", "scene": scene_path, "updated": updated, "saved": true})


func _op_delete_node(scene_path: String, args: Dictionary) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	var res: Dictionary = BridgeOps.delete_node_from_root(root, args)
	if not res.get("ok", false):
		var err_code: String = str(res.get("error", "delete_node_failed"))
		res.erase("ok")
		res.erase("error")
		root.free()
		_fail(err_code, res)
		return
	var deleted: String = str(args.get("node_path", ""))
	if not _save_root(root, scene_path):
		return
	_ok({"mode": "headless", "scene": scene_path, "deleted": deleted, "saved": true})


func _op_save_scene(scene_path: String) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	root.free()
	_ok({"mode": "headless", "scene": scene_path, "saved": true})


func _op_errors(scene_path: String) -> void:
	var root: Node = _load_root(scene_path)
	if root == null:
		return
	root.free()
	_ok({"mode": "headless", "scene": scene_path, "errors": []})


func _ok(payload: Dictionary) -> void:
	var out: Dictionary = {"ok": true}
	out.merge(payload, true)
	print(JSON.stringify(out))
	quit(0)


func _fail(err: String, extra: Dictionary = {}) -> void:
	var out: Dictionary = {"ok": false, "error": err}
	out.merge(extra, true)
	print(JSON.stringify(out))
	quit(1)
