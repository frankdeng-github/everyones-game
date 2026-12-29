#!/usr/bin/env python3
"""Zero-GPU glTF 2.0 (.glb) parser, deterministic structural defect auditor, and 4-view contact sheet renderer."""

from __future__ import annotations

import argparse
import base64
import io
import json
import math
import struct
import sys
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent))
from sync_assets import atomic_write_bytes  # noqa: E402

_COMPONENT_FORMATS: dict[int, tuple[str, int]] = {
    5120: ("b", 1),
    5121: ("B", 1),
    5122: ("h", 2),
    5123: ("H", 2),
    5125: ("I", 4),
    5126: ("f", 4),
}

_TYPE_COUNTS: dict[str, int] = {
    "SCALAR": 1,
    "VEC2": 2,
    "VEC3": 3,
    "VEC4": 4,
    "MAT2": 4,
    "MAT3": 9,
    "MAT4": 16,
}


def _linear_to_srgb_byte(c: float) -> int:
    c = max(0.0, min(1.0, float(c)))
    s = c * 12.92 if c <= 0.0031308 else 1.055 * (c ** (1.0 / 2.4)) - 0.055
    return max(0, min(255, int(round(s * 255.0))))


def _mat4_identity() -> list[float]:
    return [
        1.0, 0.0, 0.0, 0.0,
        0.0, 1.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 0.0,
        0.0, 0.0, 0.0, 1.0,
    ]


def _mat4_mul(a: list[float], b: list[float]) -> list[float]:
    """Multiply two column-major 4x4 matrices (a * b)."""
    out = [0.0] * 16
    for col in range(4):
        c4 = col * 4
        b0, b1, b2, b3 = b[c4], b[c4 + 1], b[c4 + 2], b[c4 + 3]
        for row in range(4):
            out[c4 + row] = (
                a[row] * b0
                + a[4 + row] * b1
                + a[8 + row] * b2
                + a[12 + row] * b3
            )
    return out


def _mat4_transform_point(m: list[float], p: tuple[float, float, float]) -> tuple[float, float, float]:
    x, y, z = p
    return (
        m[0] * x + m[4] * y + m[8] * z + m[12],
        m[1] * x + m[5] * y + m[9] * z + m[13],
        m[2] * x + m[6] * y + m[10] * z + m[14],
    )


def _node_local_matrix(node: dict[str, Any]) -> list[float]:
    if "matrix" in node and isinstance(node["matrix"], list) and len(node["matrix"]) == 16:
        return [float(v) for v in node["matrix"]]
    tx, ty, tz = [float(v) for v in (node.get("translation") or (0.0, 0.0, 0.0))]
    qx, qy, qz, qw = [float(v) for v in (node.get("rotation") or (0.0, 0.0, 0.0, 1.0))]
    sx, sy, sz = [float(v) for v in (node.get("scale") or (1.0, 1.0, 1.0))]

    x2, y2, z2 = qx + qx, qy + qy, qz + qz
    xx, xy, xz = qx * x2, qx * y2, qx * z2
    yy, yz, zz = qy * y2, qy * z2, qz * z2
    wx, wy, wz = qw * x2, qw * y2, qw * z2

    return [
        (1.0 - (yy + zz)) * sx, (xy + wz) * sx, (xz - wy) * sx, 0.0,
        (xy - wz) * sy, (1.0 - (xx + zz)) * sy, (yz + wx) * sy, 0.0,
        (xz + wy) * sz, (yz - wx) * sz, (1.0 - (xx + yy)) * sz, 0.0,
        tx, ty, tz, 1.0,
    ]


def _read_accessor(
    gltf: dict[str, Any],
    bin_chunk: bytes,
    accessor_idx: int,
) -> list[Any]:
    acc = gltf["accessors"][accessor_idx]
    comp_type = int(acc["componentType"])
    fmt_char, comp_size = _COMPONENT_FORMATS[comp_type]
    num_comps = _TYPE_COUNTS[acc["type"]]
    count = int(acc["count"])
    normalized = bool(acc.get("normalized", False))

    bv_idx = acc.get("bufferView")
    if bv_idx is None:
        return [0.0 if num_comps == 1 else (0.0,) * num_comps for _ in range(count)]

    bv = gltf["bufferViews"][bv_idx]
    base_offset = int(bv.get("byteOffset", 0)) + int(acc.get("byteOffset", 0))
    elem_bytes = comp_size * num_comps
    stride = int(bv.get("byteStride") or elem_bytes)
    unpack_fmt = "<" + fmt_char * num_comps

    norm_div = 1.0
    if normalized and comp_type != 5126:
        norm_div = {
            5120: 127.0,
            5121: 255.0,
            5122: 32767.0,
            5123: 65535.0,
            5125: 4294967295.0,
        }[comp_type]

    out: list[Any] = []
    for i in range(count):
        off = base_offset + i * stride
        vals = struct.unpack_from(unpack_fmt, bin_chunk, off)
        if normalized and comp_type != 5126:
            vals = tuple(max(-1.0, v / norm_div) for v in vals)
        out.append(vals[0] if num_comps == 1 else vals)
    return out


