extends Node3D
class_name FirstPersonHandView

## First-person right arm & held-item viewmodel shared by OurWorld.tscn and main_runtime.tscn.
## Self-contained inside godot/runtime/ (zero editor or scene-script imports).
## Sized and positioned inside the 0.35 m player AABB wall clearance so it receives real 3D
## lighting and proper depth sorting without clipping into adjacent voxel walls.

const BASE_POS_BARE: Vector3 = Vector3(0.200, -0.148, -0.240)
const BASE_ROT_BARE_DEG: Vector3 = Vector3(20.0, 22.0, -16.0)
const BASE_POS_HELD: Vector3 = Vector3(0.212, -0.162, -0.242)
const BASE_ROT_HELD_DEG: Vector3 = Vector3(14.0, 18.0, -12.0)

const COLOR_SLEEVE: Color = Color(0.235, 0.431, 0.612)
const COLOR_CUFF: Color = Color(0.784, 0.353, 0.196)
const COLOR_SKIN: Color = Color(0.941, 0.769, 0.604)
const COLOR_SKIN_SHADE: Color = Color(0.865, 0.680, 0.510)

static var _items_meta_loaded: bool = false
static var _items_meta: Dictionary = {}
static var _blocks_meta_loaded: bool = false
static var _blocks_meta: Dictionary = {}
static var _texture_cache: Dictionary = {}

var _swing_pivot: Node3D = null
var _arm_root: Node3D = null
var _sleeve_mesh: MeshInstance3D = null
var _cuff_mesh: MeshInstance3D = null
var _hand_mesh: MeshInstance3D = null
var _thumb_mesh: MeshInstance3D = null
var _knuckle_mesh: MeshInstance3D = null
var _arm_palette_model: String = ""
var _arm_palette_colors: Dictionary = {
	"sleeve": COLOR_SLEEVE,
	"cuff": COLOR_CUFF,
	"skin": COLOR_SKIN,
	"skin_shade": COLOR_SKIN_SHADE,
}
var _item_anchor: Node3D = null
var _held_item_visual: Node3D = null
var _held_item_key: String = ""
var _equip_dip: float = 0.0
var _look_sway: Vector2 = Vector2.ZERO
var _vert_lag: float = 0.0
var _was_active: bool = false


func _ready() -> void:
	name = "FirstPersonHandView"
	visible = false
	_build_arm_rig()


func _build_arm_rig() -> void:
	if _swing_pivot != null:
		return
	_swing_pivot = Node3D.new()
	_swing_pivot.name = "SwingPivot"
	_swing_pivot.position = BASE_POS_BARE
	_swing_pivot.rotation_degrees = BASE_ROT_BARE_DEG
	add_child(_swing_pivot)

	_arm_root = Node3D.new()
	_arm_root.name = "RightArm"
	_swing_pivot.add_child(_arm_root)

	# Upper forearm sleeve (auto-synced to active hero.blueprint.json)
	_sleeve_mesh = _add_arm_box(_arm_root, "Sleeve", Vector3(0.062, 0.062, 0.135), Vector3(0.0, 0.0, 0.088), COLOR_SLEEVE)
	# Cuff band
	_cuff_mesh = _add_arm_box(_arm_root, "Cuff", Vector3(0.067, 0.067, 0.018), Vector3(0.0, 0.0, 0.016), COLOR_CUFF)
	# Forearm / hand block
	_hand_mesh = _add_arm_box(_arm_root, "Hand", Vector3(0.058, 0.058, 0.100), Vector3(0.0, 0.0, -0.042), COLOR_SKIN)
	# Voxel thumb on inner-top side so right-hand silhouette reads clearly
	_thumb_mesh = _add_arm_box(_arm_root, "Thumb", Vector3(0.020, 0.022, 0.042), Vector3(-0.031, 0.012, -0.048), COLOR_SKIN_SHADE)
	# Subtle knuckle crease line on leading edge
	_knuckle_mesh = _add_arm_box(_arm_root, "KnuckleShade", Vector3(0.050, 0.010, 0.005), Vector3(0.0, 0.004, -0.093), COLOR_SKIN_SHADE)

	_item_anchor = Node3D.new()
	_item_anchor.name = "HeldItemAnchor"
	_item_anchor.position = Vector3(-0.008, 0.018, -0.070)
	_swing_pivot.add_child(_item_anchor)
	refresh_arm_palette("hero")


