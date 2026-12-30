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


def test_third_person_uses_free_mouse_cursor_and_clickable_hotbar() -> None:
    pc_src = CONTROLLERS[0].read_text(encoding="utf-8")
    hud_src = (GODOT / "scripts" / "ui" / "hud_controller.gd").read_text(encoding="utf-8")

    # 3rd-person defaults to free cursor; only 1st-person captures the mouse.
    assert "func wants_captured_mouse() -> bool:\n\treturn is_first_person and not _ui_blocking" in pc_src
    assert "project_ray_origin(mouse_pos)" in pc_src
    assert "project_ray_normal(mouse_pos)" in pc_src
    assert "ORBIT_DRAG_THRESHOLD_PX" in pc_src
    assert "MOUSE_BUTTON_WHEEL_UP" in pc_src and "MOUSE_BUTTON_WHEEL_DOWN" in pc_src
    assert "func select_hotbar_slot(" in pc_src

    # HUD hotbar slots are clickable and closing modals restores free cursor in 3rd-person.
    assert "_on_hotbar_slot_gui_input" in hud_src
    assert "wants_captured_mouse" in hud_src


def test_water_swimming_and_floating_physics_guards() -> None:
    for path in CONTROLLERS:
        src = path.read_text(encoding="utf-8")
        g = _const(src, "GRAVITY")
        jump_v = _const(src, "JUMP_VELOCITY")
        wade_v = _const(src, "WADE_HOP_VELOCITY")
        mantle_v = _const(src, "SHORE_MANTLE_VELOCITY")
        float_d = _const(src, "SWIM_FLOAT_DEPTH")
        cap_d = _const(src, "SWIM_SURFACE_CAP_DEPTH")

        assert wade_v < jump_v, (path, wade_v, jump_v)
        # Shallow wade hop clears a 1-block riverbank without matching full dry-land jump height.
        wade_peak = _jump_peak(wade_v, g)
        assert 1.0 <= wade_peak < _jump_peak(jump_v, g), (path, wade_peak)
        # Deep-water shore mantle clears from float depth onto a 1-block riverbank.
        mantle_peak = _jump_peak(mantle_v, g)
        assert mantle_peak >= float_d, (path, mantle_peak, float_d)
        # Surface cap stays well above the 0.80 deep-water classification threshold (no oscillation).
        assert 0.85 <= cap_d < float_d, (path, cap_d, float_d)
        assert "underwater_changed" in src, path
        assert "swim_down" in src, path

    hud_src = (GODOT / "scripts" / "ui" / "hud_controller.gd").read_text(encoding="utf-8")
    rt_hud_src = (GODOT / "runtime" / "hud_and_menus.gd").read_text(encoding="utf-8")
    assert "_underwater_overlay" in hud_src and "underwater_changed" in hud_src
    assert "_underwater_overlay" in rt_hud_src and "underwater_changed" in rt_hud_src

