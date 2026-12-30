#!/usr/bin/env python3
"""Headless Blender 5.3+ script to build voxel character .glb models or normalize external .glb/.obj/.fbx meshes."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Vector


def _clear_scene() -> None:
    bpy.ops.wm.read_factory_settings(use_empty=True)


def _hex_to_rgba(hex_color: str) -> tuple[float, float, float, float]:
    s = hex_color.strip().lstrip("#")
    if len(s) == 3:
        s = "".join(c * 2 for c in s)
    if len(s) != 6:
        return (0.8, 0.8, 0.8, 1.0)
    r = int(s[0:2], 16) / 255.0
    g = int(s[2:4], 16) / 255.0
    b = int(s[4:6], 16) / 255.0
    # Convert sRGB to linear for Principled BSDF
    def to_lin(c: float) -> float:
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4

    return (to_lin(r), to_lin(g), to_lin(b), 1.0)


def _resolve_texture_path(texture_root: Path | None, tex_ref: str, textures_map: dict[str, str]) -> Path:
    ref = textures_map.get(tex_ref, tex_ref).strip()
    if not ref:
        raise ValueError("Empty texture reference")
    rel = Path(ref)
    if rel.is_absolute() or ".." in rel.parts:
        raise ValueError(f"Unsafe texture path: {ref}")
    if texture_root is None:
        raise ValueError(f"Cannot resolve texture '{ref}' without texture_root")
    root_resolved = texture_root.resolve()
    candidate = (root_resolved / rel).resolve()
    if not candidate.is_relative_to(root_resolved):
        raise ValueError(f"Texture path escapes root: {ref}")
    if not candidate.is_file():
        raise FileNotFoundError(f"Texture file not found: {candidate}")
    return candidate


def _get_image_size(img_path: Path) -> tuple[int, int]:
    img = bpy.data.images.load(str(img_path), check_existing=True)
    w, h = int(img.size[0]), int(img.size[1])
    return max(1, w), max(1, h)


def _normalize_uv_rect(
    uv: list[Any] | None,
    uv_pixels: list[Any] | None,
    tex_path: Path | None,
) -> tuple[float, float, float, float]:
    if uv is not None:
        if len(uv) != 4:
            raise ValueError(f"Invalid uv rect: {uv}")
        return (float(uv[0]), float(uv[1]), float(uv[2]), float(uv[3]))
    if uv_pixels is not None:
        if len(uv_pixels) != 4:
            raise ValueError(f"Invalid uv_pixels rect: {uv_pixels}")
        if tex_path is None:
            raise ValueError("uv_pixels requires a texture")
        w, h = _get_image_size(tex_path)
        px, py, pw, ph = [float(v) for v in uv_pixels]
        return (px / w, py / h, (px + pw) / w, (py + ph) / h)
    return (0.0, 0.0, 1.0, 1.0)


def _resolve_box_faces(
    box: dict[str, Any],
    textures_map: dict[str, str],
    texture_root: Path | None,
) -> list[dict[str, Any]]:
    c = box.get("center") or [0.0, 0.0, 0.0]
    s = box.get("size") or [0.2, 0.2, 0.2]
    cx, cy, cz = float(c[0]), float(c[1]), float(c[2])
    hx, hy, hz = float(s[0]) * 0.5, float(s[1]) * 0.5, float(s[2]) * 0.5
    x0, x1 = cx - hx, cx + hx
    y0, y1 = cy - hy, cy + hy
    z0, z1 = cz - hz, cz + hz

    canonical_faces = [
        ("front", [(x0, y0, z1), (x1, y0, z1), (x1, y1, z1), (x0, y1, z1)]),
        ("back", [(x1, y0, z0), (x0, y0, z0), (x0, y1, z0), (x1, y1, z0)]),
        ("right", [(x1, y0, z1), (x1, y0, z0), (x1, y1, z0), (x1, y1, z1)]),
        ("left", [(x0, y0, z0), (x0, y0, z1), (x0, y1, z1), (x0, y1, z0)]),
        ("top", [(x0, y1, z1), (x1, y1, z1), (x1, y1, z0), (x0, y1, z0)]),
        ("bottom", [(x0, y0, z0), (x1, y0, z0), (x1, y0, z1), (x0, y0, z1)]),
    ]

    box_tex = box.get("texture")
    box_uv = box.get("uv")
    box_uv_px = box.get("uv_pixels")
    uv_map = box.get("uv_map") if isinstance(box.get("uv_map"), dict) else {}
    uv_px_map = box.get("uv_pixels_map") if isinstance(box.get("uv_pixels_map"), dict) else {}
    face_textures = box.get("textures") if isinstance(box.get("textures"), dict) else {}

    resolved: list[dict[str, Any]] = []
    for fname, corners in canonical_faces:
        tex_ref = box_tex
        f_uv = uv_map.get(fname, box_uv)
        f_uv_px = uv_px_map.get(fname, box_uv_px)

        spec = face_textures.get(fname, face_textures.get("all"))
        if isinstance(spec, str):
            tex_ref = spec
        elif isinstance(spec, dict):
            if spec.get("texture"):
                tex_ref = spec.get("texture")
            if spec.get("uv") is not None:
                f_uv = spec.get("uv")
            if spec.get("uv_pixels") is not None:
                f_uv_px = spec.get("uv_pixels")

        tex_path: Path | None = None
        if isinstance(tex_ref, str) and tex_ref.strip():
            tex_path = _resolve_texture_path(texture_root, tex_ref, textures_map)
        uv_rect = _normalize_uv_rect(f_uv, f_uv_px, tex_path)
        resolved.append({"name": fname, "corners": corners, "texture_path": tex_path, "uv": uv_rect})
    return resolved


def _get_or_create_material(
    cache: dict[tuple[str, float, str, float, str], bpy.types.Material],
    color_hex: str,
    roughness: float = 0.85,
    emission_hex: str = "",
    emission_strength: float = 0.0,
    texture_path: Path | None = None,
) -> bpy.types.Material:
    tex_key = str(texture_path.resolve()) if texture_path is not None else ""
    key = (color_hex.lower(), round(roughness, 3), emission_hex.lower(), round(emission_strength, 3), tex_key)
    if key in cache:
        return cache[key]
    mat = bpy.data.materials.new(name=f"VoxelMat_{len(cache)}")
    if mat.node_tree is None:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
        if texture_path is not None:
            tex_node = mat.node_tree.nodes.new("ShaderNodeTexImage")
            tex_node.image = bpy.data.images.load(str(texture_path), check_existing=True)
            tex_node.interpolation = "Closest"
            tex_node.extension = "EXTEND"
            mat.node_tree.links.new(tex_node.outputs["Color"], bsdf.inputs["Base Color"])
        else:
            bsdf.inputs["Base Color"].default_value = _hex_to_rgba(color_hex)
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = roughness
        if "Metallic" in bsdf.inputs:
            bsdf.inputs["Metallic"].default_value = 0.0
        if emission_strength > 0.0 and emission_hex:
            if "Emission Color" in bsdf.inputs:
                bsdf.inputs["Emission Color"].default_value = _hex_to_rgba(emission_hex)
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = emission_strength
    cache[key] = mat
    return mat


def _is_exported_scene_obj(obj: Any) -> bool:
    """Exclude Blender glTF importer helper objects (e.g. custom bone Icosphere in glTF_not_exported)."""
    for col in getattr(obj, "users_collection", ()):
        if col.name == "glTF_not_exported":
            return False
    return True


def _scene_mesh_stats() -> tuple[int, int, list[float], list[str]]:
    tris = 0
    verts = 0
    part_names: list[str] = []
    min_v = Vector((1e9, 1e9, 1e9))
    max_v = Vector((-1e9, -1e9, -1e9))
    found = False

    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH" or not _is_exported_scene_obj(obj):
            continue
        part_names.append(obj.name)
        eval_obj = obj.evaluated_get(depsgraph)
        mesh = eval_obj.to_mesh()
        mesh.calc_loop_triangles()
        verts += len(mesh.vertices)
        tris += len(mesh.loop_triangles)
        for v in mesh.vertices:
            wco = obj.matrix_world @ v.co
            min_v.x = min(min_v.x, wco.x)
            min_v.y = min(min_v.y, wco.y)
            min_v.z = min(min_v.z, wco.z)
            max_v.x = max(max_v.x, wco.x)
            max_v.y = max(max_v.y, wco.y)
            max_v.z = max(max_v.z, wco.z)
            found = True
        eval_obj.to_mesh_clear()

    dims = [
        round(max_v.x - min_v.x, 4) if found else 0.0,
        round(max_v.y - min_v.y, 4) if found else 0.0,
        round(max_v.z - min_v.z, 4) if found else 0.0,
    ]
    return tris, verts, dims, sorted(part_names)


def _export_glb(output_path: Path, preserve_rig: bool = False) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    export_kwargs: dict[str, Any] = {
        "filepath": str(output_path),
        "export_format": "GLB",
        "export_texcoords": True,
        "export_normals": True,
        "export_draco_mesh_compression_enable": False,
        "export_materials": "EXPORT",
        "export_yup": True,
    }
    if preserve_rig:
        export_kwargs["export_animations"] = True
        export_kwargs["export_skins"] = True
        export_kwargs["export_apply"] = False
    else:
        export_kwargs["export_animations"] = False
        export_kwargs["export_skins"] = False
        export_kwargs["export_apply"] = True
    bpy.ops.export_scene.gltf(**export_kwargs)


def _add_box_to_mesh(
    bm: Any,
    uv_layer: Any,
    faces: list[dict[str, Any]],
    pivot: tuple[float, float, float],
    mat_indices: list[int],
) -> None:
    px, py, pz = pivot
    for face_spec, mat_idx in zip(faces, mat_indices):
        verts = []
        for vx, vy, vz in face_spec["corners"]:
            lx, ly, lz = vx - px, vy - py, vz - pz
            # Blueprint Y-up -> Blender Z-up: (x, y, z) -> (x, -z, y)
            verts.append(bm.verts.new((lx, -lz, ly)))
        face = bm.faces.new(verts)
        face.material_index = mat_idx
        u0, v0, u1, v1 = face_spec["uv"]
        loop_uvs = [(u0, 1.0 - v1), (u1, 1.0 - v1), (u1, 1.0 - v0), (u0, 1.0 - v0)]
        for loop, uv_coord in zip(face.loops, loop_uvs):
            loop[uv_layer].uv = uv_coord


def cmd_build(blueprint_path: Path, output_path: Path, texture_root: Path | None = None) -> None:
    import bmesh

    bp = json.loads(blueprint_path.read_text(encoding="utf-8"))
    tex_root = texture_root if texture_root is not None else blueprint_path.parent
    raw_textures = bp.get("textures")
    textures_map: dict[str, str] = (
        {str(k): str(v) for k, v in raw_textures.items()} if isinstance(raw_textures, dict) else {}
    )
    _clear_scene()

    root_obj = bpy.data.objects.new("Root", None)
    bpy.context.collection.objects.link(root_obj)

    mat_cache: dict[tuple[str, float, str, float, str], bpy.types.Material] = {}
    parts = bp.get("parts") or []
    created_objs: dict[str, bpy.types.Object] = {"Root": root_obj}

    for part in parts:
        name = str(part.get("name", "Part"))
        pivot = part.get("pivot") or [0.0, 0.0, 0.0]
        px, py, pz = float(pivot[0]), float(pivot[1]), float(pivot[2])
        # Blueprint Y-up -> Blender Z-up
        bl_pivot = (px, -pz, py)

        mesh = bpy.data.meshes.new(f"{name}_Mesh")
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.collection.objects.link(obj)
        obj.location = bl_pivot
        parent_name = str(part.get("parent") or "Root")
        obj.parent = created_objs.get(parent_name, root_obj)
        created_objs[name] = obj

        bm = bmesh.new()
        uv_layer = bm.loops.layers.uv.verify()
        part_mats: list[bpy.types.Material] = []
        mat_to_idx: dict[bpy.types.Material, int] = {}

        for box in part.get("boxes") or []:
            col = str(box.get("color") or "#CCCCCC")
            rough = float(box.get("roughness", 0.85))
            em_col = str(box.get("emission") or "")
            em_str = float(box.get("emission_strength", 0.0))
            faces = _resolve_box_faces(box, textures_map, tex_root)
            face_mat_indices: list[int] = []
            for fspec in faces:
                mat = _get_or_create_material(
                    mat_cache, col, rough, em_col, em_str, texture_path=fspec["texture_path"]
                )
                if mat not in mat_to_idx:
                    mat_to_idx[mat] = len(part_mats)
                    part_mats.append(mat)
                face_mat_indices.append(mat_to_idx[mat])
            _add_box_to_mesh(bm, uv_layer, faces, (px, py, pz), face_mat_indices)

        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(mesh)
        bm.free()

        for m in part_mats:
            mesh.materials.append(m)
        for poly in mesh.polygons:
            poly.use_smooth = False

    _export_glb(output_path)
    tris, verts, dims, part_names = _scene_mesh_stats()
    size_bytes = output_path.stat().st_size if output_path.is_file() else 0
    print(
        "EG3D_JSON:"
        + json.dumps(
            {
                "ok": True,
                "triangles": tris,
                "vertices": verts,
                "dimensions": dims,
                "parts": part_names,
                "file_size_bytes": size_bytes,
            }
        )
    )


def cmd_normalize(
    input_path: Path,
    output_path: Path,
    target_height: float,
    target_tris: int,
    yaw_deg: float,
    voxel_size: float = 0.0,
    preserve_rig: str = "auto",
) -> None:
    if preserve_rig not in {"auto", "always", "never"}:
        raise ValueError(f"Unsupported preserve_rig mode: {preserve_rig}")

    _clear_scene()
    ext = input_path.suffix.lower()
    if ext in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=str(input_path))
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=str(input_path))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(input_path))
    else:
        raise ValueError(f"Unsupported 3D format: {ext}")

    mesh_objs = [o for o in bpy.context.scene.objects if o.type == "MESH" and _is_exported_scene_obj(o)]
    if not mesh_objs:
        raise RuntimeError("Imported 3D file contains no mesh objects")

    armature_objs = [o for o in bpy.context.scene.objects if o.type == "ARMATURE" and _is_exported_scene_obj(o)]
    has_armature = len(armature_objs) > 0
    bone_count = sum(len(a.data.bones) for a in armature_objs)
    animation_names = sorted(a.name for a in bpy.data.actions)
    animation_count = len(animation_names)
    rig_preserved = (preserve_rig == "always") or (
        preserve_rig == "auto" and (has_armature or animation_count > 0)
    )

    root_objs = [o for o in bpy.context.scene.objects if o.parent is None and _is_exported_scene_obj(o)]
    if abs(yaw_deg) > 1e-4:
        rad = math.radians(yaw_deg)
        for o in root_objs:
            o.rotation_euler.z += rad
        bpy.context.view_layer.update()

    # Compute world bounds in Blender Z-up
    min_v = Vector((1e9, 1e9, 1e9))
    max_v = Vector((-1e9, -1e9, -1e9))
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for o in mesh_objs:
        eo = o.evaluated_get(depsgraph)
        m = eo.to_mesh()
        for v in m.vertices:
            wco = o.matrix_world @ v.co
            min_v.x = min(min_v.x, wco.x)
            min_v.y = min(min_v.y, wco.y)
            min_v.z = min(min_v.z, wco.z)
            max_v.x = max(max_v.x, wco.x)
            max_v.y = max(max_v.y, wco.y)
            max_v.z = max(max_v.z, wco.z)
        eo.to_mesh_clear()

    cur_h = max(1e-4, max_v.z - min_v.z)
    scale = (target_height / cur_h) if target_height > 0 else 1.0
    cx = (min_v.x + max_v.x) * 0.5
    cy = (min_v.y + max_v.y) * 0.5
    cz = min_v.z

    norm_root = bpy.data.objects.new("NormalizedRoot", None)
    bpy.context.collection.objects.link(norm_root)
    for o in root_objs:
        o.parent = norm_root

    norm_root.scale = (scale, scale, scale)
    norm_root.location = (-cx * scale, -cy * scale, -cz * scale)
    bpy.context.view_layer.update()

    if not rig_preserved:
        if voxel_size > 0.0:
            depth = max(3, min(7, int(round(math.log2(max(1.0, target_height / voxel_size))))))
            for o in mesh_objs:
                rem = o.modifiers.new(name="VoxelBlocks", type="REMESH")
                rem.mode = "BLOCKS"
                rem.octree_depth = depth
                rem.use_remove_disconnected = False

        if target_tris > 0:
            cur_tris, _, _, _ = _scene_mesh_stats()
            if cur_tris > target_tris:
                ratio = max(0.05, float(target_tris) / float(cur_tris))
                for o in mesh_objs:
                    mod = o.modifiers.new(name="Decimate", type="DECIMATE")
                    mod.ratio = ratio

    _export_glb(output_path, preserve_rig=rig_preserved)
    tris, verts, dims, part_names = _scene_mesh_stats()
    size_bytes = output_path.stat().st_size if output_path.is_file() else 0
    height_m = round(float(dims[2]), 4) if len(dims) >= 3 else 0.0
    print(
        "EG3D_JSON:"
        + json.dumps(
            {
                "ok": True,
                "triangles": tris,
                "triangle_count": tris,
                "vertices": verts,
                "dimensions": dims,
                "height_m": height_m,
                "parts": part_names,
                "file_size_bytes": size_bytes,
                "has_armature": has_armature,
                "bone_count": bone_count,
                "animation_count": animation_count,
                "animations": animation_names if rig_preserved else [],
                "rig_preserved": rig_preserved,
            }
        )
    )


def main() -> int:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = argv[1:]

    if not argv:
        raise SystemExit("Expected subcommand: build or normalize")

    mode = argv[0]
    if mode == "build":
        tex_root = Path(argv[3]) if len(argv) > 3 and argv[3] else None
        cmd_build(Path(argv[1]), Path(argv[2]), texture_root=tex_root)
    elif mode == "normalize":
        preserve_rig = "auto"
        pos_args: list[str] = []
        i = 1
        while i < len(argv):
            if argv[i] == "--preserve-rig" and i + 1 < len(argv):
                preserve_rig = argv[i + 1]
                i += 2
            else:
                pos_args.append(argv[i])
                i += 1
        vox_sz = float(pos_args[5]) if len(pos_args) > 5 and pos_args[5] else 0.0
        if len(pos_args) > 6 and pos_args[6]:
            preserve_rig = pos_args[6]
        cmd_normalize(
            Path(pos_args[0]),
            Path(pos_args[1]),
            target_height=float(pos_args[2]),
            target_tris=int(pos_args[3]),
            yaw_deg=float(pos_args[4]),
            voxel_size=vox_sz,
            preserve_rig=preserve_rig,
        )
    else:
        raise SystemExit(f"Unknown mode: {mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