func get_arm_palette() -> Dictionary:
	return _arm_palette_colors.duplicate()


func refresh_arm_palette(model_key: String = "hero") -> Dictionary:
	var clean_key := _normalize_key(model_key)
	if clean_key.is_empty():
		clean_key = "hero"
	_arm_palette_model = clean_key
	var palette := _resolve_arm_palette(clean_key)
	_arm_palette_colors = palette
	_apply_mesh_color(_sleeve_mesh, palette.get("sleeve", COLOR_SLEEVE))
	_apply_mesh_color(_cuff_mesh, palette.get("cuff", COLOR_CUFF))
	_apply_mesh_color(_hand_mesh, palette.get("skin", COLOR_SKIN))
	_apply_mesh_color(_thumb_mesh, palette.get("skin_shade", COLOR_SKIN_SHADE))
	_apply_mesh_color(_knuckle_mesh, palette.get("skin_shade", COLOR_SKIN_SHADE))
	return palette


static func _apply_mesh_color(mi: MeshInstance3D, col: Color) -> void:
	if mi == null or mi.mesh == null or not (mi.mesh is BoxMesh):
		return
	var bm := mi.mesh as BoxMesh
	if bm.material is StandardMaterial3D:
		(bm.material as StandardMaterial3D).albedo_color = col


static func _resolve_arm_palette(model_key: String) -> Dictionary:
	var fallback := {
		"sleeve": COLOR_SLEEVE,
		"cuff": COLOR_CUFF,
		"skin": COLOR_SKIN,
		"skin_shade": COLOR_SKIN_SHADE,
	}
	var bp_dict: Dictionary = {}
	for abs_path in _candidate_asset_paths("models/entities/%s.blueprint.json" % model_key):
		if FileAccess.file_exists(abs_path):
			var f := FileAccess.open(abs_path, FileAccess.READ)
			if f != null:
				var parsed = JSON.parse_string(f.get_as_text())
				f.close()
				if typeof(parsed) == TYPE_DICTIONARY:
					bp_dict = parsed as Dictionary
					break
	if bp_dict.is_empty():
		return fallback

	var parts_val = bp_dict.get("parts", [])
	if typeof(parts_val) != TYPE_ARRAY:
		return fallback
	var arm_boxes: Array = []
	var head_skin := COLOR_SKIN
	var found_head := false
	for part in parts_val:
		if typeof(part) != TYPE_DICTIONARY:
			continue
		var pname := str((part as Dictionary).get("name", ""))
		var boxes = (part as Dictionary).get("boxes", [])
		if typeof(boxes) != TYPE_ARRAY or (boxes as Array).is_empty():
			continue
		if pname == "ArmR" or (pname == "ArmL" and arm_boxes.is_empty()):
			arm_boxes = (boxes as Array).duplicate()
		elif pname == "Head" and not found_head:
			var first_head = (boxes as Array)[0]
			if typeof(first_head) == TYPE_DICTIONARY and first_head.has("color"):
				head_skin = Color.from_string(str(first_head["color"]), COLOR_SKIN)
				found_head = true
	if arm_boxes.is_empty():
		return fallback

	arm_boxes.sort_custom(func(a, b) -> bool:
		var ay := float(a["center"][1]) if (typeof(a) == TYPE_DICTIONARY and typeof(a.get("center", null)) == TYPE_ARRAY and (a["center"] as Array).size() >= 2) else 0.0
		var by := float(b["center"][1]) if (typeof(b) == TYPE_DICTIONARY and typeof(b.get("center", null)) == TYPE_ARRAY and (b["center"] as Array).size() >= 2) else 0.0
		return ay > by
	)

	var sleeve_col := Color.from_string(str(arm_boxes[0].get("color", "")), COLOR_SLEEVE)
	var cuff_col := COLOR_CUFF
	var skin_col := head_skin
	var skin_shade_col := skin_col.darkened(0.08)
	if arm_boxes.size() >= 3:
		cuff_col = Color.from_string(str(arm_boxes[1].get("color", "")), sleeve_col.darkened(0.10))
		skin_col = Color.from_string(str(arm_boxes[2].get("color", "")), head_skin)
		if arm_boxes.size() >= 4:
			skin_shade_col = Color.from_string(str(arm_boxes[3].get("color", "")), skin_col.darkened(0.08))
		else:
			skin_shade_col = skin_col.darkened(0.08)
	elif arm_boxes.size() == 2:
		cuff_col = Color.from_string(str(arm_boxes[1].get("color", "")), COLOR_CUFF)
	else:
		cuff_col = sleeve_col.darkened(0.14)

	return {
		"sleeve": sleeve_col,
		"cuff": cuff_col,
		"skin": skin_col,
		"skin_shade": skin_shade_col,
	}


