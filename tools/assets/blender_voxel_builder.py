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


def _get_or_create_material(
    cache: dict[tuple[str, float, str, float], bpy.types.Material],
    color_hex: str,
    roughness: float = 0.85,
    emission_hex: str = "",
    emission_strength: float = 0.0,
) -> bpy.types.Material:
    key = (color_hex.lower(), round(roughness, 3), emission_hex.lower(), round(emission_strength, 3))
    if key in cache:
        return cache[key]
    mat = bpy.data.materials.new(name=f"VoxelMat_{len(cache)}")
    if mat.node_tree is None:
        mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is not None:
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


def _scene_mesh_stats() -> tuple[int, int, list[float], list[str]]:
    tris = 0
    verts = 0
    part_names: list[str] = []
    min_v = Vector((1e9, 1e9, 1e9))
    max_v = Vector((-1e9, -1e9, -1e9))
    found = False

    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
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


def _export_glb(output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    bpy.ops.export_scene.gltf(
        filepath=str(output_path),
        export_format="GLB",
        export_texcoords=True,
        export_normals=True,
        export_draco_mesh_compression_enable=False,
        export_materials="EXPORT",
        export_yup=True,
        export_apply=True,
    )


def _add_box_to_mesh(
    bm: Any,
    center: tuple[float, float, float],
    size: tuple[float, float, float],
    mat_idx: int,
) -> None:
    import bmesh
    from mathutils import Matrix

    # Blueprint uses Y-up (glTF convention). Blender scene is Z-up; glTF exporter with export_yup=True
    # maps Blender (X, Y, Z) -> glTF (X, Z, -Y), so we map blueprint (x, y, z) -> Blender (x, -z, y).
    bx, by, bz = center[0], -center[2], center[1]
    sx, sy, sz = size[0], size[2], size[1]
    mat = Matrix.Translation((bx, by, bz)) @ Matrix.Diagonal((sx, sy, sz, 1.0))
    ret = bmesh.ops.create_cube(bm, size=1.0, matrix=mat)
    for v in ret["verts"]:
        for f in v.link_faces:
            f.material_index = mat_idx


def cmd_build(blueprint_path: Path, output_path: Path) -> None:
    import bmesh

    bp = json.loads(blueprint_path.read_text(encoding="utf-8"))
    _clear_scene()

    root_obj = bpy.data.objects.new("Root", None)
    bpy.context.collection.objects.link(root_obj)

    mat_cache: dict[tuple[str, float, str, float], bpy.types.Material] = {}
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
        part_mats: list[bpy.types.Material] = []
        mat_to_idx: dict[bpy.types.Material, int] = {}

        for box in part.get("boxes") or []:
            c = box.get("center") or [0.0, 0.0, 0.0]
            s = box.get("size") or [0.2, 0.2, 0.2]
            col = str(box.get("color") or "#CCCCCC")
            rough = float(box.get("roughness", 0.85))
            em_col = str(box.get("emission") or "")
            em_str = float(box.get("emission_strength", 0.0))
            mat = _get_or_create_material(mat_cache, col, rough, em_col, em_str)
            if mat not in mat_to_idx:
                mat_to_idx[mat] = len(part_mats)
                part_mats.append(mat)
            # Local offset relative to part pivot
            lc = (float(c[0]) - px, float(c[1]) - py, float(c[2]) - pz)
            _add_box_to_mesh(bm, lc, (float(s[0]), float(s[1]), float(s[2])), mat_to_idx[mat])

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
) -> None:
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

    mesh_objs = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not mesh_objs:
        raise RuntimeError("Imported 3D file contains no mesh objects")

    root_objs = [o for o in bpy.context.scene.objects if o.parent is None]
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

    if target_tris > 0:
        cur_tris, _, _, _ = _scene_mesh_stats()
        if cur_tris > target_tris:
            ratio = max(0.05, float(target_tris) / float(cur_tris))
            for o in mesh_objs:
                mod = o.modifiers.new(name="Decimate", type="DECIMATE")
                mod.ratio = ratio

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
        cmd_build(Path(argv[1]), Path(argv[2]))
    elif mode == "normalize":
        cmd_normalize(
            Path(argv[1]),
            Path(argv[2]),
            target_height=float(argv[3]),
            target_tris=int(argv[4]),
            yaw_deg=float(argv[5]),
        )
    else:
        raise SystemExit(f"Unknown mode: {mode}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
