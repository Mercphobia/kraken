#!/usr/bin/env python3
"""Reject commit messages that break the format in docs/17-commit-and-language.md.

Mechanical checks only. Whether the body explains *why* is a review question;
this hook catches the parts a machine can settle so review spends its attention
elsewhere.

Runs as a commit-msg hook: git passes the message file as argv[1].
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

SUBJECT_MAX = 72
BODY_WRAP = 72

# Phase markers go stale the moment the plan moves, and a subject is not the
# place for a claim about where the work sits. The touched files already say it.
PHASE_PATTERNS = [
    r"\bphase\s*\d+",
    r"\bstep\s*\d+",
    r"\bpart\s*\d+",
    r"\bm\d+[a-z]?\b",
    r"\[wip\]",
    r"\bwip\b",
]

LEXICON = {
    "yang", "tidak", "dengan", "untuk", "dari", "kalau", "sudah", "belum",
    "bisa", "harus", "jangan", "atau", "juga", "saja", "kita", "karena",
    "sebagai", "dalam", "oleh", "pada", "tanpa", "setelah", "sebelum",
    "sampai", "semua", "hanya", "masih", "sebuah", "terhadap", "perbaiki",
    "tambah", "hapus", "ubah", "buat", "perbarui", "perbaikan", "tambahan",
}

COMMENT_PREFIX = "#"
SCISSORS = "------------------------ >8 ------------------------"


def strip_comments(text: str) -> str:
    lines = []
    for line in text.splitlines():
        if line.startswith(SCISSORS):
            break
        if line.startswith(COMMENT_PREFIX):
            continue
        lines.append(line)
    return "\n".join(lines)


def check(text: str) -> list[str]:
    cleaned = strip_comments(text).strip("\n")
    problems: list[str] = []

    if not cleaned.strip():
        return ["commit message is empty"]

    lines = cleaned.split("\n")
    subject = lines[0].strip()
    body = "\n".join(lines[1:]).strip()

    if len(subject) > SUBJECT_MAX:
        problems.append(
            f"subject is {len(subject)} chars, limit {SUBJECT_MAX}"
        )
    if subject.endswith("."):
        problems.append("subject must not end with a period")

    for pattern in PHASE_PATTERNS:
        if re.search(pattern, cleaned, re.IGNORECASE):
            problems.append(
                f"phase marker found (/{pattern}/): subjects must not carry "
                "a phase, step, or milestone label"
            )

    words = {w.strip(".,:;()[]{}'\"`!?").lower() for w in cleaned.split()}
    hits = sorted(words & LEXICON)
    if hits:
        problems.append(f"Indonesian words in message: {', '.join(hits)}")

    if not body:
        problems.append(
            "body is empty: state why the change exists "
            "(a body that restates the diff is not a why)"
        )

    for lineno, line in enumerate(body.split("\n"), 2):
        if len(line) > BODY_WRAP and not line.lstrip().startswith(("http", "-")):
            problems.append(
                f"body line {lineno} is {len(line)} chars, wrap at {BODY_WRAP}"
            )

    return problems


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: check_commit_msg.py <message-file>", file=sys.stderr)
        return 2

    text = Path(sys.argv[1]).read_text(encoding="utf-8")
    problems = check(text)

    if problems:
        print("commit message rejected:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print(
            "\nFormat: docs/17-commit-and-language.md",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