static func _make_solid_material(col: Color, roughness: float = 0.86, metallic: float = 0.0, emission: Color = Color.BLACK, emission_energy: float = 0.0) -> StandardMaterial3D:
	var mat := StandardMaterial3D.new()
	mat.albedo_color = col
	mat.roughness = roughness
	mat.metallic = metallic
	if emission_energy > 0.0:
		mat.emission_enabled = true
		mat.emission = emission
		mat.emission_energy_multiplier = emission_energy
	return mat


static func _add_arm_box(parent: Node3D, box_name: String, box_size: Vector3, pos: Vector3, col: Color, roughness: float = 0.86, metallic: float = 0.0, emission: Color = Color.BLACK, emission_energy: float = 0.0) -> MeshInstance3D:
	var mi := MeshInstance3D.new()
	mi.name = box_name
	mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	var bm := BoxMesh.new()
	bm.size = box_size
	bm.material = _make_solid_material(col, roughness, metallic, emission, emission_energy)
	mi.mesh = bm
	mi.position = pos
	parent.add_child(mi)
	return mi


func get_held_item_key() -> String:
	return _held_item_key


func has_held_item_visual() -> bool:
	return _held_item_visual != null and is_instance_valid(_held_item_visual)


func add_look_sway(rel: Vector2) -> void:
	_look_sway.x = clampf(_look_sway.x - rel.x * 0.00018, -0.022, 0.022)
	_look_sway.y = clampf(_look_sway.y + rel.y * 0.00014, -0.018, 0.018)


func set_held_item(item_key: String, trigger_equip_dip: bool = true) -> void:
	var clean := _normalize_key(item_key)
	if clean == _held_item_key and (clean.is_empty() or has_held_item_visual()):
		return
	_held_item_key = clean
	if trigger_equip_dip:
		_equip_dip = maxf(_equip_dip, 0.11)
	_rebuild_held_item()


func _rebuild_held_item() -> void:
	if _held_item_visual != null and is_instance_valid(_held_item_visual):
		_held_item_visual.queue_free()
	_held_item_visual = null
	if _item_anchor == null or _held_item_key.is_empty():
		return

	var key := _held_item_key
	var item_meta := _get_item_meta(key)
	var raw_pb: Variant = item_meta.get("place_block", null)
	var place_block := str(raw_pb) if typeof(raw_pb) == TYPE_STRING else ""
	if place_block.is_empty() and _has_block_meta(key):
		place_block = key

	var holder := Node3D.new()
	holder.name = "HeldItem_%s" % key
	_item_anchor.add_child(holder)
	_held_item_visual = holder

	if key == "torch" or place_block == "torch":
		_build_torch_visual(holder)
	elif not place_block.is_empty():
		_build_block_visual(holder, place_block)
	elif key == "wood_sword" or key == "stone_sword":
		_build_sword_visual(holder, key == "stone_sword")
	elif key == "wood_pickaxe" or key == "stone_pickaxe":
		_build_pickaxe_visual(holder, key == "stone_pickaxe")
	elif key == "wood_axe" or key == "stone_axe":
		_build_axe_visual(holder, key == "stone_axe")
	elif key == "wood_shovel" or key == "stone_shovel":
		_build_shovel_visual(holder, key == "stone_shovel")
	elif key == "stick":
		_build_stick_visual(holder)
	else:
		var icon_tex := _load_item_icon_texture(key)
		if icon_tex != null:
			_build_icon_tool_visual(holder, key, item_meta, icon_tex)
		else:
			_build_fallback_item_visual(holder, key)


