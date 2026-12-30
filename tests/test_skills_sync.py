"""Tests for scripts/sync_skills.py and 9-skill parity."""

from __future__ import annotations

import shutil
from pathlib import Path

from scripts.sync_skills import check_skills, main, sync_skills
from tools.assets.wave1_workspace_contracts import SKILL_NAMES

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_repo_skills_match_contracts_and_parity() -> None:
    errors = check_skills(REPO_ROOT)
    assert errors == [], f"Unexpected skill sync errors: {errors}"
    for name in SKILL_NAMES:
        assert (REPO_ROOT / ".agents" / "skills" / name / "SKILL.md").is_file()
        assert (REPO_ROOT / ".claude" / "skills" / name / "SKILL.md").is_file()
    assert main(["--check", "--root", str(REPO_ROOT)]) == 0


def test_sync_skills_check_fails_on_drift_in_tmp_path(tmp_path: Path) -> None:
    shutil.copytree(REPO_ROOT / ".agents", tmp_path / ".agents")
    sync_skills(tmp_path)
    assert check_skills(tmp_path) == []

    # Introduce content drift in .claude/skills
    target = tmp_path / ".claude" / "skills" / SKILL_NAMES[0] / "SKILL.md"
    target.write_text(target.read_text(encoding="utf-8") + "\n# drift\n", encoding="utf-8")

    errors = check_skills(tmp_path)
    assert any("content drift" in err for err in errors)
    assert main(["--check", "--root", str(tmp_path)]) == 1

    # Re-syncing repairs drift and removes stale files
    stale = tmp_path / ".claude" / "skills" / "stale-skill" / "SKILL.md"
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_text("stale", encoding="utf-8")

    sync_skills(tmp_path)
    assert not stale.exists()
    assert check_skills(tmp_path) == []
