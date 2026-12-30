#!/usr/bin/env python3
"""Deterministic Pillow + NumPy pixel-art refinement pipeline (no SciPy)."""

from __future__ import annotations

import argparse
from collections import deque
import io
import json
from pathlib import Path
import sys
from typing import Any, Sequence

import numpy as np
from PIL import Image

_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from tools.assets.phase_a_contracts import EXIT_ERROR, EXIT_OK, EXIT_QA_WARN

SUPPORTED_KINDS: frozenset[str] = frozenset(
    {"entity_concept", "block_texture", "entity_sprite", "item_icon", "skin_sheet"}
)

_NAMED_COLORS: dict[str, tuple[int, int, int]] = {
    "white": (255, 255, 255),
    "black": (0, 0, 0),
    "magenta": (255, 0, 255),
    "green": (0, 255, 0),
    "blue": (0, 0, 255),
    "red": (255, 0, 0),
}


def _parse_hex_rgb(color: str) -> tuple[int, int, int]:
    """Parse a hex color (#RRGGBB or RRGGBB) or named color into an (R, G, B) tuple."""
    c = color.strip().lower()
    if c in _NAMED_COLORS:
        return _NAMED_COLORS[c]
    if c.startswith("#"):
        c = c[1:]
    if len(c) != 6:
        raise ValueError(f"Invalid color specification: {color!r}")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16))


def _zero_transparent_rgb(arr: np.ndarray) -> np.ndarray:
    """Zero out RGB channels wherever alpha == 0."""
    out = arr.copy()
    mask = out[:, :, 3] == 0
    out[mask, 0] = 0
    out[mask, 1] = 0
    out[mask, 2] = 0
    return out


def _estimate_border_key_rgb(arr: np.ndarray) -> tuple[int, int, int]:
    """Estimate background key color from opaque border pixels."""
    h, w, _ = arr.shape
    top = arr[0, :, :]
    bottom = arr[h - 1, :, :] if h > 1 else arr[0:0, :, :]
    left = arr[1:-1, 0, :] if h > 2 else arr[0:0, 0, :]
    right = arr[1:-1, w - 1, :] if (h > 2 and w > 1) else arr[0:0, 0, :]
    border = np.concatenate([top, bottom, left, right], axis=0)
    opaque = border[border[:, 3] > 0]
    if len(opaque) == 0:
        return (255, 0, 255)
    med = np.median(opaque[:, :3], axis=0)
    return (int(round(med[0])), int(round(med[1])), int(round(med[2])))