func _build_block_visual(parent: Node3D, block_key: String) -> void:
	var top_tex := _load_block_face_texture(block_key, "top")
	var side_tex := _load_block_face_texture(block_key, "side")
	if side_tex == null:
		side_tex = top_tex
	if top_tex == null:
		top_tex = side_tex

	var cube := Node3D.new()
	cube.name = "HeldBlockCube"
	cube.position = Vector3(-0.008, 0.036, -0.020)
	cube.rotation_degrees = Vector3(14.0, 42.0, -8.0)
	parent.add_child(cube)

	var s := 0.074
	if top_tex != null and side_tex != null and top_tex != side_tex:
		var mi := MeshInstance3D.new()
		mi.name = "BlockMesh"
		mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		mi.mesh = _build_two_material_cube_mesh(s, top_tex, side_tex)
		cube.add_child(mi)
	else:
		var mi := MeshInstance3D.new()
		mi.name = "BlockMesh"
		mi.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		var bm := BoxMesh.new()
		bm.size = Vector3(s, s, s)
		bm.material = _make_textured_material(side_tex, Color(0.75, 0.68, 0.56))
		mi.mesh = bm
		cube.add_child(mi)


static func _make_textured_material(tex: Texture2D, fallback_col: Color) -> StandardMaterial3D:
	var mat := StandardMaterial3D.new()
	mat.roughness = 0.88
	mat.texture_filter = BaseMaterial3D.TEXTURE_FILTER_NEAREST
	if tex != null:
		mat.albedo_texture = tex
	else:
		mat.albedo_color = fallback_col
	return mat


static func _build_two_material_cube_mesh(size: float, top_tex: Texture2D, side_tex: Texture2D) -> ArrayMesh:
	var h := size * 0.5
	var mesh := ArrayMesh.new()

	# Surface 0: Top (+Y) and Bottom (-Y)
	var st_top := SurfaceTool.new()
	st_top.begin(Mesh.PRIMITIVE_TRIANGLES)
	st_top.set_material(_make_textured_material(top_tex, Color(0.55, 0.72, 0.36)))
	_emit_quad(st_top, Vector3(-h, h, -h), Vector3(h, h, -h), Vector3(h, h, h), Vector3(-h, h, h), Vector3.UP)
	_emit_quad(st_top, Vector3(-h, -h, h), Vector3(h, -h, h), Vector3(h, -h, -h), Vector3(-h, -h, -h), Vector3.DOWN)
	st_top.commit(mesh)

	# Surface 1: 4 Sides
	var st_side := SurfaceTool.new()
	st_side.begin(Mesh.PRIMITIVE_TRIANGLES)
	st_side.set_material(_make_textured_material(side_tex, Color(0.60, 0.50, 0.38)))
	_emit_quad(st_side, Vector3(-h, h, h), Vector3(h, h, h), Vector3(h, -h, h), Vector3(-h, -h, h), Vector3.BACK)
	_emit_quad(st_side, Vector3(h, h, -h), Vector3(-h, h, -h), Vector3(-h, -h, -h), Vector3(h, -h, -h), Vector3.FORWARD)
	_emit_quad(st_side, Vector3(h, h, h), Vector3(h, h, -h), Vector3(h, -h, -h), Vector3(h, -h, h), Vector3.RIGHT)
	_emit_quad(st_side, Vector3(-h, h, -h), Vector3(-h, h, h), Vector3(-h, -h, h), Vector3(-h, -h, -h), Vector3.LEFT)
	st_side.commit(mesh)
	return mesh


static func _emit_quad(st: SurfaceTool, v0: Vector3, v1: Vector3, v2: Vector3, v3: Vector3, n: Vector3) -> void:
	st.set_normal(n)
	st.set_uv(Vector2(0.0, 0.0))
	st.add_vertex(v0)
	st.set_normal(n)
	st.set_uv(Vector2(1.0, 0.0))
	st.add_vertex(v1)
	st.set_normal(n)
	st.set_uv(Vector2(1.0, 1.0))
	st.add_vertex(v2)

	st.set_normal(n)
	st.set_uv(Vector2(0.0, 0.0))
	st.add_vertex(v0)
	st.set_normal(n)
	st.set_uv(Vector2(1.0, 1.0))
	st.add_vertex(v2)
	st.set_normal(n)
	st.set_uv(Vector2(0.0, 1.0))
	st.add_vertex(v3)