def _decode_glb_textures(gltf: dict[str, Any], bin_chunk: bytes) -> dict[int, tuple[int, int, bytes]]:
    textures_out: dict[int, tuple[int, int, bytes]] = {}
    images = gltf.get("images") or []
    textures = gltf.get("textures") or []
    buffer_views = gltf.get("bufferViews") or []

    for tex_idx, tex in enumerate(textures):
        src_idx = tex.get("source")
        if src_idx is None or not (0 <= int(src_idx) < len(images)):
            continue
        img_def = images[int(src_idx)]
        raw_img: bytes | None = None
        if "bufferView" in img_def:
            bv = buffer_views[int(img_def["bufferView"])]
            off = int(bv.get("byteOffset", 0))
            length = int(bv["byteLength"])
            raw_img = bin_chunk[off : off + length]
        elif isinstance(img_def.get("uri"), str) and img_def["uri"].startswith("data:"):
            uri = img_def["uri"]
            if "," in uri:
                raw_img = base64.b64decode(uri.split(",", 1)[1])
        if not raw_img:
            continue
        try:
            with Image.open(io.BytesIO(raw_img)) as im:
                rgba = im.convert("RGBA")
                textures_out[tex_idx] = (rgba.width, rgba.height, rgba.tobytes())
        except Exception:
            continue
    return textures_out


def load_glb_geometry(glb_path: Path) -> dict[str, Any]:
    """Parse a binary glTF 2.0 (.glb) file into world-space triangles, bounds, and embedded textures."""
    raw = glb_path.read_bytes()
    if len(raw) < 20 or raw[:4] != b"glTF":
        raise ValueError(f"Invalid .glb header: {glb_path}")
    magic, version, total_len = struct.unpack_from("<III", raw, 0)
    if magic != 0x46546C67 or version != 2 or total_len > len(raw):
        raise ValueError(f"Malformed .glb container: {glb_path}")

    pos = 12
    gltf: dict[str, Any] | None = None
    bin_chunk = b""
    while pos + 8 <= total_len:
        chunk_len, chunk_type = struct.unpack_from("<II", raw, pos)
        pos += 8
        chunk_data = raw[pos : pos + chunk_len]
        pos += chunk_len
        if chunk_type == 0x4E4F534A:
            gltf = json.loads(chunk_data.decode("utf-8"))
        elif chunk_type == 0x004E4942:
            bin_chunk = chunk_data

    if gltf is None:
        raise ValueError(f"Missing JSON chunk in {glb_path}")

    textures = _decode_glb_textures(gltf, bin_chunk)
    materials = gltf.get("materials") or []
    meshes = gltf.get("meshes") or []
    nodes = gltf.get("nodes") or []
    scenes = gltf.get("scenes") or []
    scene_idx = int(gltf.get("scene", 0)) if scenes else 0
    root_nodes = scenes[scene_idx].get("nodes", []) if scenes else list(range(len(nodes)))

    triangles: list[dict[str, Any]] = []
    node_bounds: dict[str, dict[str, list[float]]] = {}
    total_verts = 0

    bmin = [1e9, 1e9, 1e9]
    bmax = [-1e9, -1e9, -1e9]

    def _visit(node_idx: int, parent_mat: list[float]) -> None:
        nonlocal total_verts
        node = nodes[node_idx]
        world_mat = _mat4_mul(parent_mat, _node_local_matrix(node))
        node_name = str(node.get("name") or f"Node_{node_idx}")

        mesh_idx = node.get("mesh")
        if mesh_idx is not None and 0 <= int(mesh_idx) < len(meshes):
            mesh = meshes[int(mesh_idx)]
            n_min = [1e9, 1e9, 1e9]
            n_max = [-1e9, -1e9, -1e9]
            has_pts = False
            for prim in mesh.get("primitives") or []:
                attrs = prim.get("attributes") or {}
                if "POSITION" not in attrs:
                    continue
                positions = _read_accessor(gltf, bin_chunk, int(attrs["POSITION"]))
                total_verts += len(positions)
                world_pos = [_mat4_transform_point(world_mat, (float(p[0]), float(p[1]), float(p[2]))) for p in positions]
                uvs = (
                    [(float(u[0]), float(u[1])) for u in _read_accessor(gltf, bin_chunk, int(attrs["TEXCOORD_0"]))]
                    if "TEXCOORD_0" in attrs
                    else [(0.0, 0.0)] * len(world_pos)
                )

                if "indices" in prim:
                    indices = [int(i) for i in _read_accessor(gltf, bin_chunk, int(prim["indices"]))]
                else:
                    indices = list(range(len(world_pos)))

                mat_idx = prim.get("material")
                color_rgb = (204, 204, 204)
                tex_id: int | None = None
                double_sided = False
                if mat_idx is not None and 0 <= int(mat_idx) < len(materials):
                    mat = materials[int(mat_idx)]
                    double_sided = bool(mat.get("doubleSided", False))
                    pbr = mat.get("pbrMetallicRoughness") or {}
                    bcf = pbr.get("baseColorFactor") or [0.8, 0.8, 0.8, 1.0]
                    color_rgb = (
                        _linear_to_srgb_byte(bcf[0]),
                        _linear_to_srgb_byte(bcf[1]),
                        _linear_to_srgb_byte(bcf[2]),
                    )
                    bct = pbr.get("baseColorTexture")
                    if isinstance(bct, dict) and "index" in bct:
                        t_idx = int(bct["index"])
                        if t_idx in textures:
                            tex_id = t_idx

                for p in world_pos:
                    for k in range(3):
                        bmin[k] = min(bmin[k], p[k])
                        bmax[k] = max(bmax[k], p[k])
                        n_min[k] = min(n_min[k], p[k])
                        n_max[k] = max(n_max[k], p[k])
                    has_pts = True

                for i in range(0, len(indices) - 2, 3):
                    i0, i1, i2 = indices[i], indices[i + 1], indices[i + 2]
                    p0, p1, p2 = world_pos[i0], world_pos[i1], world_pos[i2]
                    ux, uy, uz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
                    vx, vy, vz = p2[0] - p0[0], p2[1] - p0[1], p2[2] - p0[2]
                    nx = uy * vz - uz * vy
                    ny = uz * vx - ux * vz
                    nz = ux * vy - uy * vx
                    nlen = math.sqrt(nx * nx + ny * ny + nz * nz)
                    if nlen <= 1e-9:
                        continue
                    normal = (nx / nlen, ny / nlen, nz / nlen)
                    triangles.append(
                        {
                            "p0": p0,
                            "p1": p1,
                            "p2": p2,
                            "normal": normal,
                            "uv0": uvs[i0],
                            "uv1": uvs[i1],
                            "uv2": uvs[i2],
                            "color": color_rgb,
                            "tex_id": tex_id,
                            "double_sided": double_sided,
                            "node": node_name,
                        }
                    )
            if has_pts:
                node_bounds[node_name] = {"min": n_min, "max": n_max}

        for ch in node.get("children") or []:
            _visit(int(ch), world_mat)

    ident = _mat4_identity()
    for rn in root_nodes:
        _visit(int(rn), ident)

    if not triangles:
        bmin = [0.0, 0.0, 0.0]
        bmax = [0.0, 0.0, 0.0]

    dims = [round(bmax[k] - bmin[k], 4) for k in range(3)]
    return {
        "triangles": triangles,
        "triangle_count": len(triangles),
        "vertex_count": total_verts,
        "bounds_min": [round(v, 4) for v in bmin],
        "bounds_max": [round(v, 4) for v in bmax],
        "dimensions": dims,
        "parts": sorted(node_bounds.keys()),
        "node_bounds": node_bounds,
        "textures": textures,
    }


