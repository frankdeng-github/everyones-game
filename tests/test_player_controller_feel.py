"""Guards for player jump reliability, jump height and third-person camera collision."""

from __future__ import annotations

import re
from pathlib import Path

GODOT = Path(__file__).resolve().parents[1] / "godot"
CONTROLLERS = [
    GODOT / "scripts" / "player" / "player_controller.gd",
    GODOT / "runtime" / "player_controller.gd",
]


def _const(src: str, name: str) -> float:
    m = re.search(rf"^const {name}: float = ([0-9.]+)", src, re.MULTILINE)
    assert m, name
    return float(m.group(1))


def _jump_peak(v: float, g: float, dt: float = 1.0 / 60.0) -> float:
    # Same order as _physics_process: gravity first, then move by velocity * dt.
    y = peak = 0.0
    v -= g * dt
    while v > 0.0:
        y += v * dt
        peak = max(peak, y)
        v -= g * dt
    return peak


def test_gravity_applies_while_grounded() -> None:
    # The Rust sweep only reports on_ground when it blocks a downward move; gating
    # gravity on "not grounded" made on_ground flicker and dropped jump presses.
    for path in CONTROLLERS:
        src = path.read_text(encoding="utf-8")
        assert re.search(r"^\tvelocity\.y -= GRAVITY \* delta$", src, re.MULTILINE), path
        assert "if not grounded:\n\t\tvelocity.y -= GRAVITY" not in src, path
        assert "if not _on_ground:\n\t\tvelocity.y -= GRAVITY" not in src, path
        assert "_jump_buffer" in src and "_coyote_timer" in src, path


def test_jump_clears_one_block() -> None:
    for path in CONTROLLERS:
        src = path.read_text(encoding="utf-8")
        peak = _jump_peak(_const(src, "JUMP_VELOCITY"), _const(src, "GRAVITY"))
        assert 1.15 <= peak <= 1.5, (path, peak)


def test_third_person_camera_avoids_terrain() -> None:
    # Terrain chunks have no physics colliders, so SpringArm3D alone never shortens.
    src = CONTROLLERS[0].read_text(encoding="utf-8")
    assert "func _desired_camera_distance" in src
    assert "raycast_voxel" in src.split("func _desired_camera_distance", 1)[1].split("\nfunc ", 1)[0]
    assert "_update_camera_collision(delta)" in src
