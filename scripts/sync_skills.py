#!/usr/bin/env python3
"""Mirror `.agents/skills/` -> `.claude/skills/` and verify skill contracts.

Usage:
    python3 scripts/sync_skills.py          # sync .agents/skills -> .claude/skills
    python3 scripts/sync_skills.py --check  # verify parity, frontmatter, and SKILL_NAMES
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.assets.wave1_workspace_contracts import SKILL_NAMES  # noqa: E402


def parse_frontmatter(text: str) -> dict[str, str]:
    """Parse minimal YAML frontmatter (`name` and `description`) using stdlib only."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        raise ValueError("missing opening '---' YAML frontmatter delimiter")
    end_idx = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise ValueError("missing closing '---' YAML frontmatter delimiter")

    data: dict[str, str] = {}
    for raw_line in lines[1:end_idx]:
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in raw_line:
            continue
        key, val = raw_line.split(":", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and ((val[0] == '"' and val[-1] == '"') or (val[0] == "'" and val[-1] == "'")):
            val = val[1:-1]
        data[key] = val
    return data


def _collect_files(base_dir: Path) -> dict[Path, bytes]:
    if not base_dir.is_dir():
        return {}
    files: dict[Path, bytes] = {}
    for path in sorted(base_dir.rglob("*")):
        if path.is_file():
            files[path.relative_to(base_dir)] = path.read_bytes()
    return files


def validate_skills(agents_dir: Path) -> list[str]:
    """Validate SKILL_NAMES coverage and YAML frontmatter under `.agents/skills/`."""
    errors: list[str] = []
    if not agents_dir.is_dir():
        return [f"missing skills directory: {agents_dir}"]

    for skill_name in SKILL_NAMES:
        skill_md = agents_dir / skill_name / "SKILL.md"
        if not skill_md.is_file():
            errors.append(f"missing skill file: {skill_md}")
            continue
        try:
            text = skill_md.read_text(encoding="utf-8")
            fm = parse_frontmatter(text)
        except Exception as exc:
            errors.append(f"invalid frontmatter in {skill_md}: {exc}")
            continue

        if fm.get("name") != skill_name:
            errors.append(f"{skill_md}: frontmatter 'name' must be {skill_name!r}, got {fm.get('name')!r}")
        if not fm.get("description"):
            errors.append(f"{skill_md}: frontmatter 'description' must be non-empty")

    return errors


def sync_skills(root: Path) -> None:
    """Mirror `.agents/skills/` -> `.claude/skills/`, deleting stale files."""
    agents_dir = root / ".agents" / "skills"
    claude_dir = root / ".claude" / "skills"

    errors = validate_skills(agents_dir)
    if errors:
        raise ValueError("; ".join(errors))

    src_files = _collect_files(agents_dir)
    claude_dir.mkdir(parents=True, exist_ok=True)

    # Delete stale files in .claude/skills/
    dst_files = _collect_files(claude_dir)
    for rel_path in dst_files:
        if rel_path not in src_files:
            (claude_dir / rel_path).unlink()

    # Remove empty directories in .claude/skills/
    for dir_path in sorted(claude_dir.rglob("*"), reverse=True):
        if dir_path.is_dir() and not any(dir_path.iterdir()):
            dir_path.rmdir()

    # Copy/update files from .agents/skills/
    for rel_path, content in src_files.items():
        target = claude_dir / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.is_file() or target.read_bytes() != content:
            shutil.copy2(agents_dir / rel_path, target)


def check_skills(root: Path) -> list[str]:
    """Verify SKILL_NAMES coverage, valid frontmatter, and byte-for-byte parity."""
    agents_dir = root / ".agents" / "skills"
    claude_dir = root / ".claude" / "skills"

    errors = validate_skills(agents_dir)
    src_files = _collect_files(agents_dir)
    dst_files = _collect_files(claude_dir)

    missing = sorted(set(src_files) - set(dst_files))
    extra = sorted(set(dst_files) - set(src_files))
    for rel in missing:
        errors.append(f"missing in .claude/skills: {rel}")
    for rel in extra:
        errors.append(f"stale file in .claude/skills: {rel}")

    for rel in sorted(set(src_files) & set(dst_files)):
        if src_files[rel] != dst_files[rel]:
            errors.append(f"content drift between .agents/skills and .claude/skills: {rel}")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync and verify .agents/skills -> .claude/skills.")
    parser.add_argument("--check", action="store_true", help="Verify parity and frontmatter without modifying files.")
    parser.add_argument("--root", type=Path, default=REPO_ROOT, help="Repository root path.")
    args = parser.parse_args(argv)

    root = args.root.resolve()
    if args.check:
        errors = check_skills(root)
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        print("skills_sync: OK")
        return 0

    try:
        sync_skills(root)
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print("skills_sync: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
