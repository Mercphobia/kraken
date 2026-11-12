#!/usr/bin/env python3
"""Fail on Indonesian text or undeclared non-ASCII outside docs/.

Two independent signals, because they catch different mistakes: a lexicon
hit catches translated prose and identifiers, a non-ASCII scan catches
characters that slipped in without a word boundary to match on.

The lexicon is deliberately small. A large list produces false positives on
English words and gets widened until it passes everything; a short list of
function words that essentially never appear in English source is cheaper to
keep honest.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

LEXICON = {
    "yang", "tidak", "dengan", "untuk", "dari", "kalau", "sudah", "belum",
    "bisa", "harus", "sedang", "jangan", "atau", "juga", "saja", "kita",
    "mereka", "karena", "sebagai", "dalam", "akan", "oleh", "pada", "lebih",
    "tanpa", "setelah", "sebelum", "sampai", "semua", "hanya", "masih",
    "haruslah", "sebuah", "terhadap", "begitu", "masing", "sendiri",
    # Words that show up as UI labels and identifier fragments. Function words
    # alone miss a label like "Simpan Perubahan" because neither word is
    # grammatical glue, so the lexicon also carries the common action and
    # noun vocabulary that gets translated by accident.
    "simpan", "perubahan", "berkas", "berkasnya", "pengaturan", "pengguna",
    "memori", "konfirmasi", "batal", "lanjut", "keluar", "masuk", "cari",
    "hapus", "tambah", "ubah", "buat", "jalankan", "berhenti", "selesai",
    "gagal", "kesalahan", "kesalahan", "pesan", "daftar", "riwayat", "sesi",
    "panel", "judul", "tombol", "pilihan", "hasil", "proses", "waktu",
    "jumlah", "hitung", "anggaran", "berkas", "perintah", "laporan",
}
# Duplicates above are harmless, but "sesi" collides with nothing English while
# "proses" is a valid English verb; drop the risky ones rather than live with
# false positives that train the author to add waiver markers.
LEXICON -= {"proses", "panel", "hasil", "masih", "sedang"}
# Words that are also English or legitimate identifiers; listing them would
# make the check unusable. Ada is both a name and an Indonesian copula, akan
# appears in English technical writing as a rare verb, ini and itu are too
# short to distinguish from substrings.
EXEMPT_WORDS = {"ada", "akan", "ini", "itu", "sama", "atas", "bila"}

TEXT_SUFFIXES = {
    ".py", ".ts", ".mts", ".js", ".mjs", ".json", ".md", ".toml", ".yaml",
    ".yml", ".sh", ".txt", ".cfg", ".ini",
}
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "build", "dist"}
SKIP_FILES = {"check_language.py", "check_commit_msg.py"}

# docs/ is the one place Indonesian is allowed: the plan is read by exactly
# one person and translating it would lose precision for that reader.
LANG_ALLOW_PREFIXES = ("docs/",)
# A fixture may need non-ASCII to prove encoding handling. It declares itself
# on an early line so the exception is visible in review, not implicit.
NONASCII_MARKER = "allow-non-ascii"
MARKER_SCAN_LINES = 3


def tracked_text_files() -> list[Path]:
    """Files git would commit: tracked plus untracked-but-not-ignored.

    `git ls-files` alone sees only committed files, so a gate built on it
    reports "ok (3 files)" while every new module goes unscanned — green on
    code it never read.
    """
    files: list[Path] = []
    for rel in _git_paths(["ls-files", "-z"]):
        files.append(REPO / rel)
    for rel in _git_paths(["ls-files", "--others", "--exclude-standard", "-z"]):
        files.append(REPO / rel)

    selected = []
    for path in files:
        if path.suffix not in TEXT_SUFFIXES:
            continue
        if path.name in SKIP_FILES:
            continue
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file():
            continue
        selected.append(path)
    return sorted(set(selected))


def _git_paths(arguments: list[str]) -> list[str]:
    out = subprocess.run(
        ["git", *arguments],
        cwd=REPO,
        capture_output=True,
        check=True,
    ).stdout.decode()
    return [rel for rel in out.split("\x00") if rel]


def has_marker(text: str, marker: str) -> bool:
    head = "\n".join(text.splitlines()[:MARKER_SCAN_LINES])
    return marker in head


def scan(path: Path) -> list[str]:
    rel = path.relative_to(REPO).as_posix()
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return [f"{rel}: not valid UTF-8"]

    problems: list[str] = []
    lang_allowed = rel.startswith(LANG_ALLOW_PREFIXES)

    if not lang_allowed and not has_marker(text, "allow-language"):
        # Match whole words with word boundaries rather than splitting on
        # whitespace: a string literal like "Panel Memori" has no whitespace
        # before the quote, so a split-based scan reads `"Panel` and misses it.
        hits = sorted(
            word
            for word in LEXICON - EXEMPT_WORDS
            if re.search(rf"\b{word}\b", text, re.IGNORECASE)
        )
        if len(hits) >= 2:
            problems.append(
                f"{rel}: Indonesian words found: {', '.join(hits)}"
            )

    # docs/ is exempt from the ASCII scan too. The em dash in a heading is
    # documentation structure, and a plan file is not shipped text; scanning it
    # would only teach the author to replace punctuation to satisfy a checkbox.
    if not lang_allowed and not has_marker(text, NONASCII_MARKER):
        for lineno, line in enumerate(text.splitlines(), 1):
            bad = [ch for ch in line if ord(ch) > 0x7E]
            if bad:
                shown = ", ".join(f"U+{ord(ch):04X}" for ch in bad[:3])
                problems.append(
                    f"{rel}:{lineno}: non-ASCII {shown} "
                    f"(declare '{NONASCII_MARKER}' on an early line if intended)"
                )
                break

    return problems


def main() -> int:
    problems: list[str] = []
    files = tracked_text_files()
    for path in files:
        problems.extend(scan(path))

    if problems:
        print("language check failed:", file=sys.stderr)
        for problem in problems:
            print(f"  {problem}", file=sys.stderr)
        print(
            f"\n{len(problems)} problem(s) in {len(files)} files. "
            "See docs/17-commit-and-language.md.",
            file=sys.stderr,
        )
        return 1

    print(f"language check ok ({len(files)} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