func _build_torch_visual(parent: Node3D) -> void:
	var torch_root := Node3D.new()
	torch_root.name = "HeldTorch"
	torch_root.position = Vector3(-0.008, 0.044, -0.015)
	torch_root.rotation_degrees = Vector3(14.0, 8.0, 6.0)
	parent.add_child(torch_root)
	_add_arm_box(torch_root, "TorchShaft", Vector3(0.018, 0.095, 0.018), Vector3(0.0, 0.0, 0.0), Color(0.49, 0.33, 0.19))
	_add_arm_box(torch_root, "TorchCoal", Vector3(0.020, 0.016, 0.020), Vector3(0.0, 0.050, 0.0), Color(0.18, 0.15, 0.13))
	_add_arm_box(torch_root, "TorchFlame", Vector3(0.022, 0.024, 0.022), Vector3(0.0, 0.064, 0.0), Color(1.0, 0.78, 0.28), 0.3, 0.0, Color(1.0, 0.62, 0.18), 2.2)


func _build_sword_visual(parent: Node3D, is_stone: bool) -> void:
	var sword := Node3D.new()
	sword.name = "HeldSword"
	sword.position = Vector3(-0.010, 0.042, -0.022)
	sword.rotation_degrees = Vector3(-28.0, 82.0, -14.0)
	parent.add_child(sword)
	var blade_col := Color(0.62, 0.65, 0.69) if is_stone else Color(0.70, 0.51, 0.30)
	var guard_col := Color(0.36, 0.33, 0.30) if is_stone else Color(0.42, 0.26, 0.14)
	_add_arm_box(sword, "Grip", Vector3(0.014, 0.040, 0.014), Vector3(0.0, -0.020, 0.0), Color(0.38, 0.24, 0.13))
	_add_arm_box(sword, "Pommel", Vector3(0.020, 0.014, 0.020), Vector3(0.0, -0.044, 0.0), guard_col)
	_add_arm_box(sword, "Crossguard", Vector3(0.056, 0.014, 0.018), Vector3(0.0, 0.004, 0.0), guard_col)
	_add_arm_box(sword, "Blade", Vector3(0.026, 0.118, 0.010), Vector3(0.0, 0.068, 0.0), blade_col, 0.55 if is_stone else 0.80, 0.15 if is_stone else 0.0)
	_add_arm_box(sword, "BladeTip", Vector3(0.016, 0.020, 0.009), Vector3(0.0, 0.134, 0.0), blade_col, 0.55 if is_stone else 0.80, 0.15 if is_stone else 0.0)


func _build_pickaxe_visual(parent: Node3D, is_stone: bool) -> void:
	var tool := Node3D.new()
	tool.name = "HeldPickaxe"
	tool.position = Vector3(-0.006, 0.044, -0.022)
	tool.rotation_degrees = Vector3(-24.0, 74.0, -12.0)
	parent.add_child(tool)
	var head_col := Color(0.64, 0.67, 0.72) if is_stone else Color(0.73, 0.53, 0.31)
	var rough := 0.55 if is_stone else 0.80
	var metal := 0.14 if is_stone else 0.0
	_add_arm_box(tool, "Handle", Vector3(0.015, 0.132, 0.015), Vector3(0.0, 0.036, 0.0), Color(0.45, 0.29, 0.16))
	_add_arm_box(tool, "HeadCenter", Vector3(0.022, 0.024, 0.024), Vector3(0.0, 0.104, 0.0), head_col, rough, metal)
	_add_arm_box(tool, "HeadFront", Vector3(0.018, 0.020, 0.048), Vector3(0.0, 0.098, -0.032), head_col, rough, metal)
	_add_arm_box(tool, "TipFront", Vector3(0.014, 0.022, 0.018), Vector3(0.0, 0.084, -0.056), head_col, rough, metal)
	_add_arm_box(tool, "HeadBack", Vector3(0.018, 0.020, 0.042), Vector3(0.0, 0.098, 0.030), head_col, rough, metal)
	_add_arm_box(tool, "TipBack", Vector3(0.014, 0.020, 0.016), Vector3(0.0, 0.086, 0.052), head_col, rough, metal)