def _aabb_gap(a_min: list[float], a_max: list[float], b_min: list[float], b_max: list[float]) -> float:
    dx = max(0.0, max(a_min[0] - b_max[0], b_min[0] - a_max[0]))
    dy = max(0.0, max(a_min[1] - b_max[1], b_min[1] - a_max[1]))
    dz = max(0.0, max(a_min[2] - b_max[2], b_min[2] - a_max[2]))
    return math.sqrt(dx * dx + dy * dy + dz * dz)


def _validate_blueprint_textures_and_uvs(
    blueprint: dict[str, Any],
    texture_root: Path | None,
    defects: list[dict[str, Any]],
) -> None:
    raw_tex = blueprint.get("textures")
    tex_map: dict[str, str] = {str(k): str(v) for k, v in raw_tex.items()} if isinstance(raw_tex, dict) else {}

    def _check_tex(part_name: str, tex_ref: str) -> None:
        ref = tex_map.get(tex_ref, tex_ref).strip()
        if not ref:
            defects.append({
                "code": "missing_texture_file",
                "severity": "error",
                "part": part_name,
                "message": "Empty texture reference",
                "details": {"texture": tex_ref},
                "suggestion": "Provide a valid relative texture path under the project root.",
            })
            return
        rel = Path(ref)
        if rel.is_absolute() or ".." in rel.parts:
            defects.append({
                "code": "missing_texture_file",
                "severity": "error",
                "part": part_name,
                "message": f"Unsafe texture path: {ref}",
                "details": {"texture": ref},
                "suggestion": "Use a relative path inside the project directory.",
            })
            return
        if texture_root is not None:
            root_res = texture_root.resolve()
            cand = (root_res / rel).resolve()
            if not cand.is_relative_to(root_res) or not cand.is_file():
                defects.append({
                    "code": "missing_texture_file",
                    "severity": "error",
                    "part": part_name,
                    "message": f"Texture file not found: {ref}",
                    "details": {"texture": ref},
                    "suggestion": "Ensure the PNG texture exists before building the blueprint.",
                })

    def _check_uv(part_name: str, uv: Any) -> None:
        if not isinstance(uv, list) or len(uv) != 4:
            defects.append({
                "code": "invalid_uv",
                "severity": "error",
                "part": part_name,
                "message": f"UV rect must be [u0, v0, u1, v1], got {uv!r}",
                "details": {"uv": uv},
                "suggestion": "Provide 4 normalized UV coordinates with 0 <= u0 < u1 <= 1 and 0 <= v0 < v1 <= 1.",
            })
            return
        u0, v0, u1, v1 = [float(x) for x in uv]
        if not (0.0 <= u0 < u1 <= 1.0 and 0.0 <= v0 < v1 <= 1.0):
            defects.append({
                "code": "invalid_uv",
                "severity": "error",
                "part": part_name,
                "message": f"Out-of-range or inverted UV rect: {uv}",
                "details": {"uv": uv},
                "suggestion": "Clamp UVs to [0.0, 1.0] with u0 < u1 and v0 < v1.",
            })

    for part in blueprint.get("parts") or []:
        pname = str(part.get("name", "Part"))
        for box in part.get("boxes") or []:
            if isinstance(box.get("texture"), str) and box["texture"].strip():
                _check_tex(pname, box["texture"])
            if box.get("uv") is not None:
                _check_uv(pname, box["uv"])
            if isinstance(box.get("uv_map"), dict):
                for uv in box["uv_map"].values():
                    _check_uv(pname, uv)
            if isinstance(box.get("textures"), dict):
                for spec in box["textures"].values():
                    if isinstance(spec, str) and spec.strip():
                        _check_tex(pname, spec)
                    elif isinstance(spec, dict):
                        if isinstance(spec.get("texture"), str) and spec["texture"].strip():
                            _check_tex(pname, spec["texture"])
                        if spec.get("uv") is not None:
                            _check_uv(pname, spec["uv"])


