"""The local plan backup script copies docs/ outside the repo and keeps ten."""

from __future__ import annotations

import os
import subprocess
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SCRIPT = REPO / "scripts" / "backup-plan.sh"


def test_backup_plan_writes_a_tarball_and_prunes_to_ten(tmp_path: Path) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "plan.md").write_text("plan\n", encoding="utf-8")
    out = tmp_path / "backups"
    env = {
        **os.environ,
        "KRAKEN_PLAN_DIR": str(docs),
        "KRAKEN_PLAN_BACKUP_DIR": str(out),
    }
    for _ in range(12):
        result = subprocess.run(
            ["bash", str(SCRIPT)], cwd=REPO, env=env, capture_output=True, text=True
        )
        assert result.returncode == 0, result.stderr
    archives = sorted(out.glob("plan-*.tar.gz"))
    assert len(archives) == 10
    listed = subprocess.run(
        ["tar", "-tzf", str(archives[-1])], capture_output=True, text=True, check=True
    )
    assert "plan.md" in listed.stdout