func _build_axe_visual(parent: Node3D, is_stone: bool) -> void:
	var tool := Node3D.new()
	tool.name = "HeldAxe"
	tool.position = Vector3(-0.006, 0.044, -0.022)
	tool.rotation_degrees = Vector3(-24.0, 74.0, -12.0)
	parent.add_child(tool)
	var head_col := Color(0.64, 0.67, 0.72) if is_stone else Color(0.73, 0.53, 0.31)
	var rough := 0.55 if is_stone else 0.80
	var metal := 0.14 if is_stone else 0.0
	_add_arm_box(tool, "Handle", Vector3(0.015, 0.132, 0.015), Vector3(0.0, 0.036, 0.0), Color(0.45, 0.29, 0.16))
	_add_arm_box(tool, "HeadCollar", Vector3(0.022, 0.036, 0.026), Vector3(0.0, 0.098, -0.004), head_col, rough, metal)
	_add_arm_box(tool, "BladeBody", Vector3(0.014, 0.054, 0.042), Vector3(0.0, 0.090, -0.032), head_col, rough, metal)
	_add_arm_box(tool, "BladeEdge", Vector3(0.008, 0.060, 0.016), Vector3(0.0, 0.088, -0.054), head_col, rough, metal)


func _build_shovel_visual(parent: Node3D, is_stone: bool) -> void:
	var tool := Node3D.new()
	tool.name = "HeldShovel"
	tool.position = Vector3(-0.006, 0.044, -0.022)
	tool.rotation_degrees = Vector3(-22.0, 72.0, -12.0)
	parent.add_child(tool)
	var head_col := Color(0.64, 0.67, 0.72) if is_stone else Color(0.73, 0.53, 0.31)
	var rough := 0.55 if is_stone else 0.80
	var metal := 0.14 if is_stone else 0.0
	_add_arm_box(tool, "Handle", Vector3(0.014, 0.120, 0.014), Vector3(0.0, 0.028, 0.0), Color(0.45, 0.29, 0.16))
	_add_arm_box(tool, "Scoop", Vector3(0.042, 0.046, 0.012), Vector3(0.0, 0.104, 0.0), head_col, rough, metal)
	_add_arm_box(tool, "ScoopTip", Vector3(0.030, 0.016, 0.010), Vector3(0.0, 0.132, 0.0), head_col, rough, metal)


func _build_stick_visual(parent: Node3D) -> void:
	var stick := Node3D.new()
	stick.name = "HeldStick"
	stick.position = Vector3(-0.006, 0.040, -0.018)
	stick.rotation_degrees = Vector3(-20.0, 60.0, -10.0)
	parent.add_child(stick)
	_add_arm_box(stick, "StickRod", Vector3(0.014, 0.125, 0.014), Vector3(0.0, 0.032, 0.0), Color(0.55, 0.37, 0.20))


func _build_icon_tool_visual(parent: Node3D, item_key: String, item_meta: Dictionary, tex: Texture2D) -> void:
	var kind := str(item_meta.get("kind", ""))
	var is_tool := (kind == "tool" or kind == "weapon" or item_key == "stick")
	var pivot := Node3D.new()
	pivot.name = "HeldIconItem"
	if is_tool:
		pivot.position = Vector3(-0.006, 0.056, -0.022)
		pivot.rotation_degrees = Vector3(-12.0, 48.0, -14.0)
	else:
		pivot.position = Vector3(-0.008, 0.046, -0.018)
		pivot.rotation_degrees = Vector3(-8.0, -20.0, 8.0)
	parent.add_child(pivot)

	var psize := 0.0095 if is_tool else 0.0068
	for layer_idx in range(-1, 2):
		var spr := Sprite3D.new()
		spr.name = "IconLayer_%d" % (layer_idx + 1)
		spr.texture = tex
		spr.texture_filter = BaseMaterial3D.TEXTURE_FILTER_NEAREST
		spr.pixel_size = psize
		spr.double_sided = true
		spr.shaded = true
		spr.alpha_cut = SpriteBase3D.ALPHA_CUT_DISCARD
		spr.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		spr.position = Vector3(0.0, 0.0, float(layer_idx) * 0.0028)
		pivot.add_child(spr)