def audit_model_geometry(
    glb_path: Path | None = None,
    blueprint: dict[str, Any] | None = None,
    *,
    texture_root: Path | None = None,
    expected_width: float | None = None,
    expected_height: float | None = None,
    max_triangles: int = 3000,
    require_symmetry: bool = True,
) -> dict[str, Any]:
    """Run deterministic structural, grounding, bounds, symmetry, texture, and triangle budget checks."""
    defects: list[dict[str, Any]] = []
    geom = load_glb_geometry(glb_path) if (glb_path is not None and glb_path.is_file()) else None

    if blueprint is not None:
        _validate_blueprint_textures_and_uvs(blueprint, texture_root, defects)

    # Collect AABBs for connectivity & bounds
    box_nodes: list[dict[str, Any]] = []
    if blueprint is not None:
        for part in blueprint.get("parts") or []:
            pname = str(part.get("name", "Part"))
            pivot = part.get("pivot") or [0.0, 0.0, 0.0]
            px, py, pz = float(pivot[0]), float(pivot[1]), float(pivot[2])
            p_min = [1e9, 1e9, 1e9]
            p_max = [-1e9, -1e9, -1e9]
            for box in part.get("boxes") or []:
                c = box.get("center") or [0.0, 0.0, 0.0]
                s = box.get("size") or [0.0, 0.0, 0.0]
                cx, cy, cz = float(c[0]), float(c[1]), float(c[2])
                sx, sy, sz = float(s[0]), float(s[1]), float(s[2])
                if not all(math.isfinite(v) for v in (cx, cy, cz, sx, sy, sz)) or sx <= 0 or sy <= 0 or sz <= 0:
                    defects.append({
                        "code": "invalid_box_or_pivot",
                        "severity": "error",
                        "part": pname,
                        "message": f"Invalid box center/size in {pname}: center={c}, size={s}",
                        "details": {"center": c, "size": s},
                        "suggestion": "Ensure all box dimensions are finite and > 0.",
                    })
                    continue
                b_min = [cx - sx * 0.5, cy - sy * 0.5, cz - sz * 0.5]
                b_max = [cx + sx * 0.5, cy + sy * 0.5, cz + sz * 0.5]
                box_nodes.append({"part": pname, "min": b_min, "max": b_max})
                for k in range(3):
                    p_min[k] = min(p_min[k], b_min[k])
                    p_max[k] = max(p_max[k], b_max[k])
            if p_min[0] < 1e8:
                max_span = max(1.0, float(blueprint.get("height") or 1.6))
                if _aabb_gap([px, py, pz], [px, py, pz], p_min, p_max) > max_span:
                    defects.append({
                        "code": "invalid_box_or_pivot",
                        "severity": "error",
                        "part": pname,
                        "message": f"Pivot {pivot} is far outside part {pname} bounds",
                        "details": {"pivot": pivot, "bounds_min": p_min, "bounds_max": p_max},
                        "suggestion": f"Move {pname} pivot near its box geometry.",
                    })

    if geom is not None:
        tri_count = geom["triangle_count"]
        bmin = geom["bounds_min"]
        bmax = geom["bounds_max"]
        dims = geom["dimensions"]
        if not box_nodes:
            for pname, nb in geom["node_bounds"].items():
                box_nodes.append({"part": pname, "min": nb["min"], "max": nb["max"]})
    elif box_nodes:
        tri_count = len(box_nodes) * 12
        bmin = [min(n["min"][k] for n in box_nodes) for k in range(3)]
        bmax = [max(n["max"][k] for n in box_nodes) for k in range(3)]
        dims = [round(bmax[k] - bmin[k], 4) for k in range(3)]
    else:
        tri_count = 0
        bmin = [0.0, 0.0, 0.0]
        bmax = [0.0, 0.0, 0.0]
        dims = [0.0, 0.0, 0.0]

    if tri_count == 0:
        defects.append({
            "code": "empty_model",
            "severity": "error",
            "part": "Root",
            "message": "Model has 0 triangles",
            "details": {},
            "suggestion": "Add at least one valid part with positive-sized boxes.",
        })
    else:
        if tri_count > max_triangles * 2:
            defects.append({
                "code": "triangle_budget_exceeded",
                "severity": "error",
                "part": "Root",
                "message": f"Triangle count {tri_count} exceeds 2x budget ({max_triangles})",
                "details": {"triangles": tri_count, "max_triangles": max_triangles},
                "suggestion": "Reduce box count or decimate mesh below max_triangles.",
            })
        elif tri_count > max_triangles:
            defects.append({
                "code": "triangle_budget_exceeded",
                "severity": "warning",
                "part": "Root",
                "message": f"Triangle count {tri_count} exceeds budget ({max_triangles})",
                "details": {"triangles": tri_count, "max_triangles": max_triangles},
                "suggestion": "Consider simplifying geometry to stay within budget.",
            })

        grounded = True if blueprint is None else bool(blueprint.get("grounded", True))
        min_y = bmin[1]
        if min_y < -0.03:
            defects.append({
                "code": "not_grounded",
                "severity": "error",
                "part": "Root",
                "message": f"Model sinks below ground plane y=0 (min_y={min_y:.3f}m)",
                "details": {"min_y": round(min_y, 4)},
                "suggestion": f"Shift model up by {-min_y:.3f}m so feet/base rest on y=0.",
            })
        elif grounded and min_y > 0.25:
            defects.append({
                "code": "not_grounded",
                "severity": "error",
                "part": "Root",
                "message": f"Model floats {min_y:.3f}m above ground plane y=0",
                "details": {"min_y": round(min_y, 4)},
                "suggestion": f"Lower model by {min_y:.3f}m or set grounded=false for flying entities.",
            })
        elif grounded and min_y > 0.04:
            defects.append({
                "code": "not_grounded",
                "severity": "warning",
                "part": "Root",
                "message": f"Model hovers slightly above y=0 (min_y={min_y:.3f}m)",
                "details": {"min_y": round(min_y, 4)},
                "suggestion": f"Lower base boxes by {min_y:.3f}m to touch y=0.",
            })

        # Floating part connectivity check
        if len(box_nodes) > 1:
            tol = max(0.03, 0.025 * max(0.5, dims[1]))
            n = len(box_nodes)
            visited = [False] * n
            components: list[list[int]] = []
            for start in range(n):
                if visited[start]:
                    continue
                comp: list[int] = []
                stack = [start]
                visited[start] = True
                while stack:
                    cur = stack.pop()
                    comp.append(cur)
                    ca = box_nodes[cur]
                    for nxt in range(n):
                        if not visited[nxt]:
                            cb = box_nodes[nxt]
                            if _aabb_gap(ca["min"], ca["max"], cb["min"], cb["max"]) <= tol:
                                visited[nxt] = True
                                stack.append(nxt)
                components.append(comp)

            if len(components) > 1:
                components.sort(key=len, reverse=True)
                main_comp = components[0]
                for comp in components[1:]:
                    best_gap = 1e9
                    for idx_a in comp:
                        for idx_b in main_comp:
                            g = _aabb_gap(
                                box_nodes[idx_a]["min"], box_nodes[idx_a]["max"],
                                box_nodes[idx_b]["min"], box_nodes[idx_b]["max"],
                            )
                            if g < best_gap:
                                best_gap = g
                    part_label = ", ".join(sorted({box_nodes[i]["part"] for i in comp}))
                    sev = "error" if best_gap > 0.12 else "warning"
                    defects.append({
                        "code": "floating_part",
                        "severity": sev,
                        "part": part_label,
                        "message": f"Disconnected part(s) '{part_label}' separated by {best_gap:.3f}m",
                        "details": {"gap_meters": round(best_gap, 4), "tolerance": round(tol, 4)},
                        "suggestion": f"Move '{part_label}' closer to the main body (gap <= {tol:.3f}m).",
                    })

        # Bounds & centering checks
        if expected_height is not None and expected_height > 0:
            ratio = dims[1] / expected_height
            if ratio < 0.5 or ratio > 1.5:
                defects.append({
                    "code": "bounds_exceeded",
                    "severity": "error",
                    "part": "Root",
                    "message": f"Model height {dims[1]:.3f}m far from expected {expected_height:.3f}m",
                    "details": {"actual_height": dims[1], "expected_height": expected_height},
                    "suggestion": "Rescale or adjust box Y coordinates to match entity height.",
                })
            elif ratio < 0.75 or ratio > 1.25:
                defects.append({
                    "code": "bounds_exceeded",
                    "severity": "warning",
                    "part": "Root",
                    "message": f"Model height {dims[1]:.3f}m differs from expected {expected_height:.3f}m",
                    "details": {"actual_height": dims[1], "expected_height": expected_height},
                    "suggestion": "Adjust vertical proportions closer to expected entity height.",
                })

        if expected_width is not None and expected_width > 0:
            max_xz = max(dims[0], dims[2])
            if max_xz > expected_width * 2.5:
                defects.append({
                    "code": "bounds_exceeded",
                    "severity": "error",
                    "part": "Root",
                    "message": f"Model XZ span {max_xz:.3f}m exceeds 2.5x expected width {expected_width:.3f}m",
                    "details": {"actual_max_xz": max_xz, "expected_width": expected_width},
                    "suggestion": "Narrow limbs/accessories or increase entity width.",
                })
            elif max_xz > expected_width * 1.6:
                defects.append({
                    "code": "bounds_exceeded",
                    "severity": "warning",
                    "part": "Root",
                    "message": f"Model XZ span {max_xz:.3f}m wider than expected {expected_width:.3f}m",
                    "details": {"actual_max_xz": max_xz, "expected_width": expected_width},
                    "suggestion": "Keep silhouette closer to entity collision width.",
                })

        cx = (bmin[0] + bmax[0]) * 0.5
        cz = (bmin[2] + bmax[2]) * 0.5
        center_tol = max(0.15, (expected_width or max(0.5, dims[0])) * 0.25)
        if abs(cx) > center_tol or abs(cz) > center_tol:
            defects.append({
                "code": "off_center_xz",
                "severity": "warning",
                "part": "Root",
                "message": f"Model XZ center ({cx:.3f}, {cz:.3f}) is off-origin",
                "details": {"center_x": round(cx, 4), "center_z": round(cz, 4)},
                "suggestion": "Center the model around X=0, Z=0.",
            })

    # Symmetry check on paired blueprint parts
    if require_symmetry and blueprint is not None:
        by_name = {str(p.get("name", "")): p for p in (blueprint.get("parts") or [])}
        for left_name, right_name in (("ArmL", "ArmR"), ("LegL", "LegR")):
            if left_name in by_name and right_name not in by_name:
                defects.append({
                    "code": "asymmetry_warning",
                    "severity": "warning",
                    "part": right_name,
                    "message": f"Missing mirror part '{right_name}' for '{left_name}'",
                    "details": {"present": left_name, "missing": right_name},
                    "suggestion": f"Add '{right_name}' or pass --no-symmetry for asymmetric creatures.",
                })
            elif right_name in by_name and left_name not in by_name:
                defects.append({
                    "code": "asymmetry_warning",
                    "severity": "warning",
                    "part": left_name,
                    "message": f"Missing mirror part '{left_name}' for '{right_name}'",
                    "details": {"present": right_name, "missing": left_name},
                    "suggestion": f"Add '{left_name}' or pass --no-symmetry for asymmetric creatures.",
                })
            elif left_name in by_name and right_name in by_name:
                lp = by_name[left_name].get("pivot") or [0.0, 0.0, 0.0]
                rp = by_name[right_name].get("pivot") or [0.0, 0.0, 0.0]
                if abs(float(lp[1]) - float(rp[1])) > 0.03:
                    defects.append({
                        "code": "asymmetry_warning",
                        "severity": "warning",
                        "part": f"{left_name}/{right_name}",
                        "message": f"Pivot Y mismatch between {left_name} ({lp[1]}) and {right_name} ({rp[1]})",
                        "details": {"left_pivot": lp, "right_pivot": rp},
                        "suggestion": "Align Y pivots of mirrored limb pairs.",
                    })
                lboxes = by_name[left_name].get("boxes") or []
                rboxes = by_name[right_name].get("boxes") or []
                if lboxes and rboxes:
                    ls = [float(v) for v in (lboxes[0].get("size") or [0, 0, 0])]
                    rs = [float(v) for v in (rboxes[0].get("size") or [0, 0, 0])]
                    if any(abs(a - b) > 0.03 for a, b in zip(ls, rs)):
                        defects.append({
                            "code": "asymmetry_warning",
                            "severity": "warning",
                            "part": f"{left_name}/{right_name}",
                            "message": f"Primary box size mismatch between {left_name} {ls} and {right_name} {rs}",
                            "details": {"left_size": ls, "right_size": rs},
                            "suggestion": "Match primary limb box dimensions for clean walk animation.",
                        })

    counts = {"error": 0, "warning": 0, "info": 0}
    for d in defects:
        sev = d.get("severity", "info")
        counts[sev] = counts.get(sev, 0) + 1

    return {
        "ok": True,
        "passed": counts["error"] == 0,
        "counts": counts,
        "metrics": {
            "triangles": tri_count,
            "bounds_min": bmin,
            "bounds_max": bmax,
            "dimensions": dims,
            "part_count": len({n["part"] for n in box_nodes}),
        },
        "defects": defects,
    }


