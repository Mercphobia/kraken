"""Approval previews: diff lines built from the call's own arguments.

The dock shows the change before a person answers. The preview is derived from
the arguments and the file on disk -- the tool has not run yet -- and it says
how many lines it left out when the diff is longer than the cap.
"""

from __future__ import annotations

from pathlib import Path

from kraken.preview import CONTEXT_LINES, MAX_DIFF_LINES, diff_lines


def test_a_new_file_previews_as_one_added_block(tmp_path: Path) -> None:
    lines = diff_lines(
        "write", {"path": str(tmp_path / "new.txt"), "content": "one\ntwo"}, tmp_path
    )
    assert lines[0].startswith("--- a/")
    assert lines[1].startswith("+++ b/")
    assert lines[2].startswith("@@")
    assert "+one" in lines and "+two" in lines
    assert not any(line.startswith("-one") for line in lines)


def test_overwriting_shows_the_old_lines_as_removed(tmp_path: Path) -> None:
    target = tmp_path / "old.txt"
    target.write_text("alpha\nbeta\ngamma\n", encoding="utf-8")
    lines = diff_lines("write", {"path": str(target), "content": "alpha\nBETA\ngamma\n"}, tmp_path)
    assert "-beta" in lines and "+BETA" in lines
    assert " alpha" in lines, "unchanged neighbours stay as context"


def test_edit_replaces_old_with_new_in_the_preview(tmp_path: Path) -> None:
    target = tmp_path / "code.py"
    target.write_text("x = 1\ny = 2\n", encoding="utf-8")
    lines = diff_lines("edit", {"path": str(target), "old": "y = 2", "new": "y = 3"}, tmp_path)
    assert "-y = 2" in lines and "+y = 3" in lines


def test_an_edit_whose_old_text_is_absent_has_no_preview(tmp_path: Path) -> None:
    target = tmp_path / "code.py"
    target.write_text("x = 1\n", encoding="utf-8")
    assert diff_lines("edit", {"path": str(target), "old": "nope", "new": "y"}, tmp_path) == []


def test_a_write_that_changes_nothing_has_no_preview(tmp_path: Path) -> None:
    target = tmp_path / "same.txt"
    target.write_text("same\n", encoding="utf-8")
    assert diff_lines("write", {"path": str(target), "content": "same\n"}, tmp_path) == []


def test_relative_paths_resolve_against_the_workspace(tmp_path: Path) -> None:
    target = tmp_path / "rel.txt"
    target.write_text("a\n", encoding="utf-8")
    lines = diff_lines("write", {"path": "rel.txt", "content": "b\n"}, tmp_path)
    assert "-a" in lines and "+b" in lines


def test_a_long_diff_is_capped_and_says_how_many_lines_it_dropped(tmp_path: Path) -> None:
    content = "\n".join(f"line {i}" for i in range(MAX_DIFF_LINES + 50))
    lines = diff_lines("write", {"path": str(tmp_path / "big.txt"), "content": content}, tmp_path)
    assert len(lines) == MAX_DIFF_LINES + 1
    assert lines[-1].startswith("... (") and "more diff lines omitted)" in lines[-1]


def test_context_is_three_lines_either_side() -> None:
    assert CONTEXT_LINES == 3


def test_only_write_and_edit_have_previews(tmp_path: Path) -> None:
    assert diff_lines("shell", {"cmd": "echo hi"}, tmp_path) == []
    assert diff_lines("read", {"path": "x"}, tmp_path) == []


def test_apply_patch_preview_combines_files_without_writing(tmp_path: Path) -> None:
    first = tmp_path / "a.txt"
    first.write_text("one\n", encoding="utf-8")
    second = tmp_path / "b.txt"
    second.write_text("old\n", encoding="utf-8")
    lines = diff_lines(
        "apply_patch",
        {
            "edits": [
                {"path": "a.txt", "old": "one", "new": "two"},
                {"path": "b.txt", "old": "old", "new": "new"},
            ]
        },
        tmp_path,
    )
    assert "-one" in lines and "+two" in lines
    assert "-old" in lines and "+new" in lines
    assert first.read_text(encoding="utf-8") == "one\n"