func _build_fallback_item_visual(parent: Node3D, item_key: String) -> void:
	var fallback := Node3D.new()
	fallback.name = "HeldFallbackItem"
	fallback.position = Vector3(-0.014, 0.030, -0.018)
	fallback.rotation_degrees = Vector3(-12.0, 28.0, -8.0)
	parent.add_child(fallback)
	match item_key:
		"coal":
			_add_arm_box(fallback, "CoalChunk", Vector3(0.052, 0.046, 0.052), Vector3.ZERO, Color(0.16, 0.16, 0.18), 0.65)
		"slime_gel":
			_add_arm_box(fallback, "SlimeGel", Vector3(0.056, 0.050, 0.056), Vector3.ZERO, Color(0.42, 0.82, 0.44), 0.35)
		"goblin_fang":
			_add_arm_box(fallback, "GoblinFang", Vector3(0.024, 0.064, 0.024), Vector3.ZERO, Color(0.92, 0.88, 0.78), 0.55)
		_:
			_add_arm_box(fallback, "ItemCube", Vector3(0.056, 0.056, 0.056), Vector3.ZERO, Color(0.76, 0.60, 0.38))


func update_view(
	delta: float,
	is_active: bool,
	idle_time: float,
	walk_phase: float,
	move_weight: float,
	is_sprinting: bool,
	is_sneaking: bool,
	swing_progress: float,
	is_eating: bool,
	vertical_velocity: float
) -> void:
	visible = is_active
	if not is_active:
		_was_active = false
		return
	if not _was_active:
		_was_active = true
		_equip_dip = 0.09
		_look_sway = Vector2.ZERO
		_vert_lag = 0.0
	if _swing_pivot == null:
		return

	var dt := maxf(delta, 0.0)
	_equip_dip = lerpf(_equip_dip, 0.0, 1.0 - exp(-14.0 * dt))
	_look_sway = _look_sway.lerp(Vector2.ZERO, 1.0 - exp(-12.0 * dt))
	var target_vert := clampf(-vertical_velocity * 0.0028, -0.024, 0.024)
	_vert_lag = lerpf(_vert_lag, target_vert, 1.0 - exp(-10.0 * dt))

	var has_item := not _held_item_key.is_empty()
	var base_pos := BASE_POS_HELD if has_item else BASE_POS_BARE
	var base_rot := BASE_ROT_HELD_DEG if has_item else BASE_ROT_BARE_DEG

	# Subtle idle breathing + Minecraft figure-8 walk bobbing
	var breathe_y := sin(idle_time * 1.85) * 0.0035
	var breathe_z := cos(idle_time * 1.35) * 0.0018
	var bob_scale := (0.45 if is_sneaking else (1.25 if is_sprinting else 1.0)) * clampf(move_weight, 0.0, 1.0)
	var bob_x := cos(walk_phase) * 0.011 * bob_scale
	var bob_y := -absf(sin(walk_phase)) * 0.009 * bob_scale
	var bob_roll := sin(walk_phase) * 2.2 * bob_scale

	var pos := base_pos + Vector3(
		bob_x + _look_sway.x,
		breathe_y + bob_y + _look_sway.y + _vert_lag - _equip_dip,
		breathe_z
	)
	var rot_deg := base_rot + Vector3(_look_sway.y * 160.0, _look_sway.x * 180.0, bob_roll)

	if is_eating:
		var chew := sin(idle_time * 26.0)
		pos += Vector3(-0.095, 0.068 + chew * 0.010, -0.015)
		rot_deg += Vector3(14.0 + chew * 6.0, 22.0, 18.0)
	elif swing_progress > 0.0:
		var p := clampf(swing_progress, 0.0, 1.0)
		var arc := sin(p * PI)
		var punch := sin(sqrt(p) * PI)
		pos += Vector3(-0.075 * punch, 0.032 * arc - 0.024 * punch, -0.052 * punch)
		rot_deg += Vector3(-38.0 * punch, 26.0 * arc, 28.0 * punch)

	_swing_pivot.position = pos
	_swing_pivot.rotation_degrees = rot_deg


