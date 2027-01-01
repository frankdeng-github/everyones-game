#!/usr/bin/env python3
"""Headless Blender 5.3+ script to build voxel character .glb models or normalize external .glb/.obj/.fbx meshes."""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path
from typing import Any

import bpy
from mathutils import Euler, Matrix, Vector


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
    cache: dict[tuple[str, float, float, str, float, str], bpy.types.Material],
    color_hex: str,
    roughness: float = 0.85,
    metallic: float = 0.0,
    emission_hex: str = "",
    emission_strength: float = 0.0,
    texture_path: Path | None = None,
) -> bpy.types.Material:
    tex_key = str(texture_path.resolve()) if texture_path is not None else ""
    key = (
        color_hex.lower(),
        round(roughness, 3),
        round(metallic, 3),
        emission_hex.lower(),
        round(emission_strength, 3),
        tex_key,
    )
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
            bsdf.inputs["Roughness"].default_value = max(0.0, min(1.0, roughness))
        if "Metallic" in bsdf.inputs:
            bsdf.inputs["Metallic"].default_value = max(0.0, min(1.0, metallic))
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


_GLTF_TO_BL_BASIS = Matrix(((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)))
_BL_TO_GLTF_BASIS = _GLTF_TO_BL_BASIS.transposed()


def _blueprint_rot_matrix_bl(rot_deg: list[Any] | tuple[Any, ...] | None) -> Matrix:
    if not rot_deg or len(rot_deg) < 3:
        return Matrix.Identity(3)
    rx, ry, rz = float(rot_deg[0]), float(rot_deg[1]), float(rot_deg[2])
    if abs(rx) < 1e-6 and abs(ry) < 1e-6 and abs(rz) < 1e-6:
        return Matrix.Identity(3)
    r_gltf = Euler((math.radians(rx), math.radians(ry), math.radians(rz)), "XYZ").to_matrix()
    return _GLTF_TO_BL_BASIS @ r_gltf @ _BL_TO_GLTF_BASIS


def _add_box_to_mesh(
    bm: Any,
    uv_layer: Any,
    faces: list[dict[str, Any]],
    pivot: tuple[float, float, float],
    mat_indices: list[int],
    center: tuple[float, float, float] | None = None,
    rot_deg: list[Any] | tuple[Any, ...] | None = None,
) -> None:
    px, py, pz = pivot
    has_rot = bool(rot_deg and len(rot_deg) >= 3 and any(abs(float(v)) > 1e-6 for v in rot_deg[:3]))
    r_gltf = (
        Euler((math.radians(float(rot_deg[0])), math.radians(float(rot_deg[1])), math.radians(float(rot_deg[2]))), "XYZ").to_matrix()
        if has_rot
        else None
    )
    cx, cy, cz = center if center is not None else (0.0, 0.0, 0.0)
    for face_spec, mat_idx in zip(faces, mat_indices):
        verts = []
        for vx, vy, vz in face_spec["corners"]:
            if r_gltf is not None:
                v_rot = r_gltf @ Vector((vx - cx, vy - cy, vz - cz))
                vx, vy, vz = v_rot.x + cx, v_rot.y + cy, v_rot.z + cz
            lx, ly, lz = vx - px, vy - py, vz - pz
            # Blueprint Y-up -> Blender Z-up: (x, y, z) -> (x, -z, y)
            verts.append(bm.verts.new((lx, -lz, ly)))
        face = bm.faces.new(verts)
        face.material_index = mat_idx
        face.smooth = False
        u0, v0, u1, v1 = face_spec["uv"]
        loop_uvs = [(u0, 1.0 - v1), (u1, 1.0 - v1), (u1, 1.0 - v0), (u0, 1.0 - v0)]
        for loop, uv_coord in zip(face.loops, loop_uvs):
            loop[uv_layer].uv = uv_coord


