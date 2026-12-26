"""Installing a skill pack from a local folder or zip archive."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

from kraken import cli
from kraken.skills import SkillError, SkillStore, install_source


def _write_skill(root: Path, name: str, description: str = "A test skill") -> Path:
    directory = root / name
    directory.mkdir(parents=True, exist_ok=True)
    (directory / "SKILL.md").write_text(
        f"---\nname: {name}\ndescription: {description}\n---\nbody\n", encoding="utf-8"
    )
    (directory / "notes.md").write_text("extra file\n", encoding="utf-8")
    return directory


def test_install_source_copies_skill_directories_with_extras(tmp_path: Path) -> None:
    source = tmp_path / "pack"
    source.mkdir()
    _write_skill(source, "alpha")
    _write_skill(source, "beta")
    home = tmp_path / "home"

    report = install_source(home, source)

    assert report["installed"] == ["alpha", "beta"]
    assert (home / "skills" / "alpha" / "notes.md").read_text(encoding="utf-8") == "extra file\n"
    assert [skill.name for skill in SkillStore(home / "skills").list_skills()] == ["alpha", "beta"]


def test_install_source_skips_existing_unless_forced(tmp_path: Path) -> None:
    source = tmp_path / "pack"
    source.mkdir()
    _write_skill(source, "alpha", "First")
    home = tmp_path / "home"
    install_source(home, source)

    changed = tmp_path / "changed"
    changed.mkdir()
    _write_skill(changed, "alpha", "Second")
    skipped = install_source(home, changed)
    assert skipped["skipped"] == ["alpha"]
    assert SkillStore(home / "skills").view("alpha").description == "First"

    updated = install_source(home, changed, force=True)
    assert updated["updated"] == ["alpha"]
    assert SkillStore(home / "skills").view("alpha").description == "Second"


def test_install_source_reads_zip_and_rejects_escape_entries(tmp_path: Path) -> None:
    source = tmp_path / "pack"
    source.mkdir()
    _write_skill(source, "alpha")
    archive = tmp_path / "pack.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.write(source / "alpha" / "SKILL.md", "alpha/SKILL.md")
    home = tmp_path / "home"

    report = install_source(home, archive)
    assert report["installed"] == ["alpha"]

    bad = tmp_path / "bad.zip"
    with zipfile.ZipFile(bad, "w") as bundle:
        bundle.writestr("../evil/SKILL.md", "---\nname: evil\ndescription: bad\n---\n")
    try:
        install_source(tmp_path / "home2", bad)
    except SkillError as error:
        assert "escapes archive" in str(error)
    else:
        raise AssertionError("expected SkillError")


def test_cli_skills_install_from_folder(tmp_path: Path, capsys) -> None:
    source = tmp_path / "pack"
    source.mkdir()
    _write_skill(source, "alpha")
    home = tmp_path / "home"

    assert cli.main(["--home", str(home), "skills", "install", "--from", str(source), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["installed"] == ["alpha"]