static func _normalize_key(raw_key: String) -> String:
	var k := raw_key.strip_edges()
	if k.is_empty():
		return ""
	var colon := k.rfind(":")
	return k.substr(colon + 1) if colon >= 0 else k


static func _ensure_metadata_loaded() -> void:
	if not _items_meta_loaded:
		_items_meta_loaded = true
		for path in _candidate_data_paths("items.json"):
			if FileAccess.file_exists(path):
				var f := FileAccess.open(path, FileAccess.READ)
				if f != null:
					var parsed = JSON.parse_string(f.get_as_text())
					f.close()
					if typeof(parsed) == TYPE_ARRAY:
						for entry in parsed:
							if typeof(entry) == TYPE_DICTIONARY and entry.has("key"):
								var k := _normalize_key(str(entry["key"]))
								_items_meta[k] = entry
				break
	if not _blocks_meta_loaded:
		_blocks_meta_loaded = true
		for path in _candidate_data_paths("blocks.json"):
			if FileAccess.file_exists(path):
				var f := FileAccess.open(path, FileAccess.READ)
				if f != null:
					var parsed = JSON.parse_string(f.get_as_text())
					f.close()
					if typeof(parsed) == TYPE_ARRAY:
						for entry in parsed:
							if typeof(entry) == TYPE_DICTIONARY and entry.has("key"):
								var k := _normalize_key(str(entry["key"]))
								_blocks_meta[k] = entry
				break


static func _candidate_data_paths(filename: String) -> Array[String]:
	var out: Array[String] = []
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	if not env_proj.is_empty():
		out.append(env_proj.path_join(filename))
	var exe_dir := OS.get_executable_path().get_base_dir()
	if not exe_dir.is_empty():
		out.append(exe_dir.path_join("game_data").path_join(filename))
	out.append(ProjectSettings.globalize_path("res://game_data/" + filename))
	out.append(ProjectSettings.globalize_path("res://../data/" + filename))
	return out


static func _candidate_asset_paths(rel_path: String) -> Array[String]:
	var out: Array[String] = []
	var env_proj := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges()
	if not env_proj.is_empty():
		out.append(env_proj.path_join("assets").path_join(rel_path))
	var exe_dir := OS.get_executable_path().get_base_dir()
	if not exe_dir.is_empty():
		out.append(exe_dir.path_join("game_data/assets").path_join(rel_path))
	out.append(ProjectSettings.globalize_path("res://game_data/assets/" + rel_path))
	out.append(ProjectSettings.globalize_path("res://../assets/" + rel_path))
	return out


static func _get_item_meta(item_key: String) -> Dictionary:
	_ensure_metadata_loaded()
	return _items_meta.get(item_key, {})


static func _has_block_meta(block_key: String) -> bool:
	_ensure_metadata_loaded()
	return _blocks_meta.has(block_key)


static func _load_texture_cached(rel_path: String) -> Texture2D:
	var cache_key := OS.get_environment("EVERYONES_GAME_PROJECT_DIR").strip_edges() + "|" + rel_path
	if _texture_cache.has(cache_key):
		return _texture_cache[cache_key]
	for abs_path in _candidate_asset_paths(rel_path):
		if FileAccess.file_exists(abs_path):
			var img := Image.load_from_file(abs_path)
			if img != null:
				var tex := ImageTexture.create_from_image(img)
				_texture_cache[cache_key] = tex
				return tex
	_texture_cache[cache_key] = null
	return null


static func _load_item_icon_texture(item_key: String) -> Texture2D:
	return _load_texture_cached("icons/items/%s.png" % item_key)


static func _load_block_face_texture(block_key: String, face: String) -> Texture2D:
	_ensure_metadata_loaded()
	var bmeta: Dictionary = _blocks_meta.get(block_key, {})
	var tex_dict = bmeta.get("textures", {})
	if typeof(tex_dict) == TYPE_DICTIONARY:
		var tname := str((tex_dict as Dictionary).get(face, ""))
		if not tname.is_empty():
			var tex := _load_texture_cached("textures/blocks/%s.png" % tname)
			if tex != null:
				return tex
	return _load_texture_cached("textures/blocks/%s.png" % block_key)
