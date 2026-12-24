"""Attached images: sniffing, caps, provider wires, loop and the /image slash."""

from __future__ import annotations

import base64
import json
from pathlib import Path

import pytest

from kraken import images, server as server_mod
from kraken.config import load_config
from kraken.provider import (
    EchoProvider,
    _anthropic_messages,
    _openai_messages,
    _responses_input,
)
from kraken.runner import build_loop

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
GIF = b"GIF89a" + b"\x00" * 32
WEBP = b"RIFF\x00\x00\x00\x00WEBP" + b"\x00" * 32

BASE = """\
[provider]
base_url = "https://api.example.test/v1"
model = "gpt-test"
api_key_env = "TEST_KEY"
timeout_s = 5
stream = true
retries = 0

[budget]
max_tokens_per_turn = 120000
max_tool_calls_per_turn = 40
max_wall_s_per_turn = 900
max_delegation_depth = 3

[harness]
approval = "ask"
approval_timeout_s = 300
taint = "on"
sandbox = false
journal_fsync = true

[tui]
theme = "dark"

[agent]
identity_file = "IDENTITY.md"
authority = "unrestricted"
style = "terse"
"""


def test_media_type_is_sniffed_from_the_bytes() -> None:
    assert images.sniff_media_type(PNG) == "image/png"
    assert images.sniff_media_type(JPEG) == "image/jpeg"
    assert images.sniff_media_type(GIF) == "image/gif"
    assert images.sniff_media_type(WEBP) == "image/webp"
    with pytest.raises(images.ImageError):
        images.sniff_media_type(b"not an image")
    with pytest.raises(images.ImageError):
        images.sniff_media_type(b"")


def test_read_image_round_trips_and_caps(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    target = tmp_path / "shot.bin"
    target.write_bytes(PNG)
    part = images.read_image(target)
    assert part["type"] == "image" and part["media_type"] == "image/png"
    assert base64.b64decode(part["data"]) == PNG
    assert images.data_url(part) == f"data:image/png;base64,{part['data']}"

    monkeypatch.setattr(images, "IMAGE_MAX_BYTES", 8)
    with pytest.raises(images.ImageError):
        images.read_image(target)
    with pytest.raises(images.ImageError):
        images.read_image(tmp_path / "missing.png")


def test_content_parts_puts_text_first_and_enforces_the_count(tmp_path: Path) -> None:
    paths = []
    for number in range(5):
        path = tmp_path / f"i{number}.png"
        path.write_bytes(PNG)
        paths.append(path)
    parts = images.content_parts("what is this", paths[:2])
    assert parts[0] == {"type": "text", "text": "what is this"}
    assert [part["type"] for part in parts[1:]] == ["image", "image"]
    with pytest.raises(images.ImageError):
        images.content_parts("too many", paths)
    assert images.content_parts("just text", []) == "just text"


def test_each_wire_gets_its_own_image_shape(tmp_path: Path) -> None:
    path = tmp_path / "shot.png"
    path.write_bytes(PNG)
    parts = images.content_parts("what is this", [path])
    expected_b64 = base64.b64encode(PNG).decode("ascii")

    openai = _openai_messages([{"role": "user", "content": parts}])
    blocks = openai[0]["content"]
    assert isinstance(blocks, list)
    assert blocks[0] == {"type": "text", "text": "what is this"}
    assert blocks[1] == {
        "type": "image_url",
        "image_url": {"url": f"data:image/png;base64,{expected_b64}"},
    }

    _system, anthropic = _anthropic_messages([{"role": "user", "content": parts}])
    blocks = anthropic[0]["content"]
    assert blocks[1]["type"] == "image"
    assert blocks[1]["source"] == {
        "type": "base64",
        "media_type": "image/png",
        "data": expected_b64,
    }

    responses = _responses_input([{"role": "user", "content": parts}])
    blocks = responses[0]["content"]
    assert blocks[1]["type"] == "input_image"
    assert blocks[1]["image_url"].startswith("data:image/png;base64,")

    # A plain string still rides as a string on every wire.
    assert _openai_messages([{"role": "user", "content": "hi"}])[0]["content"] == "hi"
    assert _anthropic_messages([{"role": "user", "content": "hi"}])[1][0]["content"] == [
        {"type": "text", "text": "hi"}
    ]


def test_loop_turn_sends_the_image_parts_to_the_provider(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    path = tmp_path / "shot.png"
    path.write_bytes(PNG)
    provider = EchoProvider()
    loop, journal = build_loop(load_config(home / "config.toml"), home, provider=provider, env={})
    result = loop.run("what is this", images=[str(path)])
    assert result.answer == "what is this"
    sent = provider.seen[-1][-1]
    assert sent["role"] == "user"
    parts = sent["content"]
    assert isinstance(parts, list)
    assert parts[0] == {"type": "text", "text": "what is this"}
    assert parts[1]["type"] == "image" and parts[1]["media_type"] == "image/png"


class _Sink:
    def __init__(self) -> None:
        self.text = ""

    def write(self, chunk: str) -> int:
        self.text += chunk
        return len(chunk)

    def flush(self) -> None:
        return None

    def events(self) -> list[dict[str, object]]:
        return [json.loads(line) for line in self.text.splitlines() if line.strip()]


def drive(tmp_path: Path, home: Path, command: str, args: str = "") -> list[dict[str, object]]:
    sink = _Sink()
    srv = server_mod.StdioServer(
        session="s1",
        store=server_mod.SessionStore(tmp_path / "sessions", server_mod.SystemClock()),
        out=sink,
        model="m",
        version="0.1.0",
        home=home,
    )
    line = json.dumps({"t": "slash", "command": command, "args": args})
    assert srv.serve(iter([line])) == 0
    return sink.events()


def test_image_slash_starts_a_turn_with_the_image(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path / "kh"
    home.mkdir()
    (home / "config.toml").write_text(BASE, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("KRAKEN_PROVIDER", "echo")
    path = tmp_path / "shot.png"
    path.write_bytes(PNG)
    events = drive(tmp_path, home, "image", f"{path} what is this?")
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is True and "image:" in str(result["stdout"])
    end = next(event for event in events if event["t"] == "turn.end")
    assert end["answer"] == "what is this?"

    events = drive(tmp_path, home, "image", str(tmp_path / "missing.png"))
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is False and "image:" in str(result["stderr"])

    events = drive(tmp_path, home, "image", "")
    result = next(event for event in events if event["t"] == "slash.result")
    assert result["ok"] is False and result["code"] == 2