def _dot(a: tuple[float, float, float], b: tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _cross(a: tuple[float, float, float], b: tuple[float, float, float]) -> tuple[float, float, float]:
    return (
        a[1] * b[2] - a[2] * b[1],
        a[2] * b[0] - a[0] * b[2],
        a[0] * b[1] - a[1] * b[0],
    )


def _norm(v: tuple[float, float, float]) -> tuple[float, float, float]:
    l = math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])
    return (v[0] / l, v[1] / l, v[2] / l) if l > 1e-9 else (0.0, 0.0, 1.0)


def _render_view_tile(
    geom: dict[str, Any],
    tile_size: int,
    cam_dir: tuple[float, float, float],
    right: tuple[float, float, float],
    up: tuple[float, float, float],
    center: tuple[float, float, float],
    scale_px: float,
    label: str,
    expected_width: float | None = None,
    expected_height: float | None = None,
) -> Image.Image:
    w = h = tile_size
    buf = bytearray((28, 32, 42) * (w * h))
    zbuf = [-1e9] * (w * h)
    half = tile_size * 0.5
    light_dir = _norm((0.35, 0.65, 0.68))
    textures = geom["textures"]

    def _proj(p: tuple[float, float, float]) -> tuple[float, float, float]:
        dx, dy, dz = p[0] - center[0], p[1] - center[1], p[2] - center[2]
        vx = dx * right[0] + dy * right[1] + dz * right[2]
        vy = dx * up[0] + dy * up[1] + dz * up[2]
        vz = dx * cam_dir[0] + dy * cam_dir[1] + dz * cam_dir[2]
        return (half + vx * scale_px, half - vy * scale_px, vz)

    for tri in geom["triangles"]:
        n = tri["normal"]
        ndotc = _dot(n, cam_dir)
        if not tri["double_sided"] and ndotc <= 0.0:
            continue
        s0 = _proj(tri["p0"])
        s1 = _proj(tri["p1"])
        s2 = _proj(tri["p2"])

        min_x = max(0, int(math.floor(min(s0[0], s1[0], s2[0]))))
        max_x = min(w - 1, int(math.ceil(max(s0[0], s1[0], s2[0]))))
        min_y = max(0, int(math.floor(min(s0[1], s1[1], s2[1]))))
        max_y = min(h - 1, int(math.ceil(max(s0[1], s1[1], s2[1]))))
        if min_x > max_x or min_y > max_y:
            continue

        area = (s1[0] - s0[0]) * (s2[1] - s0[1]) - (s1[1] - s0[1]) * (s2[0] - s0[0])
        if abs(area) < 1e-6:
            continue
        inv_area = 1.0 / area

        # View-space Lambert shading
        vn = (_dot(n, right), _dot(n, up), abs(ndotc) if tri["double_sided"] else ndotc)
        shade = 0.42 + 0.58 * max(0.0, _dot(vn, light_dir))
        base_r, base_g, base_b = tri["color"]
        tex_id = tri["tex_id"]
        tex_data = textures.get(tex_id) if tex_id is not None else None
        uv0, uv1, uv2 = tri["uv0"], tri["uv1"], tri["uv2"]

        for py in range(min_y, max_y + 1):
            cy = py + 0.5
            row_off = py * w
            for px in range(min_x, max_x + 1):
                cx = px + 0.5
                w0 = ((s1[0] - cx) * (s2[1] - cy) - (s1[1] - cy) * (s2[0] - cx)) * inv_area
                w1 = ((s2[0] - cx) * (s0[1] - cy) - (s2[1] - cy) * (s0[0] - cx)) * inv_area
                w2 = 1.0 - w0 - w1
                if w0 < -1e-4 or w1 < -1e-4 or w2 < -1e-4:
                    continue
                z = w0 * s0[2] + w1 * s1[2] + w2 * s2[2]
                idx = row_off + px
                if z <= zbuf[idx]:
                    continue

                if tex_data is not None:
                    tw, th, tbytes = tex_data
                    u = w0 * uv0[0] + w1 * uv1[0] + w2 * uv2[0]
                    v = w0 * uv0[1] + w1 * uv1[1] + w2 * uv2[1]
                    tx = max(0, min(tw - 1, int(math.floor((u % 1.0) * tw)) if u != 1.0 else tw - 1))
                    ty = max(0, min(th - 1, int(math.floor((v % 1.0) * th)) if v != 1.0 else th - 1))
                    toff = (ty * tw + tx) * 4
                    if tbytes[toff + 3] < 128:
                        continue
                    r, g, b = tbytes[toff], tbytes[toff + 1], tbytes[toff + 2]
                else:
                    r, g, b = base_r, base_g, base_b

                zbuf[idx] = z
                boff = idx * 3
                buf[boff] = min(255, int(r * shade))
                buf[boff + 1] = min(255, int(g * shade))
                buf[boff + 2] = min(255, int(b * shade))

    img = Image.frombytes("RGB", (w, h), bytes(buf))
    draw = ImageDraw.Draw(img)

    # Ground plane y=0 reference line
    g0 = _proj((-1.0, 0.0, 0.0))
    g1 = _proj((1.0, 0.0, 0.0))
    draw.line([(0, g0[1]), (w, g1[1])], fill=(70, 92, 112), width=1)

    # Expected AABB wireframe overlay (cyan)
    if expected_width and expected_height:
        hw = expected_width * 0.5
        eh = expected_height
        corners = [
            (-hw, 0.0, -hw), (hw, 0.0, -hw), (hw, 0.0, hw), (-hw, 0.0, hw),
            (-hw, eh, -hw), (hw, eh, -hw), (hw, eh, hw), (-hw, eh, hw),
        ]
        pc = [_proj(c) for c in corners]
        edges = [(0,1),(1,2),(2,3),(3,0),(4,5),(5,6),(6,7),(7,4),(0,4),(1,5),(2,6),(3,7)]
        for a, b in edges:
            draw.line([(pc[a][0], pc[a][1]), (pc[b][0], pc[b][1])], fill=(72, 196, 220), width=1)

    draw.rectangle([(4, 4), (len(label) * 7 + 12, 20)], fill=(18, 22, 30))
    draw.text((8, 6), label, fill=(220, 232, 245))
    return img