def matte_key_rgba(
    img: Image.Image,
    *,
    key_color: str = "auto",
    tolerance: float = 24.0,
    despill: bool = True,
) -> tuple[Image.Image, dict[str, Any]]:
    """Remove border-connected matte background and optionally despill edge pixels."""
    rgba = img.convert("RGBA")
    arr = np.array(rgba, dtype=np.uint8)
    h, w, _ = arr.shape

    if key_color == "none":
        arr = _zero_transparent_rgb(arr)
        trans_ratio = float(np.mean(arr[:, :, 3] == 0))
        return Image.fromarray(arr, mode="RGBA"), {
            "key_color_rgb": None,
            "transparent_ratio": trans_ratio,
            "matte_residue_ratio": 0.0,
        }

    key_rgb = (
        _estimate_border_key_rgb(arr)
        if key_color == "auto"
        else _parse_hex_rgb(key_color)
    )
    key_vec = np.array(key_rgb, dtype=np.float32)

    rgb_f = arr[:, :, :3].astype(np.float32)
    dist = np.linalg.norm(rgb_f - key_vec, axis=-1)
    candidate = (dist <= float(tolerance)) & (arr[:, :, 3] > 0)

    cand_list = candidate.tolist()
    visited = [[False] * w for _ in range(h)]
    q: deque[tuple[int, int]] = deque()

    for x in range(w):
        if cand_list[0][x] and not visited[0][x]:
            visited[0][x] = True
            q.append((0, x))
        if h > 1 and cand_list[h - 1][x] and not visited[h - 1][x]:
            visited[h - 1][x] = True
            q.append((h - 1, x))
    for y in range(1, h - 1):
        if cand_list[y][0] and not visited[y][0]:
            visited[y][0] = True
            q.append((y, 0))
        if w > 1 and cand_list[y][w - 1] and not visited[y][w - 1]:
            visited[y][w - 1] = True
            q.append((y, w - 1))

    while q:
        cy, cx = q.popleft()
        if cy > 0 and cand_list[cy - 1][cx] and not visited[cy - 1][cx]:
            visited[cy - 1][cx] = True
            q.append((cy - 1, cx))
        if cy + 1 < h and cand_list[cy + 1][cx] and not visited[cy + 1][cx]:
            visited[cy + 1][cx] = True
            q.append((cy + 1, cx))
        if cx > 0 and cand_list[cy][cx - 1] and not visited[cy][cx - 1]:
            visited[cy][cx - 1] = True
            q.append((cy, cx - 1))
        if cx + 1 < w and cand_list[cy][cx + 1] and not visited[cy][cx + 1]:
            visited[cy][cx + 1] = True
            q.append((cy, cx + 1))

    bg_mask = np.array(visited, dtype=bool)
    arr[bg_mask, 3] = 0

    alpha_zero = arr[:, :, 3] == 0
    edge_mask = np.zeros((h, w), dtype=bool)
    if h > 1:
        edge_mask[1:, :] |= alpha_zero[:-1, :]
        edge_mask[:-1, :] |= alpha_zero[1:, :]
    if w > 1:
        edge_mask[:, 1:] |= alpha_zero[:, :-1]
        edge_mask[:, :-1] |= alpha_zero[:, 1:]
    edge_mask &= ~alpha_zero

    if despill and np.any(edge_mask):
        kr, kg, kb = key_rgb
        ey, ex = np.where(edge_mask)
        edge_dist = dist[ey, ex]
        spill_mask = edge_dist <= float(tolerance) * 2.5
        sy = ey[spill_mask]
        sx = ex[spill_mask]
        if len(sy) > 0:
            r = arr[sy, sx, 0].astype(np.int32)
            g = arr[sy, sx, 1].astype(np.int32)
            b = arr[sy, sx, 2].astype(np.int32)
            if kg > kr and kg > kb:
                g = np.minimum(g, (r + b) // 2)
            elif kr > kg and kb > kg:
                r = np.minimum(r, np.maximum(g, (r + g) // 2))
                b = np.minimum(b, np.maximum(g, (b + g) // 2))
            elif kb > kr and kb > kg:
                b = np.minimum(b, (r + g) // 2)
            elif kr > kg and kr > kb:
                r = np.minimum(r, (g + b) // 2)
            arr[sy, sx, 0] = np.clip(r, 0, 255).astype(np.uint8)
            arr[sy, sx, 1] = np.clip(g, 0, 255).astype(np.uint8)
            arr[sy, sx, 2] = np.clip(b, 0, 255).astype(np.uint8)

    arr = _zero_transparent_rgb(arr)
    trans_ratio = float(np.mean(arr[:, :, 3] == 0))
    if np.any(edge_mask):
        new_dist = np.linalg.norm(
            arr[edge_mask, :3].astype(np.float32) - key_vec, axis=-1
        )
        matte_residue_ratio = float(np.mean(new_dist <= float(tolerance) * 1.25))
    else:
        matte_residue_ratio = 0.0

    return Image.fromarray(arr, mode="RGBA"), {
        "key_color_rgb": list(key_rgb),
        "transparent_ratio": trans_ratio,
        "matte_residue_ratio": matte_residue_ratio,
    }


def _estimate_axis_cell_size(profile: np.ndarray) -> tuple[int, float]:
    """Estimate fundamental pixel-grid cell size from a 1D gradient profile via FFT."""
    n = len(profile)
    if n < 4 or np.allclose(profile, 0.0):
        return 1, 1.0 if n >= 1 else 0.0
    centered = profile - np.mean(profile)
    if np.allclose(centered, 0.0):
        return 1, 1.0
    mag = np.abs(np.fft.rfft(centered))
    if len(mag) <= 1:
        return 1, 0.0
    mag[0] = 0.0
    total_power = float(np.sum(mag))
    if total_power <= 1e-9:
        return 1, 0.0
    peak_idx = int(np.argmax(mag))
    if peak_idx <= 0:
        return 1, 0.0
    period = float(n) / float(peak_idx)
    cell_px = max(1, int(round(period)))
    confidence = float(mag[peak_idx] / total_power)
    return cell_px, min(1.0, max(0.0, confidence))


def invert_pixel_grid(
    img: Image.Image,
    *,
    target_size: Sequence[int] | None = None,
) -> tuple[Image.Image, dict[str, Any]]:
    """Estimate pixel grid via 1D FFT of gradient profiles and resample by cell median."""
    rgba = img.convert("RGBA")
    arr = np.array(rgba, dtype=np.uint8)
    h, w, _ = arr.shape

    rgb_f = arr[:, :, :3].astype(np.float32)
    diff_x = (
        np.abs(np.diff(rgb_f, axis=1)).mean(axis=(0, 2))
        if w > 1
        else np.zeros(0, dtype=np.float32)
    )
    diff_y = (
        np.abs(np.diff(rgb_f, axis=0)).mean(axis=(1, 2))
        if h > 1
        else np.zeros(0, dtype=np.float32)
    )

    cell_x, conf_x = _estimate_axis_cell_size(diff_x)
    cell_y, conf_y = _estimate_axis_cell_size(diff_y)
    detected_cell_px = max(1, int(round((cell_x + cell_y) / 2.0)))
    grid_confidence = float((conf_x + conf_y) / 2.0)

    if target_size is None:
        tw = max(1, w // detected_cell_px)
        th = max(1, h // detected_cell_px)
    else:
        tw = max(1, int(target_size[0]))
        th = max(1, int(target_size[1]))

    out = np.zeros((th, tw, 4), dtype=np.uint8)
    ys = np.linspace(0, h, th + 1, dtype=int)
    xs = np.linspace(0, w, tw + 1, dtype=int)

    for ty in range(th):
        y0 = int(ys[ty])
        y1 = max(y0 + 1, int(ys[ty + 1]))
        y1 = min(y1, h)
        for tx in range(tw):
            x0 = int(xs[tx])
            x1 = max(x0 + 1, int(xs[tx + 1]))
            x1 = min(x1, w)
            cell = arr[y0:y1, x0:x1]
            opaque = cell[cell[:, :, 3] > 0]
            total_pixels = cell.shape[0] * cell.shape[1]
            if len(opaque) > 0 and len(opaque) * 2 >= total_pixels:
                med_rgb = np.median(opaque[:, :3], axis=0)
                med_a = np.median(opaque[:, 3])
                out[ty, tx, 0] = int(round(med_rgb[0]))
                out[ty, tx, 1] = int(round(med_rgb[1]))
                out[ty, tx, 2] = int(round(med_rgb[2]))
                out[ty, tx, 3] = int(round(med_a))

    out = _zero_transparent_rgb(out)
    return Image.fromarray(out, mode="RGBA"), {
        "detected_cell_px": detected_cell_px,
        "grid_confidence": grid_confidence,
        "target_size": [tw, th],
    }


def _srgb_to_oklab(rgb: np.ndarray) -> np.ndarray:
    """Convert sRGB uint8/float array (..., 3) in [0, 255] to OKLab (..., 3)."""
    c = np.asarray(rgb, dtype=np.float64) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    r, g, b = lin[..., 0], lin[..., 1], lin[..., 2]
    l_ = np.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
    m_ = np.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
    s_ = np.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
    L = 0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_
    a = 1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_
    b_ok = 0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_
    return np.stack([L, a, b_ok], axis=-1)


def _deterministic_kmeans_oklab(
    points: np.ndarray,
    weights: np.ndarray,
    k: int,
    iters: int = 12,
) -> np.ndarray:
    """Deterministic weighted k-means in OKLab using farthest-point initialization."""
    n = len(points)
    if n <= k:
        return points.copy()

    first_idx = int(np.argmax(weights))
    centroids = [points[first_idx]]
    min_d2 = np.sum((points - centroids[0]) ** 2, axis=1)
    for _ in range(1, k):
        next_idx = int(np.argmax(min_d2))
        centroids.append(points[next_idx])
        d2 = np.sum((points - centroids[-1]) ** 2, axis=1)
        min_d2 = np.minimum(min_d2, d2)

    centers = np.stack(centroids, axis=0)
    for _ in range(iters):
        dists = np.sum((points[:, None, :] - centers[None, :, :]) ** 2, axis=-1)
        labels = np.argmin(dists, axis=1)
        new_centers = centers.copy()
        for ci in range(k):
            mask = labels == ci
            if np.any(mask):
                w_sub = weights[mask][:, None]
                new_centers[ci] = np.sum(points[mask] * w_sub, axis=0) / np.sum(w_sub)
        if np.allclose(new_centers, centers, atol=1e-6):
            centers = new_centers
            break
        centers = new_centers
    return centers


def quantize_oklab(
    img: Image.Image,
    *,
    max_colors: int = 24,
    palette_hex: Sequence[str] | None = None,
    protect_small_accents: bool = True,
) -> tuple[Image.Image, dict[str, Any]]:
    """Quantize opaque pixels in OKLab space with optional palette and accent protection."""
    rgba = img.convert("RGBA")
    arr = np.array(rgba, dtype=np.uint8)
    opaque_mask = arr[:, :, 3] > 0

    if not np.any(opaque_mask):
        arr = _zero_transparent_rgb(arr)
        return Image.fromarray(arr, mode="RGBA"), {"unique_colors": 0}

    opaque_rgb = arr[opaque_mask, :3]
    opaque_lab = _srgb_to_oklab(opaque_rgb)

    if palette_hex is not None and len(palette_hex) > 0:
        pal_rgb = np.array([_parse_hex_rgb(h) for h in palette_hex], dtype=np.uint8)
        pal_lab = _srgb_to_oklab(pal_rgb)
        dists = np.sum((opaque_lab[:, None, :] - pal_lab[None, :, :]) ** 2, axis=-1)
        nearest = np.argmin(dists, axis=1)
        arr[opaque_mask, :3] = pal_rgb[nearest]
    else:
        uniq_rgb, inv, counts = np.unique(
            opaque_rgb, axis=0, return_inverse=True, return_counts=True
        )
        if len(uniq_rgb) > max_colors:
            uniq_lab = _srgb_to_oklab(uniq_rgb)
            total_opaque = float(np.sum(counts))
            protected_indices: list[int] = []

            if protect_small_accents and max_colors >= 4:
                dom_lab = uniq_lab[int(np.argmax(counts))]
                dist_from_dom = np.linalg.norm(uniq_lab - dom_lab, axis=1)
                small_mask = (counts / total_opaque) < 0.02
                high_contrast = dist_from_dom > 0.15
                candidates = np.where(small_mask & high_contrast)[0]
                if len(candidates) > 0:
                    order = candidates[np.argsort(-dist_from_dom[candidates])]
                    max_protected = max(1, max_colors // 4)
                    protected_indices = [int(i) for i in order[:max_protected]]

            rem_slots = max(1, max_colors - len(protected_indices))
            if protected_indices:
                prot_set = set(protected_indices)
                other_idx = np.array(
                    [i for i in range(len(uniq_rgb)) if i not in prot_set], dtype=int
                )
                if len(other_idx) > 0:
                    centers_other = _deterministic_kmeans_oklab(
                        uniq_lab[other_idx],
                        counts[other_idx].astype(np.float64),
                        rem_slots,
                    )
                    centers_lab = np.vstack([uniq_lab[protected_indices], centers_other])
                else:
                    centers_lab = uniq_lab[protected_indices]
            else:
                centers_lab = _deterministic_kmeans_oklab(
                    uniq_lab, counts.astype(np.float64), max_colors
                )

            # Snap each centroid to nearest actual unique color in OKLab for crisp sRGB
            c_dists = np.sum(
                (centers_lab[:, None, :] - uniq_lab[None, :, :]) ** 2, axis=-1
            )
            snapped_idx = np.argmin(c_dists, axis=1)
            pal_rgb = uniq_rgb[snapped_idx]
            pal_lab = uniq_lab[snapped_idx]

            p_dists = np.sum(
                (opaque_lab[:, None, :] - pal_lab[None, :, :]) ** 2, axis=-1
            )
            nearest = np.argmin(p_dists, axis=1)
            arr[opaque_mask, :3] = pal_rgb[nearest]

    arr = _zero_transparent_rgb(arr)
    final_opaque = arr[arr[:, :, 3] > 0, :3]
    unique_count = int(len(np.unique(final_opaque, axis=0))) if len(final_opaque) > 0 else 0
    return Image.fromarray(arr, mode="RGBA"), {"unique_colors": unique_count}


def refine_pixel_asset(
    raw_bytes: bytes,
    target_size: Sequence[int],
    kind: str,
    *,
    palette_hex: Sequence[str] | None = None,
    max_colors: int | None = None,
    key_color: str = "auto",
) -> tuple[bytes, dict[str, Any]]:
    """Refine a raw image into a target pixel-art or concept-art PNG with QA metrics."""
    if kind not in SUPPORTED_KINDS:
        raise ValueError(f"Unsupported asset kind: {kind!r}")
    if len(target_size) != 2 or target_size[0] <= 0 or target_size[1] <= 0:
        raise ValueError(f"Invalid target_size: {target_size!r}")

    tw, th = int(target_size[0]), int(target_size[1])
    img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")

    warnings: list[str] = []
    not_proven: list[str] = []
    detected_cell_px = 1
    grid_confidence = 1.0
    matte_residue_ratio = 0.0

    if kind == "entity_concept":
        out_img = img.copy()
        out_img.thumbnail((tw, th), Image.Resampling.LANCZOS)
        arr = np.array(out_img, dtype=np.uint8)
        arr = _zero_transparent_rgb(arr)
        out_img = Image.fromarray(arr, mode="RGBA")
        opaque_rgb = arr[arr[:, :, 3] > 0, :3]
        unique_colors = (
            int(len(np.unique(opaque_rgb, axis=0))) if len(opaque_rgb) > 0 else 0
        )
        transparent_ratio = float(np.mean(arr[:, :, 3] == 0))
    else:
        if kind in ("entity_sprite", "item_icon"):
            img, key_info = matte_key_rgba(img, key_color=key_color)
            matte_residue_ratio = float(key_info["matte_residue_ratio"])
        elif kind == "skin_sheet" and key_color != "none":
            img, key_info = matte_key_rgba(img, key_color=key_color)
            matte_residue_ratio = float(key_info["matte_residue_ratio"])

        img, grid_info = invert_pixel_grid(img, target_size=(tw, th))
        detected_cell_px = int(grid_info["detected_cell_px"])
        grid_confidence = float(grid_info["grid_confidence"])

        default_max = 32 if kind == "skin_sheet" else 24
        img, quant_info = quantize_oklab(
            img,
            max_colors=max_colors if max_colors is not None else default_max,
            palette_hex=palette_hex,
        )
        unique_colors = int(quant_info["unique_colors"])
        arr = np.array(img, dtype=np.uint8)
        transparent_ratio = float(np.mean(arr[:, :, 3] == 0))
        out_img = img

    if matte_residue_ratio > 0.25:
        warnings.append(f"high matte residue ratio ({matte_residue_ratio:.2f})")

    qa_status = "warn" if warnings else "pass"
    exit_code = EXIT_QA_WARN if qa_status == "warn" else EXIT_OK

    buf = io.BytesIO()
    out_img.save(buf, format="PNG")
    png_bytes = buf.getvalue()

    qa_dict: dict[str, Any] = {
        "detected_cell_px": detected_cell_px,
        "grid_confidence": grid_confidence,
        "unique_colors": unique_colors,
        "transparent_ratio": transparent_ratio,
        "matte_residue_ratio": matte_residue_ratio,
        "qa_status": qa_status,
        "warnings": warnings,
        "not_proven": not_proven,
        "exit_code": exit_code,
        "target_size": [out_img.width, out_img.height],
    }
    return png_bytes, qa_dict


def _parse_size_arg(size_str: str) -> tuple[int, int]:
    parts = size_str.lower().split("x")
    if len(parts) != 2:
        raise ValueError(f"Invalid --size format {size_str!r}, expected WxH")
    return int(parts[0]), int(parts[1])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Deterministic pixel-art refiner")
    sub = parser.add_subparsers(dest="command", required=True)
    ref = sub.add_parser("refine", help="Refine a raw image asset")
    ref.add_argument("--input", required=True, type=Path)
    ref.add_argument("--output", required=True, type=Path)
    ref.add_argument("--size", required=True, type=str)
    ref.add_argument("--kind", required=True, choices=sorted(SUPPORTED_KINDS))
    ref.add_argument("--palette", nargs="*", default=None)
    ref.add_argument("--max-colors", type=int, default=None)
    ref.add_argument("--key-color", type=str, default="auto")

    args = parser.parse_args(argv)
    if args.command != "refine":
        return EXIT_ERROR

    try:
        target_size = _parse_size_arg(args.size)
        raw_bytes = args.input.read_bytes()
        png_bytes, qa = refine_pixel_asset(
            raw_bytes,
            target_size,
            args.kind,
            palette_hex=args.palette,
            max_colors=args.max_colors,
            key_color=args.key_color,
        )
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_bytes(png_bytes)
        print(json.dumps(qa, sort_keys=True))
        return int(qa["exit_code"])
    except Exception as exc:
        print(json.dumps({"error": str(exc), "exit_code": EXIT_ERROR}), file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":
    raise SystemExit(main())
