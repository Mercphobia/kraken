"""Import direction is enforced by AST, not by remembering (docs/15-solid.md D).

Grepping for a name is a coarse test that a docstring can defeat; parsing the
actual `import` statements cannot be fooled that way. This is the test the
milestone's done-criteria names explicitly, including the revert-check: the
allowlist is built so that breaking one rule makes exactly one test red.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

FORBIDDEN: dict[str, set[str]] = {
    "kraken.loop": {"subprocess", "urllib", "socket", "http"},
    # approval reads the tool declaration by design: `risk` and `reversible`
    # ARE the decision. The earlier rule forbidding this import was wrong, and
    # enforcing it would have forced a duplicate ToolSpec type.
    "kraken.tools": {"kraken.harness", "kraken.loop"},
    "kraken.journal": {"kraken.session"},
    "kraken.clock": {"kraken.journal", "kraken.session", "kraken.loop"},
    "kraken.store": {"kraken.session", "kraken.loop"},
    "kraken.config": {"kraken.session", "kraken.loop", "kraken.journal"},
    # The harness decides ("does this need a person") and records ("what
    # happened"); it never runs the tool and never drives a turn. `run.py` is
    # the one file that spawns a process, by design (docs/15-solid.md).
    "kraken.harness.approval": {"kraken.loop", "kraken.provider"},
    "kraken.harness.audit": {"kraken.loop", "kraken.provider"},
    "kraken.harness.run": {"kraken.loop", "kraken.provider", "kraken.harness"},
}


def module_name(path: Path) -> str:
    relative = path.relative_to(REPO).with_suffix("")
    return ".".join(relative.parts)


def imported_roots(path: Path) -> set[str]:
    """Absolute imports plus relative ones resolved to a full module path.

    The first version skipped `node.level != 0`, so `from .session import X`
    inside journal.py (exactly the import the test exists to forbid) was
    invisible to it.
    """
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    package = module_name(path).rsplit(".", 1)[0]
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                found.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0:
                if node.module:
                    found.add(node.module)
                continue
            base = package.split(".")[: len(package.split(".")) - (node.level - 1)]
            target = ".".join([*base, node.module]) if node.module else ".".join(base)
            found.add(target)
    return found


def python_files() -> list[Path]:
    return sorted((REPO / "kraken").rglob("*.py"))


def test_kraken_package_exists() -> None:
    assert python_files(), "no modules to check: the package did not import"


def test_no_forbidden_imports() -> None:
    violations: list[str] = []
    for path in python_files():
        name = module_name(path)
        banned = FORBIDDEN.get(name, set())
        for root in imported_roots(path):
            roots = {root, root.split(".")[0]}
            hits = roots & banned
            for hit in sorted(hits):
                violations.append(f"{name} imports {hit}")
    assert violations == []


def test_journal_knows_nothing_about_sessions() -> None:
    # Kept as its own test because it is the rule most likely to be broken by
    # a "convenience" import while writing session.py.
    assert not {
        target for target in imported_roots(REPO / "kraken" / "journal.py")
        if "session" in target
    }


def test_relative_import_is_resolved_not_ignored(tmp_path: Path) -> None:
    # The detector must see `from .session import X`, and a test that ships a
    # file it never parses would hide the same bug it is named for.
    probe = REPO / "kraken" / "_probe_relative.py"
    probe.write_text("from .session import Session\n", encoding="utf-8")
    try:
        assert "kraken.session" in imported_roots(probe)
    finally:
        probe.unlink()