def render_contact_sheet(
    glb_path: Path,
    output_path: Path,
    *,
    title: str = "",
    audit_report: dict[str, Any] | None = None,
    expected_width: float | None = None,
    expected_height: float | None = None,
    tile_size: int = 256,
) -> dict[str, Any]:
    """Render a 4-view (FRONT +Z, RIGHT +X, BACK -Z, ISO 45) orthographic contact sheet PNG."""
    geom = load_glb_geometry(glb_path)
    bmin = list(geom["bounds_min"])
    bmax = list(geom["bounds_max"])
    if expected_width and expected_height:
        hw = expected_width * 0.5
        bmin = [min(bmin[0], -hw), min(bmin[1], 0.0), min(bmin[2], -hw)]
        bmax = [max(bmax[0], hw), max(bmax[1], expected_height), max(bmax[2], hw)]

    center = ((bmin[0] + bmax[0]) * 0.5, (bmin[1] + bmax[1]) * 0.5, (bmin[2] + bmax[2]) * 0.5)
    span = max(0.25, bmax[0] - bmin[0], bmax[1] - bmin[1], bmax[2] - bmin[2])
    scale_px = (tile_size * 0.72) / span

    az = math.radians(45.0)
    el = math.radians(25.0)
    iso_dir = _norm((math.cos(el) * math.sin(az), math.sin(el), math.cos(el) * math.cos(az)))
    iso_right = _norm(_cross((0.0, 1.0, 0.0), iso_dir))
    iso_up = _cross(iso_dir, iso_right)

    views = [
        ("FRONT +Z", (0.0, 0.0, 1.0), (1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        ("RIGHT +X", (1.0, 0.0, 0.0), (0.0, 0.0, -1.0), (0.0, 1.0, 0.0)),
        ("BACK -Z", (0.0, 0.0, -1.0), (-1.0, 0.0, 0.0), (0.0, 1.0, 0.0)),
        ("ISO 45", iso_dir, iso_right, iso_up),
    ]

    header_h = 48
    sheet = Image.new("RGB", (tile_size * 2, tile_size * 2 + header_h), (20, 24, 32))
    for idx, (label, cdir, rvec, uvec) in enumerate(views):
        tile = _render_view_tile(
            geom, tile_size, cdir, rvec, uvec, center, scale_px, label,
            expected_width=expected_width, expected_height=expected_height,
        )
        tx = (idx % 2) * tile_size
        ty = header_h + (idx // 2) * tile_size
        sheet.paste(tile, (tx, ty))

    draw = ImageDraw.Draw(sheet)
    dims = geom["dimensions"]
    status_str = "OK"
    status_col = (110, 220, 140)
    if audit_report is not None:
        errs = audit_report["counts"].get("error", 0)
        warns = audit_report["counts"].get("warning", 0)
        if errs > 0:
            status_str = f"FAIL ({errs}E/{warns}W)"
            status_col = (240, 100, 100)
        elif warns > 0:
            status_str = f"WARN ({warns}W)"
            status_col = (240, 195, 90)
        else:
            status_str = "PASS"

    header_text = f"{title or glb_path.stem} | {dims[0]:.2f}x{dims[1]:.2f}x{dims[2]:.2f}m | {geom['triangle_count']} tris"
    draw.text((12, 10), header_text, fill=(235, 240, 248))
    draw.text((12, 28), f"Status: {status_str}", fill=status_col)
    draw.line([(0, header_h - 1), (tile_size * 2, header_h - 1)], fill=(55, 65, 80), width=1)
    draw.line([(tile_size, header_h), (tile_size, header_h + tile_size * 2)], fill=(55, 65, 80), width=1)
    draw.line([(0, header_h + tile_size), (tile_size * 2, header_h + tile_size)], fill=(55, 65, 80), width=1)

    buf = io.BytesIO()
    sheet.save(buf, format="PNG")
    atomic_write_bytes(output_path, buf.getvalue())
    return {
        "ok": True,
        "sheet_path": str(output_path),
        "width": sheet.width,
        "height": sheet.height,
        "triangles": geom["triangle_count"],
        "dimensions": dims,
    }


def inspect_model(
    glb_path: Path,
    *,
    blueprint_path: Path | None = None,
    blueprint_data: dict[str, Any] | None = None,
    texture_root: Path | None = None,
    out_sheet_path: Path | None = None,
    out_report_path: Path | None = None,
    title: str = "",
    expected_width: float | None = None,
    expected_height: float | None = None,
    max_triangles: int = 3000,
    require_symmetry: bool = True,
    tile_size: int = 256,
) -> dict[str, Any]:
    """Run structural defect audit and render 4-view orthographic contact sheet."""
    bp = blueprint_data
    if bp is None and blueprint_path is not None and blueprint_path.is_file():
        bp = json.loads(blueprint_path.read_text(encoding="utf-8"))

    report = audit_model_geometry(
        glb_path=glb_path,
        blueprint=bp,
        texture_root=texture_root,
        expected_width=expected_width,
        expected_height=expected_height,
        max_triangles=max_triangles,
        require_symmetry=require_symmetry,
    )

    sheet_path = out_sheet_path or glb_path.with_suffix(".sheet.png")
    sheet_info = render_contact_sheet(
        glb_path,
        sheet_path,
        title=title or glb_path.stem,
        audit_report=report,
        expected_width=expected_width,
        expected_height=expected_height,
        tile_size=tile_size,
    )

    report_path = out_report_path or glb_path.with_suffix(".inspect.json")
    full_report = {
        **report,
        "glb_path": str(glb_path),
        "sheet_path": str(sheet_path),
        "sheet_size": [sheet_info["width"], sheet_info["height"]],
    }
    atomic_write_bytes(report_path, (json.dumps(full_report, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
    full_report["report_path"] = str(report_path)
    return full_report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Zero-GPU 3D model inspector & 4-view contact sheet renderer.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_ins = sub.add_parser("inspect")
    p_ins.add_argument("--glb", type=Path, required=True)
    p_ins.add_argument("--blueprint", type=Path, default=None)
    p_ins.add_argument("--root", type=Path, default=None)
    p_ins.add_argument("--out-sheet", type=Path, default=None)
    p_ins.add_argument("--out-report", type=Path, default=None)
    p_ins.add_argument("--title", default="")
    p_ins.add_argument("--expected-width", type=float, default=None)
    p_ins.add_argument("--expected-height", type=float, default=None)
    p_ins.add_argument("--max-tris", type=int, default=3000)
    p_ins.add_argument("--tile-size", type=int, default=256)
    p_ins.add_argument("--no-symmetry", action="store_true")

    args = parser.parse_args(argv)
    if args.command == "inspect":
        res = inspect_model(
            args.glb,
            blueprint_path=args.blueprint,
            texture_root=args.root,
            out_sheet_path=args.out_sheet,
            out_report_path=args.out_report,
            title=args.title,
            expected_width=args.expected_width,
            expected_height=args.expected_height,
            max_triangles=args.max_tris,
            require_symmetry=not args.no_symmetry,
            tile_size=args.tile_size,
        )
        print(json.dumps(res, indent=2, ensure_ascii=False))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