def _add_primitive_to_mesh(
    bm: Any,
    uv_layer: Any,
    box: dict[str, Any],
    pivot: tuple[float, float, float],
    mat_idx: int,
    default_bevel: float = 0.0,
    default_bevel_segments: int = 1,
) -> None:
    import bmesh

    shape = str(box.get("shape") or "box").strip().lower()
    c = box.get("center") or [0.0, 0.0, 0.0]
    s = box.get("size") or [0.2, 0.2, 0.2]
    cx, cy, cz = float(c[0]), float(c[1]), float(c[2])
    sx, sy, sz = max(1e-4, float(s[0])), max(1e-4, float(s[1])), max(1e-4, float(s[2]))
    px, py, pz = pivot
    top_scale = box.get("top_scale")
    bevel = float(box.get("bevel", default_bevel if shape == "box" else 0.0) or 0.0)
    bevel_segments = max(1, min(4, int(box.get("bevel_segments", default_bevel_segments) or 1)))
    segments = max(5, min(24, int(box.get("segments", 8) or 8)))
    smooth = bool(box.get("smooth", False))
    rot_mat = _blueprint_rot_matrix_bl(box.get("rotation_deg"))
    # Center offset in Blender Z-up space: (x, -z, y)
    offset_bl = Vector((cx - px, -(cz - pz), cy - py))

    temp_bm = bmesh.new()
    try:
        if shape == "cylinder":
            ts = float(top_scale) if top_scale is not None else 1.0
            ts = max(0.0, min(2.5, ts))
            bmesh.ops.create_cone(
                temp_bm,
                cap_ends=True,
                cap_tris=False,
                segments=segments,
                radius1=0.5,
                radius2=0.5 * ts,
                depth=1.0,
            )
            for v in temp_bm.verts:
                v.co = Vector((v.co.x * sx, v.co.y * sz, v.co.z * sy))
        elif shape == "cone":
            ts = float(top_scale) if top_scale is not None else 0.0
            ts = max(0.0, min(2.5, ts))
            bmesh.ops.create_cone(
                temp_bm,
                cap_ends=True,
                cap_tris=False,
                segments=segments,
                radius1=0.5,
                radius2=0.5 * ts,
                depth=1.0,
            )
            for v in temp_bm.verts:
                v.co = Vector((v.co.x * sx, v.co.y * sz, v.co.z * sy))
        elif shape == "sphere":
            rings = max(4, min(14, segments // 2 + 2))
            bmesh.ops.create_uvsphere(
                temp_bm,
                u_segments=segments,
                v_segments=rings,
                radius=0.5,
            )
            for v in temp_bm.verts:
                v.co = Vector((v.co.x * sx, v.co.y * sz, v.co.z * sy))
        elif shape == "capsule":
            rings = max(6, min(14, (segments // 2) * 2))
            bmesh.ops.create_uvsphere(
                temp_bm,
                u_segments=segments,
                v_segments=rings,
                radius=0.5,
            )
            cap_r = min(sx, sz) * 0.5
            half_body = max(0.0, sy * 0.5 - cap_r)
            for v in temp_bm.verts:
                vx = v.co.x * sx
                vy = v.co.y * sz
                if v.co.z > 1e-5:
                    vz = half_body + v.co.z * 2.0 * min(cap_r, sy * 0.5)
                elif v.co.z < -1e-5:
                    vz = -half_body + v.co.z * 2.0 * min(cap_r, sy * 0.5)
                else:
                    vz = 0.0
                v.co = Vector((vx, vy, vz))
        elif shape == "wedge":
            # Sloped prism: full height at back (Blueprint -Z => Blender +Y),
            # sloping down to front (Blueprint +Z => Blender -Y).
            hx, hy, hz = sx * 0.5, sz * 0.5, sy * 0.5
            v0 = temp_bm.verts.new((-hx, -hy, -hz))  # front-left-bottom
            v1 = temp_bm.verts.new((hx, -hy, -hz))   # front-right-bottom
            v2 = temp_bm.verts.new((hx, hy, -hz))    # back-right-bottom
            v3 = temp_bm.verts.new((-hx, hy, -hz))   # back-left-bottom
            v4 = temp_bm.verts.new((-hx, hy, hz))    # back-left-top
            v5 = temp_bm.verts.new((hx, hy, hz))     # back-right-top
            temp_bm.faces.new((v0, v3, v2, v1))      # bottom
            temp_bm.faces.new((v3, v4, v5, v2))      # back vertical
            temp_bm.faces.new((v0, v1, v5, v4))      # front slope
            temp_bm.faces.new((v0, v4, v3))          # left tri
            temp_bm.faces.new((v1, v2, v5))          # right tri
        else:
            bmesh.ops.create_cube(temp_bm, size=1.0)
            ts = float(top_scale) if top_scale is not None else 1.0
            ts = max(0.05, min(2.5, ts))
            for v in temp_bm.verts:
                vx = v.co.x * sx
                vy = v.co.y * sz
                vz = v.co.z * sy
                if ts != 1.0 and v.co.z > 0.0:
                    vx *= ts
                    vy *= ts
                v.co = Vector((vx, vy, vz))

        if bevel > 0.0 and shape in {"box", "wedge"}:
            max_bevel = min(sx, sy, sz) * 0.42
            b_off = min(bevel, max_bevel)
            if b_off > 1e-4:
                bmesh.ops.bevel(
                    temp_bm,
                    geom=list(temp_bm.edges),
                    offset=b_off,
                    offset_type="OFFSET",
                    segments=bevel_segments,
                    profile=0.5,
                    affect="EDGES",
                    clamp_overlap=True,
                )

        bmesh.ops.recalc_face_normals(temp_bm, faces=temp_bm.faces)
        temp_bm.verts.ensure_lookup_table()
        vert_map: dict[int, Any] = {}
        for idx, tv in enumerate(temp_bm.verts):
            co_bl = (rot_mat @ tv.co) + offset_bl
            vert_map[idx] = bm.verts.new(co_bl)
        for tf in temp_bm.faces:
            try:
                nf = bm.faces.new([vert_map[tv.index] for tv in tf.verts])
            except ValueError:
                continue
            nf.material_index = mat_idx
            nf.smooth = smooth
            for loop in nf.loops:
                co = loop.vert.co
                loop[uv_layer].uv = ((co.x + 0.5) % 1.0, (co.z + 0.5) % 1.0)
    finally:
        temp_bm.free()


def cmd_build(blueprint_path: Path, output_path: Path, texture_root: Path | None = None) -> None:
    import bmesh

    bp = json.loads(blueprint_path.read_text(encoding="utf-8"))
    tex_root = texture_root if texture_root is not None else blueprint_path.parent
    raw_textures = bp.get("textures")
    textures_map: dict[str, str] = (
        {str(k): str(v) for k, v in raw_textures.items()} if isinstance(raw_textures, dict) else {}
    )
    default_bevel = max(0.0, float(bp.get("default_bevel", 0.0) or 0.0))
    default_bevel_segments = max(1, min(4, int(bp.get("default_bevel_segments", 1) or 1)))
    _clear_scene()

    root_obj = bpy.data.objects.new("Root", None)
    bpy.context.collection.objects.link(root_obj)

    mat_cache: dict[tuple[str, float, float, str, float, str], bpy.types.Material] = {}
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
            metallic = float(box.get("metallic", 0.0))
            em_col = str(box.get("emission") or "")
            em_str = float(box.get("emission_strength", 0.0))
            shape = str(box.get("shape") or "box").strip().lower()
            has_texture = bool(box.get("texture") or box.get("textures"))
            box_bevel = float(box.get("bevel", default_bevel if (shape == "box" and not has_texture) else 0.0) or 0.0)
            has_taper = box.get("top_scale") is not None and abs(float(box.get("top_scale")) - 1.0) > 1e-4
            use_rich_prim = (shape != "box") or (not has_texture and (box_bevel > 1e-4 or has_taper or bool(box.get("smooth"))))

            if use_rich_prim:
                mat = _get_or_create_material(
                    mat_cache, col, rough, metallic, em_col, em_str, texture_path=None
                )
                if mat not in mat_to_idx:
                    mat_to_idx[mat] = len(part_mats)
                    part_mats.append(mat)
                _add_primitive_to_mesh(
                    bm,
                    uv_layer,
                    box,
                    (px, py, pz),
                    mat_to_idx[mat],
                    default_bevel=default_bevel if not has_texture else 0.0,
                    default_bevel_segments=default_bevel_segments,
                )
            else:
                faces = _resolve_box_faces(box, textures_map, tex_root)
                face_mat_indices: list[int] = []
                for fspec in faces:
                    mat = _get_or_create_material(
                        mat_cache, col, rough, metallic, em_col, em_str, texture_path=fspec["texture_path"]
                    )
                    if mat not in mat_to_idx:
                        mat_to_idx[mat] = len(part_mats)
                        part_mats.append(mat)
                    face_mat_indices.append(mat_to_idx[mat])
                c = box.get("center") or [0.0, 0.0, 0.0]
                _add_box_to_mesh(
                    bm,
                    uv_layer,
                    faces,
                    (px, py, pz),
                    face_mat_indices,
                    center=(float(c[0]), float(c[1]), float(c[2])),
                    rot_deg=box.get("rotation_deg"),
                )

        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        bm.to_mesh(mesh)
        bm.free()

        for m in part_mats:
            mesh.materials.append(m)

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


def _import_3d_file(input_path: Path) -> None:
    ext = input_path.suffix.lower()
    if ext in {".glb", ".gltf"}:
        bpy.ops.import_scene.gltf(filepath=str(input_path))
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=str(input_path))
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=str(input_path))
    else:
        raise ValueError(f"Unsupported 3D format: {ext}")


def _gltf_vec3_to_blender(v: list[float] | tuple[float, ...]) -> Vector:
    # glTF Y-up (x, y, z) -> Blender Z-up (x, -z, y)
    return Vector((float(v[0]), -float(v[2]), float(v[1])))


def _gltf_scale_to_blender(v: list[float] | tuple[float, ...] | float) -> Vector:
    if isinstance(v, (int, float)):
        s = float(v)
        return Vector((s, s, s))
    # glTF Y-up scale (sx, sy, sz) -> Blender Z-up scale (sx, sz, sy)
    return Vector((float(v[0]), float(v[2]), float(v[1])))


def _gltf_euler_deg_to_blender(rot_deg: list[float] | tuple[float, ...]) -> Euler:
    rx, ry, rz = [math.radians(float(a)) for a in rot_deg]
    # Change-of-basis C maps glTF (x, y, z) -> Blender (x, -z, y)
    c_mat = Matrix(((1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)))
    m_gltf = Euler((rx, ry, rz), "XYZ").to_matrix()
    m_bl = c_mat @ m_gltf @ c_mat.transposed()
    return m_bl.to_euler("XYZ")


def _validate_part_hierarchy(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not isinstance(parts, list) or not parts:
        raise ValueError("Assembly spec must contain a non-empty 'parts' list")
    by_name: dict[str, dict[str, Any]] = {}
    ordered: list[dict[str, Any]] = []
    for raw in parts:
        if not isinstance(raw, dict):
            raise ValueError("Each part spec must be an object")
        name = str(raw.get("name") or "").strip()
        if not name or name == "Root":
            raise ValueError(f"Invalid part name: {name!r}")
        if name in by_name:
            raise ValueError(f"Duplicate part name: {name!r}")
        path_str = str(raw.get("path") or "").strip()
        if not path_str:
            raise ValueError(f"Part '{name}' missing 'path'")
        parent = str(raw.get("parent") or "Root").strip() or "Root"
        offset = raw.get("offset") or [0.0, 0.0, 0.0]
        rot_deg = raw.get("rotation_deg") or [0.0, 0.0, 0.0]
        scale = raw.get("scale", [1.0, 1.0, 1.0])
        if isinstance(scale, (int, float)):
            scale = [float(scale), float(scale), float(scale)]
        if len(offset) != 3 or len(rot_deg) != 3 or len(scale) != 3:
            raise ValueError(f"Part '{name}' offset/rotation_deg/scale must be 3-element vectors")
        entry = {
            "name": name,
            "path": path_str,
            "parent": parent,
            "offset": [float(x) for x in offset],
            "rotation_deg": [float(x) for x in rot_deg],
            "scale": [float(x) for x in scale],
        }
        by_name[name] = entry
        ordered.append(entry)

    for entry in ordered:
        parent = entry["parent"]
        if parent != "Root" and parent not in by_name:
            raise ValueError(f"Part '{entry['name']}' references unknown parent '{parent}'")

    # Cycle detection
    for entry in ordered:
        seen: set[str] = set()
        cur = entry["name"]
        while cur != "Root":
            if cur in seen:
                raise ValueError(f"Cycle detected in part hierarchy involving '{cur}'")
            seen.add(cur)
            cur = by_name[cur]["parent"]

    return ordered


def _select_only(obj: bpy.types.Object) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def _import_part_as_single_mesh(part_name: str, part_path: Path) -> bpy.types.Object:
    before = set(bpy.context.scene.objects)
    _import_3d_file(part_path)
    bpy.context.view_layer.update()

    new_objs = [o for o in bpy.context.scene.objects if o not in before]
    exported_new = [o for o in new_objs if _is_exported_scene_obj(o)]
    new_meshes = [o for o in exported_new if o.type == "MESH"]
    if not new_meshes:
        raise RuntimeError(f"Part '{part_name}' file contains no mesh objects: {part_path}")

    # Bake each imported mesh's world transform into its mesh data so the part's file origin is its socket pivot.
    for m_obj in new_meshes:
        world_mat = m_obj.matrix_world.copy()
        m_obj.data = m_obj.data.copy()
        m_obj.data.transform(world_mat)
        if world_mat.determinant() < 0.0:
            m_obj.data.flip_normals()
        m_obj.parent = None
        m_obj.matrix_parent_inverse.identity()
        m_obj.matrix_world = Matrix.Identity(4)

    # Remove non-mesh helper empties/cameras/lights from this import.
    mesh_set = set(new_meshes)
    for o in new_objs:
        if o not in mesh_set:
            bpy.data.objects.remove(o, do_unlink=True)

    if len(new_meshes) > 1:
        bpy.ops.object.select_all(action="DESELECT")
        for m_obj in new_meshes:
            m_obj.select_set(True)
        bpy.context.view_layer.objects.active = new_meshes[0]
        bpy.ops.object.join()
        part_obj = bpy.context.view_layer.objects.active
    else:
        part_obj = new_meshes[0]

    part_obj.name = part_name
    part_obj.data.name = f"{part_name}_Mesh"
    return part_obj


def _material_has_base_color_texture(mat: bpy.types.Material) -> bool:
    if mat.node_tree is None:
        return False
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf is None or "Base Color" not in bsdf.inputs:
        return False
    return bool(bsdf.inputs["Base Color"].is_linked)


def _get_or_create_gltf_settings_group() -> bpy.types.NodeTree:
    existing = bpy.data.node_groups.get("glTF Settings")
    if existing is not None:
        return existing
    ng = bpy.data.node_groups.new("glTF Settings", "ShaderNodeTree")
    ng.interface.new_socket(name="Occlusion", in_out="INPUT", socket_type="NodeSocketFloat")
    return ng


def _bake_pbr_maps_for_objects(mesh_objs: list[bpy.types.Object], bake_size: int = 256) -> list[str]:
    size = max(64, min(2048, int(bake_size)))
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 8
    scene.cycles.use_denoising = False
    gltf_ng = _get_or_create_gltf_settings_group()

    for obj in mesh_objs:
        if not obj.data.materials:
            mat = bpy.data.materials.new(name=f"{obj.name}_Mat")
            if mat.node_tree is None:
                mat.use_nodes = True
            obj.data.materials.append(mat)
        else:
            for slot_idx in range(len(obj.data.materials)):
                src_mat = obj.data.materials[slot_idx]
                if src_mat is None:
                    src_mat = bpy.data.materials.new(name=f"{obj.name}_Mat_{slot_idx}")
                    if src_mat.node_tree is None:
                        src_mat.use_nodes = True
                else:
                    src_mat = src_mat.copy()
                    src_mat.name = f"{obj.name}_{src_mat.name}"
                    if src_mat.node_tree is None:
                        src_mat.use_nodes = True
                obj.data.materials[slot_idx] = src_mat

        has_base_tex = any(_material_has_base_color_texture(m) for m in obj.data.materials if m is not None)
        orig_uv_name: str | None = obj.data.uv_layers[0].name if len(obj.data.uv_layers) > 0 else None
        bake_uv_name: str | None = None

        if has_base_tex and orig_uv_name is not None:
            bake_uv = obj.data.uv_layers.new(name="PBRBakeUV")
            obj.data.uv_layers.active = bake_uv
            bake_uv_name = bake_uv.name
        else:
            if len(obj.data.uv_layers) == 0:
                uv = obj.data.uv_layers.new(name="UVMap")
                obj.data.uv_layers.active = uv
            else:
                obj.data.uv_layers.active = obj.data.uv_layers[0]

        _select_only(obj)
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.uv.smart_project(angle_limit=math.radians(66.0), island_margin=0.02)
        bpy.ops.object.mode_set(mode="OBJECT")

        img_ao = bpy.data.images.new(f"{obj.name}_AO", width=size, height=size)
        img_ao.colorspace_settings.name = "Non-Color"
        img_nrm = bpy.data.images.new(f"{obj.name}_Normal", width=size, height=size)
        img_nrm.colorspace_settings.name = "Non-Color"

        ao_nodes: list[tuple[bpy.types.Material, Any]] = []
        nrm_nodes: list[tuple[bpy.types.Material, Any]] = []
        for mat in obj.data.materials:
            if mat is None or mat.node_tree is None:
                continue
            nodes = mat.node_tree.nodes
            t_ao = nodes.new("ShaderNodeTexImage")
            t_ao.image = img_ao
            nodes.active = t_ao
            ao_nodes.append((mat, t_ao))

        _select_only(obj)
        bpy.ops.object.bake(type="AO", margin=2)

        for mat in obj.data.materials:
            if mat is None or mat.node_tree is None:
                continue
            nodes = mat.node_tree.nodes
            t_nrm = nodes.new("ShaderNodeTexImage")
            t_nrm.image = img_nrm
            nodes.active = t_nrm
            nrm_nodes.append((mat, t_nrm))

        _select_only(obj)
        bpy.ops.object.bake(type="NORMAL", margin=2)

        img_ao.pack()
        img_nrm.pack()

        ao_by_mat = {mat: node for mat, node in ao_nodes}
        nrm_by_mat = {mat: node for mat, node in nrm_nodes}
        for mat in obj.data.materials:
            if mat is None or mat.node_tree is None:
                continue
            nodes = mat.node_tree.nodes
            links = mat.node_tree.links
            bsdf = nodes.get("Principled BSDF")
            t_ao = ao_by_mat.get(mat)
            t_nrm = nrm_by_mat.get(mat)

            if bake_uv_name is not None:
                uv_node = nodes.new("ShaderNodeUVMap")
                uv_node.uv_map = bake_uv_name
                if t_ao is not None:
                    links.new(uv_node.outputs["UV"], t_ao.inputs["Vector"])
                if t_nrm is not None:
                    links.new(uv_node.outputs["UV"], t_nrm.inputs["Vector"])

            if bsdf is not None and t_nrm is not None and "Normal" in bsdf.inputs:
                nrm_map = nodes.new("ShaderNodeNormalMap")
                links.new(t_nrm.outputs["Color"], nrm_map.inputs["Color"])
                links.new(nrm_map.outputs["Normal"], bsdf.inputs["Normal"])

            if t_ao is not None:
                grp = nodes.new("ShaderNodeGroup")
                grp.node_tree = gltf_ng
                links.new(t_ao.outputs["Color"], grp.inputs["Occlusion"])

        if orig_uv_name is not None and orig_uv_name in obj.data.uv_layers:
            obj.data.uv_layers[orig_uv_name].active_render = True
            obj.data.uv_layers.active = obj.data.uv_layers[orig_uv_name]

    return ["ao", "normal"]


def cmd_assemble(
    spec_path: Path,
    output_path: Path,
    *,
    target_height: float | None = None,
    target_tris: int | None = None,
    yaw_deg: float | None = None,
    voxel_size: float | None = None,
    bake_pbr: bool | None = None,
    bake_size: int | None = None,
    grounded: bool | None = None,
) -> None:
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    parts_spec = _validate_part_hierarchy(spec.get("parts") or [])

    eff_height = float(spec.get("target_height", 1.6)) if target_height is None else float(target_height)
    eff_tris = int(spec.get("target_tris", 3000)) if target_tris is None else int(target_tris)
    eff_yaw = float(spec.get("yaw_deg", 0.0)) if yaw_deg is None else float(yaw_deg)
    eff_voxel = float(spec.get("voxel_size", 0.0)) if voxel_size is None else float(voxel_size)
    eff_bake = bool(spec.get("bake_pbr", False)) if bake_pbr is None else bool(bake_pbr)
    eff_bake_size = int(spec.get("bake_size", 256)) if bake_size is None else int(bake_size)
    eff_grounded = bool(spec.get("grounded", True)) if grounded is None else bool(grounded)

    _clear_scene()
    root_obj = bpy.data.objects.new("__EG_AssembleRoot__", None)
    bpy.context.collection.objects.link(root_obj)

    part_objs: dict[str, bpy.types.Object] = {}
    for entry in parts_spec:
        part_path = Path(entry["path"])
        if not part_path.is_file():
            raise FileNotFoundError(f"Part '{entry['name']}' file not found: {part_path}")
        part_objs[entry["name"]] = _import_part_as_single_mesh(entry["name"], part_path)

    root_obj.name = "Root"
    hierarchy: dict[str, str] = {}
    for entry in parts_spec:
        obj = part_objs[entry["name"]]
        parent_name = entry["parent"]
        parent_obj = root_obj if parent_name == "Root" else part_objs[parent_name]
        obj.parent = parent_obj
        obj.matrix_parent_inverse.identity()
        obj.location = _gltf_vec3_to_blender(entry["offset"])
        obj.rotation_mode = "XYZ"
        obj.rotation_euler = _gltf_euler_deg_to_blender(entry["rotation_deg"])
        obj.scale = _gltf_scale_to_blender(entry["scale"])
        hierarchy[entry["name"]] = parent_name
    bpy.context.view_layer.update()

    if abs(eff_yaw) > 1e-4:
        rad = math.radians(eff_yaw)
        rot_z = Matrix.Rotation(rad, 3, "Z")
        for obj in part_objs.values():
            if obj.parent == root_obj:
                obj.location = rot_z @ obj.location
                cur_m = obj.rotation_euler.to_matrix()
                obj.rotation_euler = (rot_z @ cur_m).to_euler("XYZ")
        bpy.context.view_layer.update()

    # Compute world bounds in Blender Z-up
    min_v = Vector((1e9, 1e9, 1e9))
    max_v = Vector((-1e9, -1e9, -1e9))
    depsgraph = bpy.context.evaluated_depsgraph_get()
    for obj in part_objs.values():
        eo = obj.evaluated_get(depsgraph)
        m = eo.to_mesh()
        for v in m.vertices:
            wco = obj.matrix_world @ v.co
            min_v.x = min(min_v.x, wco.x)
            min_v.y = min(min_v.y, wco.y)
            min_v.z = min(min_v.z, wco.z)
            max_v.x = max(max_v.x, wco.x)
            max_v.y = max(max_v.y, wco.y)
            max_v.z = max(max_v.z, wco.z)
        eo.to_mesh_clear()

    cur_h = max(1e-4, max_v.z - min_v.z)
    norm_scale = (eff_height / cur_h) if eff_height > 0.0 else 1.0
    cx = (min_v.x + max_v.x) * 0.5
    cy = (min_v.y + max_v.y) * 0.5
    cz = min_v.z if eff_grounded else 0.0
    shift = Vector((-cx * norm_scale, -cy * norm_scale, -cz * norm_scale))
    scale_mat = Matrix.Diagonal((norm_scale, norm_scale, norm_scale, 1.0))

    # Apply uniform normalization directly to vertices & local translations so Root stays pure identity.
    for obj in part_objs.values():
        if abs(norm_scale - 1.0) > 1e-6:
            obj.data.transform(scale_mat)
            obj.location = obj.location * norm_scale
        if obj.parent == root_obj:
            obj.location = obj.location + shift
    bpy.context.view_layer.update()

    ordered_meshes = [part_objs[e["name"]] for e in parts_spec]
    if eff_voxel > 0.0:
        depth = max(3, min(7, int(round(math.log2(max(1.0, (eff_height or cur_h) / eff_voxel))))))
        for obj in ordered_meshes:
            rem = obj.modifiers.new(name="VoxelBlocks", type="REMESH")
            rem.mode = "BLOCKS"
            rem.octree_depth = depth
            rem.use_remove_disconnected = False
            _select_only(obj)
            bpy.ops.object.modifier_apply(modifier=rem.name)

    if eff_tris > 0:
        cur_tris, _, _, _ = _scene_mesh_stats()
        if cur_tris > eff_tris:
            ratio = max(0.05, float(eff_tris) / float(cur_tris))
            for obj in ordered_meshes:
                mod = obj.modifiers.new(name="Decimate", type="DECIMATE")
                mod.ratio = ratio
                _select_only(obj)
                bpy.ops.object.modifier_apply(modifier=mod.name)

    pbr_maps: list[str] = []
    if eff_bake:
        pbr_maps = _bake_pbr_maps_for_objects(ordered_meshes, bake_size=eff_bake_size)

    _export_glb(output_path, preserve_rig=False)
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
                "hierarchy": hierarchy,
                "pbr_baked": bool(eff_bake),
                "pbr_maps": pbr_maps,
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
    _import_3d_file(input_path)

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
        raise SystemExit("Expected subcommand: build, normalize, or assemble")

    mode = argv[0]
    if mode == "build":
        tex_root = Path(argv[3]) if len(argv) > 3 and argv[3] else None
        cmd_build(Path(argv[1]), Path(argv[2]), texture_root=tex_root)
    elif mode == "assemble":
        pos_args: list[str] = []
        target_height: float | None = None
        target_tris: int | None = None
        yaw_deg: float | None = None
        voxel_size: float | None = None
        bake_pbr: bool | None = None
        bake_size: int | None = None
        grounded: bool | None = None
        i = 1
        while i < len(argv):
            tok = argv[i]
            if tok == "--target-height" and i + 1 < len(argv):
                target_height = float(argv[i + 1])
                i += 2
            elif tok == "--target-tris" and i + 1 < len(argv):
                target_tris = int(argv[i + 1])
                i += 2
            elif tok == "--yaw-deg" and i + 1 < len(argv):
                yaw_deg = float(argv[i + 1])
                i += 2
            elif tok == "--voxel-size" and i + 1 < len(argv):
                voxel_size = float(argv[i + 1])
                i += 2
            elif tok == "--bake-pbr":
                bake_pbr = True
                i += 1
            elif tok == "--bake-size" and i + 1 < len(argv):
                bake_size = int(argv[i + 1])
                i += 2
            elif tok == "--no-ground":
                grounded = False
                i += 1
            else:
                pos_args.append(tok)
                i += 1
        if len(pos_args) < 2:
            raise SystemExit("assemble requires <spec_json_path> <output_glb_path>")
        cmd_assemble(
            Path(pos_args[0]),
            Path(pos_args[1]),
            target_height=target_height,
            target_tris=target_tris,
            yaw_deg=yaw_deg,
            voxel_size=voxel_size,
            bake_pbr=bake_pbr,
            bake_size=bake_size,
            grounded=grounded,
        )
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
