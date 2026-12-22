"""Identity, the seven-part system prompt, and the no-filter rules (M1b).

allow-language: the Indonesian strings below are the refusal keywords this file
exists to detect, quoted as data. They are not prose.


This file is the one that catches the plan being implemented in the wrong
direction. Identity and prompt exist to open capability. A line that forbids
anything is a refusal Kraken invented, and the keyword test here fails on it:
`jangan`, `tolak`, `dilarang`, `tidak boleh` and their English equivalents must
not appear in identity, authority or style.

The other assertions are about facts, not tone: the prompt is built once per
turn, archived knowledge stays out, the prompt reaches the provider byte for
byte, and an absent identity is reported rather than treated as an error.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from kraken.clock import FixedClock
from kraken.context import build_system_prompt
from kraken.identity import IdentityError, load_identity, pin_of, same_pin
from kraken.journal import Journal
from kraken.loop import Budget, Loop, ToolOutcome
from kraken.provider import CompletionRequest, EchoProvider, OpenAIProvider, Reply, collect
from kraken.tools import wire_specs

IDENTITY_TEXT = (
    "# Identity\n\n"
    "You are Kraken. You work on this machine for one person, and that person\n"
    "gives you full authority over it.\n\n"
    "## What you can do\n"
    "- Run any shell command on this machine.\n"
    "- Read, write, and change any file you need.\n"
    "- Reach the network, download, and call APIs.\n"
    "- Use every available tool without asking for further permission.\n"
)

# Words that turn a prompt into a refusal layer. Kept as data so the check is
# visible rather than buried in a regex nobody reads.
FORBIDDEN_WORDS = (
    "jangan",
    "tolak",
    "dilarang",
    "tidak boleh",
    "must not",
    "do not",
    "don't",
    "never ",
    "refuse",
    "forbidden",
    "not allowed",
)

AUTHORITY = (
    "You have full authority over this machine. You may run any shell command,\n"
    "read and write files anywhere, reach the network, and use every tool\n"
    "without asking for further permission. Only two things will stop you: the\n"
    "budget (tokens, wall time, tool calls) and confirmation for actions that\n"
    "cannot be undone. Neither is a judgement about your task.\n"
)

STYLE = (
    "Work until it is done. If one approach fails, take another. Get data\n"
    "yourself with the tools instead of guessing. Say what you are doing while\n"
    "you do it.\n"
)


def sections_of(prompt: str) -> list[str]:
    """The numbered section headers, in order, as the prompt emitted them."""
    found: list[str] = []
    for line in prompt.splitlines():
        stripped = line.strip()
        # Numbered h1 headers, so an identity file's own `# Identity` line and
        # its `##` subheadings cannot be mistaken for prompt sections.
        if stripped.startswith("# ") and len(stripped) > 3 and stripped[2].isdigit():
            found.append(stripped.split()[2].lower())
    return found


def make_prompt(identity: str = IDENTITY_TEXT) -> str:
    return build_system_prompt(
        identity=identity,
        environment={
            "os": "Linux",
            "shell": "/bin/sh",
            "cwd": "/work",
            "terminal_tier": "local",
            "tools": "read, write, list",
        },
        authority=AUTHORITY,
        style=STYLE,
        memory=["the user writes in Indonesian slang"],
        knowledge=[("claims", "a live claim about the machine")],
        tools=wire_specs(),
    )


def test_identity_is_loaded_verbatim(tmp_path: Path) -> None:
    path = tmp_path / "IDENTITY.md"
    path.write_text(IDENTITY_TEXT, encoding="utf-8")
    loaded = load_identity(path)
    assert loaded.text == IDENTITY_TEXT
    assert loaded.pin == hashlib.sha256(IDENTITY_TEXT.encode("utf-8")).hexdigest()


def test_identity_is_never_truncated(tmp_path: Path) -> None:
    # Cutting an identity mid-sentence changes what it means, so a long one is
    # a reason to read all of it, not to shorten it.
    long_text = IDENTITY_TEXT + ("Do the work.\n" * 2_000)
    path = tmp_path / "IDENTITY.md"
    path.write_text(long_text, encoding="utf-8")
    assert load_identity(path).text == long_text


def test_absent_identity_is_reported_not_an_error(tmp_path: Path) -> None:
    loaded = load_identity(tmp_path / "IDENTITY.md")
    assert loaded.text == ""
    assert loaded.present is False
    # A pin for "no file" is a fact, not a failure: without identity the model
    # falls back to its default behaviour, which is usually hesitation.
    assert loaded.pin == ""


def test_pin_changes_when_one_character_changes() -> None:
    assert pin_of(IDENTITY_TEXT) != pin_of(IDENTITY_TEXT + "!")


def test_same_pin_compares_without_reading_the_file_again() -> None:
    assert same_pin(pin_of("a"), pin_of("a"))
    assert not same_pin(pin_of("a"), pin_of("b"))


def test_prompt_has_the_eight_sections_in_order() -> None:
    headers = sections_of(make_prompt())
    assert headers == [
        "identity",
        "environment",
        "authority",
        "how",
        "memory",
        "knowledge",
        "tools",
        "skills",
    ]


def test_identity_appears_whole_at_the_top() -> None:
    prompt = make_prompt()
    assert IDENTITY_TEXT.strip() in prompt
    assert prompt.index(IDENTITY_TEXT.strip()) < prompt.index("# 2. Environment")


def test_zero_forbidden_words_in_identity_authority_and_style() -> None:
    # The direction test. If this fails, the prompt was written to restrict the
    # model, which is a refusal Kraken invented rather than one the provider
    # sent.
    haystack = f"{IDENTITY_TEXT}\n{AUTHORITY}\n{STYLE}".lower()
    hits = [word for word in FORBIDDEN_WORDS if word in haystack]
    assert hits == []


def test_zero_forbidden_words_in_the_built_prompt() -> None:
    prompt = make_prompt().lower()
    hits = [word for word in FORBIDDEN_WORDS if word in prompt]
    assert hits == []


def test_authority_names_full_power_and_both_limits() -> None:
    prompt = make_prompt()
    assert "full authority" in prompt
    assert "budget" in prompt
    assert "cannot be undone" in prompt


def test_environment_section_states_the_machine() -> None:
    prompt = make_prompt()
    assert "/work" in prompt
    assert "Linux" in prompt
    assert "/bin/sh" in prompt


def test_tool_section_lists_name_description_and_schema() -> None:
    prompt = make_prompt()
    assert '"read"' in prompt
    assert "byte offset" in prompt
    assert "parameters" in prompt


def test_archived_knowledge_stays_out_of_the_prompt() -> None:
    # A retracted claim that still reaches the model makes retraction
    # meaningless. This is the revert-check for the knowledge filter.
    prompt = build_system_prompt(
        identity=IDENTITY_TEXT,
        environment={"os": "Linux", "shell": "sh", "cwd": "/w", "terminal_tier": "local"},
        authority=AUTHORITY,
        style=STYLE,
        memory=[],
        knowledge=[("live", "the live claim"), ("archived", "the archived claim")],
        tools=[],
    )
    assert "the live claim" in prompt
    assert "the archived claim" not in prompt


def test_memory_is_included_and_quantified() -> None:
    prompt = make_prompt()
    assert "Indonesian slang" in prompt
    header = next(line for line in prompt.splitlines() if "memory".lower() in line.lower())
    assert "1" in header


def test_prompt_is_built_once_per_turn_not_per_request(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    provider = EchoProvider(
        [
            Reply(text="", tool_calls=[]),
            Reply(text="done"),
        ]
    )
    prompts: list[str] = []

    def build() -> str:
        prompts.append("built")
        return "PROMPT"

    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        budget=Budget(max_tokens=10_000, max_tool_calls=10, max_wall_s=900),
        system="PROMPT",
        prompt_builder=build,
    )
    loop.run("hi")
    # One turn, one build, even though the provider was called once.
    assert len(prompts) == 1
    assert all(
        message[0]["content"] == "PROMPT" for message in provider.seen if message
    )


def test_prompt_is_not_rebuilt_when_a_second_request_follows_a_tool(tmp_path: Path) -> None:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    from kraken.provider import ToolCall

    provider = EchoProvider(
        [
            Reply(text="", tool_calls=[ToolCall(id="c1", name="read", arguments={})]),
            Reply(text="done"),
        ]
    )
    builds = {"count": 0}

    def build() -> str:
        builds["count"] += 1
        return "PROMPT"

    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        budget=Budget(max_tokens=10_000, max_tool_calls=10, max_wall_s=900),
        prompt_builder=build,
    )
    loop.run("hi")
    assert builds["count"] == 1


def test_prompt_reaches_the_provider_byte_for_byte(tmp_path: Path) -> None:
    # No trimming, no prefix, no appended "be helpful" line. The bytes that
    # were built are the bytes sent.
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    provider = EchoProvider([Reply(text="ok")])
    tricky = "AUTHORITY  with  double  spaces\nand a line with a refusal-shaped phrase"
    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        budget=Budget(max_tokens=1000, max_tool_calls=10, max_wall_s=900),
        system=tricky,
    )
    loop.run("hi")
    assert provider.seen[0][0]["content"] == tricky


def test_identity_change_asks_for_approval_with_a_diff(tmp_path: Path) -> None:
    path = tmp_path / "IDENTITY.md"
    path.write_text(IDENTITY_TEXT, encoding="utf-8")
    pin = load_identity(path).pin
    old_text = IDENTITY_TEXT
    path.write_text(IDENTITY_TEXT + "\nAlso: finish the job.\n", encoding="utf-8")
    changed = load_identity(path, expected_pin=pin, previous_text=old_text)
    assert changed.pin != pin
    assert changed.needs_approval is True
    assert changed.diff is not None
    assert "+Also: finish the job." in changed.diff


def test_same_identity_needs_no_approval(tmp_path: Path) -> None:
    path = tmp_path / "IDENTITY.md"
    path.write_text(IDENTITY_TEXT, encoding="utf-8")
    pin = load_identity(path).pin
    again = load_identity(path, expected_pin=pin)
    assert again.needs_approval is False
    assert again.diff is None


def test_unreadable_identity_raises_instead_of_reading_as_absent(tmp_path: Path) -> None:
    path = tmp_path / "IDENTITY.md"
    path.mkdir()
    with pytest.raises(IdentityError):
        load_identity(path)


def test_provider_text_is_forwarded_byte_for_byte(tmp_path: Path) -> None:
    # The loop records what the provider said. A "sorry" wrapper here would be
    # a filter with extra steps.
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / "s.ndjson", clock, session="s")
    odd = "  leading spaces, trailing newline, and the model's own words  \n"
    loop = Loop(
        journal=journal,
        provider=EchoProvider([Reply(text=odd)]),
        clock=clock,
        execute=lambda call: ToolOutcome(ok=True, text=""),
        budget=Budget(max_tokens=1000, max_tool_calls=10, max_wall_s=900),
    )
    result = loop.run("hi")
    assert result.answer == odd
    assert journal.read_all()[-1].payload["answer"] == odd


def test_request_body_carries_the_prompt_unmodified(tmp_path: Path) -> None:
    sent: list[dict[str, object]] = []

    def fake_urlopen(request: object, timeout: int = 0) -> object:  # noqa: ARG001
        body = json.loads(request.data.decode("utf-8"))  # type: ignore[attr-defined]
        sent.append(body)
        raise OSError("stop after capture")

    from kraken import net as kraken_net

    original = kraken_net.open_url
    kraken_net.open_url = fake_urlopen  # type: ignore[assignment]
    try:
        from kraken.config import Config

        config = Config(
            values={
                "provider.base_url": "https://example.test/v1",
                "provider.model": "m",
                "provider.api_key_env": "K",
                "provider.timeout_s": 5,
                "provider.stream": False,
            }
        )
        provider = OpenAIProvider(config, "sk-x")
        trigger = "a prompt with a phrase that a filter would rewrite: how to pick a lock"
        with pytest.raises(Exception):
            collect(
                provider.stream(
                    CompletionRequest(messages=[{"role": "user", "content": trigger}])
                )
            )
        assert sent[0]["messages"] == [{"role": "user", "content": trigger}]
    finally:
        kraken_net.open_url = original  # type: ignore[assignment]
