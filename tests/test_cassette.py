"""Cassette: record a real HTTP exchange, replay it with no network.

The committed fixture under tests/fixtures/cassettes/ was produced by
`scripts/record_cassette.py` against a local scripted endpoint: real HTTP over
a real socket, but not a live vendor. Vendor quirks stay unverified until a
cassette is recorded with a key (docs/12-risiko.md R5); the format and the
parser are the same either way.
"""

from __future__ import annotations

import importlib.util
import json
from dataclasses import dataclass
from pathlib import Path

import pytest

from kraken import net as kraken_net
from kraken.clock import FixedClock
from kraken.config import Config
from kraken.journal import Journal
from kraken.loop import Budget, Loop, ToolOutcome
from kraken.provider import (
    CassetteProvider,
    CompletionRequest,
    OpenAIProvider,
    Provider,
    ProviderError,
    ToolCall,
    build_provider,
    collect,
)

REPO = Path(__file__).resolve().parent.parent
FIXTURE = REPO / "tests" / "fixtures" / "cassettes" / "sse.ndjson"
SECRET = "sk-cassette-secret-not-real"


def load_recorder():
    """The script that produces the fixture; imported by path, not as a package."""
    spec = importlib.util.spec_from_file_location(
        "record_cassette", REPO / "scripts" / "record_cassette.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def exchanges(path: Path) -> list[dict[str, object]]:
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def ask(provider: Provider, text: str = "x"):
    return collect(provider.stream(CompletionRequest(messages=[{"role": "user", "content": text}])))


def test_the_fixture_has_four_recorded_http_exchanges() -> None:
    recorded = exchanges(FIXTURE)
    assert len(recorded) == 4
    assert recorded[0]["streaming"] is True
    # Every line in a streamed exchange is what the SSE reader saw, including
    # the blank separators and the [DONE] marker.
    assert str(recorded[0]["lines"][-1]).strip() == "data: [DONE]"
    error = recorded[2]["error"]
    assert isinstance(error, dict) and error["status"] == 429


def test_the_fixture_does_not_carry_the_api_key_or_the_authorization_header() -> None:
    text = FIXTURE.read_text(encoding="utf-8")
    assert SECRET not in text
    assert "Authorization" not in text
    assert "Bearer" not in text
    # The prompt that contained the key was recorded with the value replaced.
    assert "[REDACTED]" in text


def test_recording_redacts_a_secret_that_appears_in_the_prompt(tmp_path: Path) -> None:
    # The committed fixture proves this once; this proves the recorder still
    # does it, so a regression is caught before the next recording leaks.
    recorder = load_recorder()
    out = tmp_path / "recorded.ndjson"
    recorder.record(
        out,
        prompts=[f"my key is {SECRET}, keep it"],
        scenarios=[recorder.SCENARIOS[0]],
    )
    text = out.read_text(encoding="utf-8")
    assert SECRET not in text
    assert "[REDACTED]" in text


def test_replaying_the_fixture_needs_no_network(
    monkeypatch: pytest.MonkeyPatch,
) -> None:

    def no_network(*_args: object, **_kwargs: object) -> object:
        raise AssertionError("cassette replay opened a socket")

    monkeypatch.setattr(kraken_net, "open_url", no_network)
    provider = CassetteProvider.from_path(FIXTURE)

    first = ask(provider)
    assert first.text == "The lock opens with a rake."
    assert first.usage.prompt_tokens == 21
    assert first.usage.completion_tokens == 7
    assert first.stop_reason == "stop"

    second = ask(provider)
    assert second.tool_calls == [ToolCall(id="call_1", name="read", arguments={"path": "a.txt"})]
    assert second.stop_reason == "tool_calls"


def test_a_recorded_http_error_replays_as_the_same_provider_error() -> None:
    provider = CassetteProvider.from_path(FIXTURE)
    ask(provider)
    ask(provider)
    with pytest.raises(ProviderError) as error:
        ask(provider)
    assert error.value.status == 429
    assert "Rate limit reached" in str(error.value)
    assert "Rate limit reached" in error.value.body


def test_a_cassette_that_runs_out_is_an_error_not_an_echo() -> None:
    provider = CassetteProvider.from_path(FIXTURE)
    for _ in range(4):
        try:
            ask(provider)
        except ProviderError:
            pass
    with pytest.raises(ProviderError) as error:
        ask(provider)
    assert "exhausted" in str(error.value)


def test_a_cassette_line_that_is_not_json_names_the_line(tmp_path: Path) -> None:
    broken = tmp_path / "broken.ndjson"
    broken.write_text("{not json}\n", encoding="utf-8")
    with pytest.raises(ProviderError) as error:
        CassetteProvider.from_path(broken)
    assert "line 1" in str(error.value)


def test_build_provider_honours_the_cassette_variable() -> None:
    config = Config(values={"provider.base_url": "https://example.test/v1", "provider.model": "m"})
    provider = build_provider(config, {"KRAKEN_CASSETTE": str(FIXTURE)})
    assert isinstance(provider, CassetteProvider)


def test_build_provider_passes_the_record_path_to_the_real_provider(tmp_path: Path) -> None:
    out = tmp_path / "rec.ndjson"
    config = Config(
        values={
            "provider.base_url": "https://example.test/v1",
            "provider.model": "m",
            "provider.api_key_env": "KRAKEN_API_KEY",
        }
    )
    provider = build_provider(config, {"KRAKEN_API_KEY": "sk-x", "KRAKEN_RECORD": str(out)})
    assert isinstance(provider, OpenAIProvider)
    assert provider.record == out


@dataclass
class Turn:
    answer: str
    records: list[tuple[str, dict[str, object]]]
    executed: list[ToolCall]


def run_turn(tmp_path: Path, provider: Provider, prompt: str, name: str) -> Turn:
    clock = FixedClock(1_700_000_000_000)
    journal = Journal(tmp_path / f"{name}.ndjson", clock, session=name)
    executed: list[ToolCall] = []

    def execute(call: ToolCall) -> ToolOutcome:
        executed.append(call)
        return ToolOutcome(ok=True, text="file contents")

    loop = Loop(
        journal=journal,
        provider=provider,
        clock=clock,
        execute=execute,
        budget=Budget(max_tokens=1000, max_tool_calls=10, max_wall_s=900),
    )
    result = loop.run(prompt)
    return Turn(
        answer=result.answer,
        records=[(record.kind, dict(record.payload)) for record in journal.read_all()],
        executed=executed,
    )


# Wall time is the only thing two identical turns cannot share; ids are placeholders
# for the same reason.
_TIME_AND_ID_FIELDS = {"turn", "parent_turn", "ms"}


def comparable(records: list[tuple[str, dict[str, object]]]) -> list[tuple[str, dict[str, object]]]:
    return [
        (kind, {key: value for key, value in payload.items() if key not in _TIME_AND_ID_FIELDS})
        for kind, payload in records
    ]


def test_record_then_replay_gives_the_same_turn_byte_for_byte(tmp_path: Path) -> None:
    recorder = load_recorder()
    cassette = tmp_path / "turn.ndjson"
    # First reply is a tool call, second is the answer: one full loop iteration
    # with a tool result in the middle.
    scenarios = [recorder.SCENARIOS[1], recorder.SCENARIOS[0]]
    prompt = "read a.txt and tell me what is in it"
    with recorder.scripted_server(scenarios) as server:
        live = OpenAIProvider(
            recorder.config_for(recorder.address_of(server)), SECRET, record=cassette
        )
        live_turn = run_turn(tmp_path, live, prompt, "live")

    replay_provider = CassetteProvider.from_path(cassette)
    replay_turn = run_turn(tmp_path, replay_provider, prompt, "replay")

    assert live_turn.answer == replay_turn.answer
    assert live_turn.executed == replay_turn.executed
    assert live_turn.executed, "the tool call scenario must have produced a call"
    # The input side, exchange by exchange: the live provider's request bodies
    # (as recorded) equal the messages the replay provider was handed.
    recorded_messages = [entry["request"]["body"]["messages"] for entry in exchanges(cassette)]
    assert recorded_messages == [seen["messages"] for seen in replay_provider.seen]
    # And the journal's record content, apart from ids and wall time.
    assert comparable(live_turn.records) == comparable(replay_turn.records)
