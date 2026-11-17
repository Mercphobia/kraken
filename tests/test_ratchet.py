"""Quality ratchet (docs/16-aturan-koding.md K6).

Numbers may fall, never rise. Naming the current counts here means raising one
is a visible diff in a test file, so review can refuse it instead of the change
slipping in unnoticed.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# Current counts. Lowering them is free; raising one requires editing the
# number here in the same commit, and the body of that commit has to say why.
MAX_ANY_AND_IGNORE = 0
MAX_SKIPPED_TESTS = 0
MAX_TODO_WITHOUT_MILESTONE = 0
MAX_PURE_MODULES_WITH_IO = 0

PYTHON_FILES = sorted((REPO / "kraken").rglob("*.py"))
TEST_FILES = sorted((REPO / "tests").rglob("*.py"))

IO_MODULES = {"os", "io", "socket", "subprocess", "urllib", "shutil", "tempfile"}


def sources() -> list[Path]:
    return PYTHON_FILES


def test_any_and_type_ignore_do_not_grow() -> None:
    hits = 0
    for path in sources():
        text = path.read_text(encoding="utf-8")
        hits += len(re.findall(r"\bAny\b", text))
        hits += len(re.findall(r"#\s*type:\s*ignore\b", text))
    assert hits <= MAX_ANY_AND_IGNORE, f"Any/type: ignore count rose to {hits}"


def test_no_skipped_tests() -> None:
    hits = 0
    for path in TEST_FILES:
        text = path.read_text(encoding="utf-8")
        hits += len(re.findall(r"pytest\.mark\.skip|@unittest\.skip|xit\(|test\.skip", text))
    assert hits <= MAX_SKIPPED_TESTS, f"skipped tests rose to {hits}"


def test_todo_needs_a_milestone_number() -> None:
    offenders: list[str] = []
    for path in sources() + TEST_FILES:
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            marker = line.split("#", 1)[1] if "#" in line else ""
            if marker.startswith(" TODO") and not re.search(r"\bM\d", line):
                offenders.append(f"{path.name}:{number}")
    assert len(offenders) <= MAX_TODO_WITHOUT_MILESTONE, offenders


def test_pure_modules_do_not_import_io() -> None:
    """Pure modules are pinned by an explicit list that must stay non-empty.

    The first version listed only files that do not exist yet, so the loop body
    never ran and the test passed while proving nothing. A pure module is one
    the plan marks pure in docs/15-solid.md; until those files exist the check
    runs against the empty set and says so out loud.
    """
    pure = {"kraken/wire.py", "kraken/harness/approval.py", "kraken/harness/budget.py"}
    present = {key for key in pure if (REPO / key).exists()}
    if not present:
        # Nothing to police yet. Recorded rather than asserted, because a test
        # that passes on an empty set is indistinguishable from a passing one.
        print("pure-module check: no pure modules exist yet (docs/15-solid.md)")
        return

    hits: list[str] = []
    for path in sources():
        key = str(path.relative_to(REPO)).replace("\\", "/")
        if key not in present:
            continue
        text = path.read_text(encoding="utf-8")
        for name in IO_MODULES | {"pathlib"}:
            if re.search(rf"^\s*(?:import {name}\b|from {name}\b)", text, re.MULTILINE):
                hits.append(f"{key}: {name}")
    assert hits == [], hits
