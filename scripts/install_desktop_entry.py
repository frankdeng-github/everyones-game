#!/usr/bin/env python3
"""
Generate the Everyone's Game 512x512 voxel app icon and install GNOME .desktop launchers.

Usage:
  python3 scripts/install_desktop_entry.py [--regen-icon]
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]


def generate_app_icon(output_path: Path, size: int = 512) -> Path:
    """Render a Sunlit Cedar & Terracotta isometric voxel badge icon."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    pad = int(size * 0.06)
    radius = int(size * 0.22)
    # Deep Cedar Espresso squircle base + Terracotta rim
    draw.rounded_rectangle(
        [pad, pad, size - pad, size - pad],
        radius=radius,
        fill=(43, 36, 29, 255),
        outline=(200, 90, 50, 255),
        width=max(6, size // 42),
    )

    cx, cy = size // 2, int(size * 0.52)
    r = int(size * 0.27)
    dx = int(r * 0.866)
    dy = int(r * 0.5)

    top_pt = (cx, cy - r)
    right_pt = (cx + dx, cy - dy)
    center_pt = (cx, cy)
    left_pt = (cx - dx, cy - dy)
    bot_right = (cx + dx, cy + dy)
    bot_pt = (cx, cy + r)
    bot_left = (cx - dx, cy + dy)

    # Isometric voxel cube: Moss Sage top, Terracotta left, Cedar right
    draw.polygon([top_pt, right_pt, center_pt, left_pt], fill=(91, 122, 94, 255))
    draw.polygon([left_pt, center_pt, bot_pt, bot_left], fill=(200, 90, 50, 255))
    draw.polygon([center_pt, right_pt, bot_right, bot_pt], fill=(107, 79, 55, 255))

    # Crisp parchment highlight on top edges
    draw.line([left_pt, top_pt, right_pt], fill=(244, 239, 230, 220), width=max(3, size // 96))

    # Warm amber camp-beacon lantern core on the front-left face
    lx, ly = int(cx - dx * 0.45), int(cy + dy * 0.35)
    lr = max(10, size // 14)
    draw.ellipse([lx - lr, ly - lr, lx + lr, ly + lr], fill=(212, 155, 56, 255))
    ir = max(5, lr // 2)
    draw.ellipse([lx - ir, ly - ir, lx + ir, ly + ir], fill=(247, 243, 235, 255))

    img.save(output_path, format="PNG")
    return output_path


def build_desktop_entry(
    repo_root: Path,
    icon_path: Path,
    python_bin: str = "/usr/bin/python3",
) -> str:
    """Build FreeDesktop .desktop entry with right-click workbench actions."""
    launcher = repo_root / "scripts" / "launcher.py"
    return "\n".join(
        [
            "[Desktop Entry]",
            "Version=1.0",
            "Type=Application",
            "Name=Everyone's Game 工作台",
            "GenericName=AI Game Workbench",
            "Comment=一键启动后端与 AI 编辑工作台（可对话改游戏并一键拉起 Godot）",
            f'Exec="{python_bin}" "{launcher}" workbench',
            f"Path={repo_root}",
            f"Icon={icon_path}",
            "Terminal=false",
            "StartupNotify=true",
            "Categories=Development;",
            "Actions=workbench;editor;play;stop;",
            "",
            "[Desktop Action workbench]",
            "Name=打开 AI 编辑工作台",
            f'Exec="{python_bin}" "{launcher}" workbench',
            "",
            "[Desktop Action editor]",
            "Name=打开 Godot 编辑器（含后端）",
            f'Exec="{python_bin}" "{launcher}" editor',
            "",
            "[Desktop Action play]",
            "Name=直接试玩游戏（含后端）",
            f'Exec="{python_bin}" "{launcher}" start',
            "",
            "[Desktop Action stop]",
            "Name=停止后端与前端",
            f'Exec="{python_bin}" "{launcher}" stop',
            "",
        ]
    )


def install_desktop_files(
    repo_root: Path,
    desktop_dir: Path,
    applications_dir: Path,
    icons_dir: Path,
    python_bin: str = "/usr/bin/python3",
    regen_icon: bool = False,
) -> dict[str, Path]:
    """Install 512/256 icons and .desktop files into user desktop & applications dirs."""
    src_icon = repo_root / "assets" / "icons" / "everyones-game.png"
    if regen_icon or not src_icon.is_file():
        generate_app_icon(src_icon, size=512)

    icon_512 = icons_dir / "hicolor" / "512x512" / "apps" / "everyones-game.png"
    icon_256 = icons_dir / "hicolor" / "256x256" / "apps" / "everyones-game.png"
    icon_512.parent.mkdir(parents=True, exist_ok=True)
    icon_256.parent.mkdir(parents=True, exist_ok=True)

    with Image.open(src_icon) as img:
        img.save(icon_512, format="PNG")
        img.resize((256, 256), Image.Resampling.LANCZOS).save(icon_256, format="PNG")

    desktop_content = build_desktop_entry(repo_root, icon_512, python_bin=python_bin)

    applications_dir.mkdir(parents=True, exist_ok=True)
    app_desktop = applications_dir / "everyones-game.desktop"
    app_desktop.write_text(desktop_content, encoding="utf-8")
    os.chmod(app_desktop, 0o644)

    desktop_dir.mkdir(parents=True, exist_ok=True)
    user_desktop = desktop_dir / "EveryonesGame.desktop"
    user_desktop.write_text(desktop_content, encoding="utf-8")
    os.chmod(user_desktop, 0o755)

    return {
        "src_icon": src_icon,
        "icon_512": icon_512,
        "icon_256": icon_256,
        "app_desktop": app_desktop,
        "user_desktop": user_desktop,
    }


def _resolve_desktop_dir() -> Path:
    try:
        out = subprocess.check_output(["xdg-user-dir", "DESKTOP"], text=True, timeout=3).strip()
        if out:
            return Path(out)
    except Exception:
        pass
    zh = Path.home() / "桌面"
    return zh if zh.exists() else Path.home() / "Desktop"


def main() -> int:
    parser = argparse.ArgumentParser(description="Install Everyone's Game desktop icon and launcher")
    parser.add_argument("--regen-icon", action="store_true", help="Regenerate assets/icons/everyones-game.png")
    args = parser.parse_args()

    desktop_dir = _resolve_desktop_dir()
    applications_dir = Path.home() / ".local" / "share" / "applications"
    icons_dir = Path.home() / ".local" / "share" / "icons"

    paths = install_desktop_files(
        repo_root=ROOT,
        desktop_dir=desktop_dir,
        applications_dir=applications_dir,
        icons_dir=icons_dir,
        regen_icon=args.regen_icon,
    )

    if shutil.which("gio"):
        subprocess.run(["gio", "set", str(paths["user_desktop"]), "metadata::trusted", "true"], check=False)
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", str(applications_dir)], check=False)
    if shutil.which("gtk-update-icon-cache"):
        subprocess.run(["gtk-update-icon-cache", "-f", "-t", str(icons_dir / "hicolor")], check=False)

    print(f"Installed desktop icon: {paths['user_desktop']}")
    print(f"Installed app entry:    {paths['app_desktop']}")
    print(f"Installed 512px icon:   {paths['icon_512']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
