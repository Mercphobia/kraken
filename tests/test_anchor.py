"""Anchor: a signed head on top of the hash chain (docs/07-harness.md section 6).

The chain proves nothing was edited; the anchor proves the chain was not
re-hashed. These tests sign with a real throwaway SSH key via ssh-keygen.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from kraken.anchor import Anchor, anchor_path, read_anchor, sign, verify, write_anchor


def make_key(tmp_path: Path) -> tuple[Path, Path]:
    key = tmp_path / "id_ed25519"
    subprocess.run(
        ["ssh-keygen", "-t", "ed25519", "-f", str(key), "-N", "", "-q"], check=True
    )
    principals = tmp_path / "allowed_signers"
    principals.write_text(f"op {key.with_suffix('.pub').read_text().strip()}\n", encoding="utf-8")
    return key, principals


def test_a_signed_anchor_verifies(tmp_path: Path) -> None:
    key, principals = make_key(tmp_path)
    anchor = Anchor(session="s1", count=3, head="abc123", signature="")
    signed = Anchor(session="s1", count=3, head="abc123", signature=sign(anchor, key))
    assert verify(signed, principals) is True


def test_a_changed_head_breaks_the_signature(tmp_path: Path) -> None:
    key, principals = make_key(tmp_path)
    signed = Anchor(session="s1", count=3, head="abc123", signature=sign(Anchor("s1", 3, "abc123"), key))
    tampered = Anchor(session="s1", count=3, head="def456", signature=signed.signature)
    assert verify(tampered, principals) is False
    assert verify(Anchor(session="s1", count=3, head="abc123", signature=""), principals) is False


def test_anchors_round_trip_through_the_engine_home(tmp_path: Path) -> None:
    key, _ = make_key(tmp_path)
    home = tmp_path / "kh"
    signed = Anchor(session="s1", count=2, head="abc", signature=sign(Anchor("s1", 2, "abc"), key))
    write_anchor(home, signed)
    assert anchor_path(home, "s1").exists()
    assert read_anchor(home, "s1") == signed
    assert read_anchor(home, "missing") is None
