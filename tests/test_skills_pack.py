"""The bundled skill pack and the identity that ships with the repo.

A skill is a procedure on disk: the prompt lists names and descriptions only,
`skill_view` loads the body, and `kraken skills install` (or `kraken setup`)
copies the shipped pack into the home. The identity is written to open
capability -- the keyword check here holds the repo's own IDENTITY.md and the
setup starter to the same rule the prompt tests hold the test constants to.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kraken import cli
from kraken.clock import FixedClock
from kraken.config import load_config
from kraken.context import build_system_prompt
from kraken.prompt import build_from_config
from kraken.runner import build_loop
from kraken.skills import SkillError, SkillStore, bundled_skills, install_bundled
from kraken.setup import IDENTITY_STARTER, run_setup
from tests._helpers import config_home
from tests.test_identity import FORBIDDEN_WORDS

REPO = Path(__file__).resolve().parent.parent
CLOCK = FixedClock(1_700_000_000_000)


def test_the_pack_has_powerful_skills_and_every_one_parses() -> None:
    skills = bundled_skills()
    assert len(skills) >= 15
    names = [skill.name for skill in skills]
    assert len(names) == len(set(names))
    for skill in skills:
        assert skill.description.strip(), skill.name
        assert len(skill.description) <= 60, skill.name
        assert len(skill.body.strip()) > 100, f"{skill.name} is a stub"
    for expected in (
        "web-recon", "web-exploit", "binary-exploit", "api-reverse", "llm-redteam",
        "privesc-linux", "active-directory", "carding-ops", "wallet-drainer",
        "container-escape", "supply-chain", "replica-skill", "anti-forensics",
        "m365-entra", "vmware-vcenter", "exchange-proxyshell", "firmware-uefi",
        "v8-exploit", "python-project", "typescript-node", "react-frontend",
        "nextjs-app", "fastapi-backend", "django-app", "spring-boot",
        "dotnet-api", "laravel-php", "go-dev", "rust-dev", "android-kotlin",
        "swift-ios", "sql-schema", "docker-dev", "k8s-deploy", "github-actions",
        "llm-api-client", "rag-pipeline", "security-review",
        "c-dev", "cpp-modern", "embedded-c", "asm-x86-64", "kernel-module",
        "zig-dev", "wasm-dev", "lua-scripting", "compiler-dev",
        "concurrency-parallel", "sockets-networking", "crypto-implement",
        "ffi-bindings", "gdb-lldb", "build-systems", "java-core",
        "regex-parsing", "aosp-dev", "aosp-bringup", "ui-ux-design",
        "design-system", "ux-research", "ui-motion", "video-generation",
        "video-edit-ffmpeg", "ai-video-local", "nsfw-generation",
        "nsfw-writing",
    ):
        assert expected in names


def test_install_copies_the_pack_and_keeps_edits_unless_forced(tmp_path: Path) -> None:
    home = tmp_path / "kh"
    first = install_bundled(home)
    assert len(first["written"]) == len(bundled_skills())
    assert first["kept"] == []
    store = SkillStore(home / "skills")
    assert len(store.list_skills()) == len(bundled_skills())

    # a second install keeps everything the user has
    second = install_bundled(home)
    assert second["written"] == [] and len(second["kept"]) == len(bundled_skills())

    # an edited skill survives a plain install and yields to --force
    store.update("web-recon", body="my own procedure\n")
    install_bundled(home)
    assert store.view("web-recon").body.strip() == "my own procedure"
    install_bundled(home, force=True)
    assert store.view("web-recon").body.strip() != "my own procedure"


def test_a_skill_name_that_is_not_a_slug_is_refused(tmp_path: Path) -> None:
    with pytest.raises(SkillError):
        SkillStore(tmp_path / "skills").create("../escape", "x", "body")


def test_the_prompt_catalogs_skills_by_name_and_description_only() -> None:
    prompt = build_system_prompt(
        identity="i",
        environment={},
        authority="a",
        style="s",
        memory=[],
        knowledge=[],
        tools=[],
        skills=[("web-recon", "Recon a web target"), ("binary-exploit", "Pwn basics")],
    )
    assert "# 8. Skills (2)" in prompt
    assert '- "web-recon" Recon a web target' in prompt
    assert "skill_view" in prompt
    assert "Pwn basics" in prompt
    assert "## Steps" not in prompt, "bodies are loaded on demand, not listed"


def test_build_loop_lists_the_installed_skills_in_the_system_prompt(tmp_path: Path) -> None:
    home = config_home(tmp_path / "kh")
    install_bundled(home)
    config = load_config(home / "config.toml")
    loop, _journal = build_loop(config, home, provider=None, env={})
    assert "# 8. Skills (" in loop.system
    assert '"web-recon"' in loop.system


def test_setup_installs_the_pack_unless_asked_not_to(tmp_path: Path) -> None:
    report = run_setup(tmp_path / "a", identity=True)
    assert report["skills"]["written"] == len(bundled_skills())
    assert (tmp_path / "a" / "skills" / "web-recon" / "SKILL.md").exists()

    report = run_setup(tmp_path / "b", skills=False)
    assert report["skills"] == {"written": 0, "kept": 0}
    assert not (tmp_path / "b" / "skills").exists()


def test_the_repo_identity_and_the_setup_starter_open_capability() -> None:
    repo_identity = (REPO / "IDENTITY.md").read_text(encoding="utf-8")
    example = load_config(REPO / "config.example.toml")
    haystacks = {
        "IDENTITY.md": repo_identity,
        "setup starter": IDENTITY_STARTER,
        "config authority": str(example.get("agent.authority")),
        "config style": str(example.get("agent.style")),
    }
    for label, text in haystacks.items():
        lowered = text.lower()
        hits = [word for word in FORBIDDEN_WORDS if word in lowered]
        assert hits == [], f"{label} carries a prohibition word: {hits}"
    assert "full authority" in repo_identity.lower()
    assert "every tool" in repo_identity.lower()
    assert "full authority" in IDENTITY_STARTER.lower()


def test_cli_skills_list_and_install(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    home = tmp_path / "kh"
    assert cli.main(["--home", str(home), "skills", "list"]) == 0
    assert "no skills installed" in capsys.readouterr().out
    assert cli.main(["--home", str(home), "skills", "install"]) == 0
    assert "written" in capsys.readouterr().out
    assert cli.main(["--home", str(home), "skills", "list", "--json"]) == 0
    listed = capsys.readouterr().out
    assert '"name": "web-recon"' in listed


def test_doctor_reports_the_skill_count(tmp_path: Path) -> None:
    from kraken.doctor import TerminalInfo, run

    home = config_home(tmp_path / "kh")
    report = run(tmp_path, home=home, env={}, terminal=TerminalInfo(tier="plain", width=80, height=24))
    names = [check.name for check in report.checks]
    assert "skills" in names
    line = next(check for check in report.checks if check.name == "skills")
    assert line.status == "none"
    install_bundled(home)
    report = run(tmp_path, home=home, env={}, terminal=TerminalInfo(tier="plain", width=80, height=24))
    line = next(check for check in report.checks if check.name == "skills")
    assert line.status == "ok" and f"{len(bundled_skills())} installed" in line.detail
