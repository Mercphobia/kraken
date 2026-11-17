"""Skills (docs/10-skills.md): SKILL.md files, loaded on demand.

A skill is a procedure on disk with a short frontmatter description. These
tests pin the file format, the name rules, and the write notification:
changing a procedure is a behaviour change, so every mutation reports
itself through the on_write hook the journal wiring will use.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken.skills import SkillError, SkillStore, parse_skill


def test_parse_skill_reads_frontmatter_and_body() -> None:
    skill = parse_skill(
        "---\nname: deploy-vps\ndescription: Deploy to the VPS over SSH\n---\nrun the script\n",
        Path("deploy-vps/SKILL.md"),
    )
    assert skill.name == "deploy-vps"
    assert skill.description == "Deploy to the VPS over SSH"
    assert skill.body == "run the script\n"


def test_parse_skill_refuses_a_missing_description() -> None:
    with pytest.raises(SkillError):
        parse_skill("---\nname: vague\n---\nbody\n", Path("vague/SKILL.md"))


def test_parse_skill_refuses_an_overlong_description() -> None:
    # why: 60 characters is the plan's cap; the description is what gets read
    # to decide whether to load the skill at all.
    with pytest.raises(SkillError):
        parse_skill(
            "---\nname: wordy\ndescription: " + "x" * 61 + "\n---\nbody\n",
            Path("wordy/SKILL.md"),
        )


def test_store_round_trip_and_write_notifications(tmp_path: Path) -> None:
    writes: list[tuple[str, str]] = []
    store = SkillStore(tmp_path, on_write=lambda action, name: writes.append((action, name)))
    store.create("deploy-vps", "Deploy to the VPS over SSH", "run the script\n")
    assert [skill.name for skill in store.list_skills()] == ["deploy-vps"]
    assert store.view("deploy-vps").body == "run the script\n"

    store.update("deploy-vps", body="run the new script\n")
    assert store.view("deploy-vps").body == "run the new script\n"

    store.delete("deploy-vps")
    assert store.list_skills() == []
    assert writes == [
        ("create", "deploy-vps"),
        ("update", "deploy-vps"),
        ("delete", "deploy-vps"),
    ]


def test_view_of_a_missing_skill_is_an_error_not_an_empty_skill(tmp_path: Path) -> None:
    store = SkillStore(tmp_path)
    with pytest.raises(SkillError):
        store.view("not-there")


def test_skill_names_are_slugs(tmp_path: Path) -> None:
    store = SkillStore(tmp_path)
    with pytest.raises(SkillError):
        store.create("Not A Slug!", "description", "body")
    with pytest.raises(SkillError):
        store.create("../escape", "description", "body")
