extends Node3D
class_name DroppedItemVisual

const UiCatalogScript = preload("res://scripts/ui/ui_catalog.gd")

var _spin_pivot: Node3D
var _target_pos: Vector3 = Vector3.ZERO
var _render_pos: Vector3 = Vector3.ZERO
var _has_state: bool = false
var _time: float = 0.0
var _phase_offset: float = 0.0
var _item_key: String = ""
var _place_block: String = ""
var _count: int = 1
var _visual_nodes: Array[Node3D] = []

func _ready() -> void:
	_spin_pivot = Node3D.new()
	_spin_pivot.name = "SpinPivot"
	add_child(_spin_pivot)

func apply_snapshot(data: Dictionary) -> void:
	var id := int(data.get("id", 0))
	if not _has_state:
		_phase_offset = fmod(float(id) * 1.37, TAU)
	var pos := Vector3(float(data.get("x", 0.0)), float(data.get("y", 0.0)), float(data.get("z", 0.0)))
	if not _has_state or pos.distance_to(_render_pos) > 5.0:
		_has_state = true
		_target_pos = pos
		_render_pos = pos
		global_position = pos
	else:
		_target_pos = pos

	var next_key := str(data.get("item_key", ""))
	var raw_pb = data.get("place_block", null)
	var next_pb := str(raw_pb) if typeof(raw_pb) == TYPE_STRING else ""
	var next_count := maxi(1, int(data.get("count", 1)))
	var prev_cluster := _cluster_count(_count)
	var next_cluster := _cluster_count(next_count)
	if next_key != _item_key or next_pb != _place_block or prev_cluster != next_cluster or _visual_nodes.is_empty():
		_item_key = next_key
		_place_block = next_pb
		_count = next_count
		_rebuild_visual(next_cluster)
	else:
		_count = next_count

func _cluster_count(cnt: int) -> int:
	if cnt >= 16:
		return 3
	if cnt >= 2:
		return 2
	return 1

func _rebuild_visual(cluster: int) -> void:
	for n in _visual_nodes:
		if is_instance_valid(n):
			n.queue_free()
	_visual_nodes.clear()
	if _spin_pivot == null:
		return

	var tex := UiCatalogScript.get_item_texture(_item_key)
	var offsets := [
		Vector3(0.0, 0.0, 0.0),
		Vector3(0.08, 0.04, 0.06),
		Vector3(-0.07, 0.02, -0.05),
	]

	if not _place_block.is_empty():
		var mat := StandardMaterial3D.new()
		mat.texture_filter = BaseMaterial3D.TEXTURE_FILTER_NEAREST
		mat.roughness = 0.85
		if tex != null:
			mat.albedo_texture = tex
		else:
			mat.albedo_color = Color(0.75, 0.68, 0.55)
		var box := BoxMesh.new()
		box.size = Vector3(0.26, 0.26, 0.26)
		box.material = mat
		for i in range(cluster):
			var mi := MeshInstance3D.new()
			mi.mesh = box
			mi.position = offsets[i] + Vector3(0.0, 0.16, 0.0)
			_spin_pivot.add_child(mi)
			_visual_nodes.append(mi)
	else:
		for i in range(cluster):
			var spr := Sprite3D.new()
			spr.texture = tex
			spr.texture_filter = BaseMaterial3D.TEXTURE_FILTER_NEAREST
			spr.pixel_size = 0.022
			spr.double_sided = true
			spr.alpha_cut = SpriteBase3D.ALPHA_CUT_DISCARD
			spr.position = offsets[i] * 0.8 + Vector3(0.0, 0.20, 0.0)
			_spin_pivot.add_child(spr)
			_visual_nodes.append(spr)

func _process(delta: float) -> void:
	_time += delta
	if _has_state:
		_render_pos = _render_pos.lerp(_target_pos, 1.0 - exp(-18.0 * delta))
		global_position = _render_pos
	if _spin_pivot != null:
		_spin_pivot.rotation.y = wrapf(_time * 1.9 + _phase_offset, 0.0, TAU)
		_spin_pivot.position.y = 0.08 + sin(_time * 2.8 + _phase_offset) * 0.06
