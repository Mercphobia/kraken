"""Tool catalogue contract tests (P10).

Two things are checked here that a unit test of the dataclass alone would miss:
that every declared `rust` tool has a Rust module with the same name, and that
the schema the model is shown actually matches what the binary accepts. A name
mismatch is a tool that can never be called, and it stays invisible until
runtime.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from kraken import toolproc
from kraken.harness import run
from kraken.skills import SkillStore
from kraken.tools import CATALOG, ToolSpec, by_name, highest_risk, wire_specs

REPO = Path(__file__).resolve().parent.parent
RUST_TOOLS = REPO / "tools-rs" / "crates" / "cli" / "src" / "tool"
BINARY = REPO / "tools-rs" / "target" / "release" / "kraken-tools"

BASE_SCHEMA: dict[str, object] = {"type": "object", "properties": {}}


def spec(**overrides: object) -> ToolSpec:
    fields: dict[str, object] = {
        "name": "probe",
        "description": "probe tool",
        "effects": frozenset({"read"}),
        "risk": "read",
        "reversible": True,
        "schema": BASE_SCHEMA,
        "impl": "rust",
    }
    fields.update(overrides)
    return ToolSpec(**fields)  # type: ignore[arg-type]


def test_empty_effects_is_refused() -> None:
    with pytest.raises(ValueError) as error:
        spec(effects=frozenset())
    assert "effects must not be empty" in str(error.value)


def test_unknown_effect_is_refused() -> None:
    with pytest.raises(ValueError) as error:
        spec(effects=frozenset({"telepathy"}))
    assert "unknown effects" in str(error.value)


def test_risk_below_its_effects_is_refused() -> None:
    # Understating risk makes the harness skip a confirmation it owed.
    with pytest.raises(ValueError) as error:
        spec(effects=frozenset({"proc"}), risk="read")
    assert "lower than its effects require" in str(error.value)


def test_schema_must_be_an_object_schema() -> None:
    with pytest.raises(ValueError):
        spec(schema={"type": "array"})


def test_impl_must_be_declared_honestly() -> None:
    with pytest.raises(ValueError):
        spec(impl="magic")


def test_highest_risk_orders_effects() -> None:
    assert highest_risk({"read"}) == "read"
    assert highest_risk({"read", "write"}) == "write"
    assert highest_risk({"net"}) == "net"
    assert highest_risk({"read", "proc"}) == "exec"


def test_wire_shape_is_the_openai_tool_shape() -> None:
    wire = by_name("read").wire()
    assert wire["type"] == "function"
    function = wire["function"]
    assert isinstance(function, dict)
    assert function["name"] == "read"
    assert function["parameters"] == by_name("read").schema


def test_catalog_names_are_unique() -> None:
    names = [tool.name for tool in CATALOG]
    assert len(names) == len(set(names))


def test_every_rust_tool_has_a_matching_module() -> None:
    # mod.rs is the module list, not a tool.
    modules = {path.stem for path in RUST_TOOLS.glob("*.rs")} - {"mod"}
    declared = {tool.name for tool in CATALOG if tool.impl == "rust"}
    assert declared <= modules, declared - modules
    # And no module exists without a declaration, which would be a tool nobody
    # can call and nobody maintains.
    assert modules <= declared, modules - declared


def test_no_rust_tool_has_a_hidden_python_implementation() -> None:
    for tool in CATALOG:
        if tool.impl != "rust":
            continue
        assert not (REPO / "kraken" / "tools" / f"{tool.name}.py").exists(), tool.name


def test_wire_specs_order_is_stable() -> None:
    assert [spec_["function"]["name"] for spec_ in wire_specs()] == [  # type: ignore[index]
        tool.name for tool in CATALOG
    ]


def test_binary_rejects_unknown_arguments_the_schema_forbids(tmp_path: Path) -> None:
    # additionalProperties: false is in the schema, so the model is told these
    # keys do not exist. The binary ignoring them would make the schema a lie.
    result = toolproc.call("read", {"path": str(tmp_path / "a"), "nonsense": 1}, binary=BINARY)
    assert result.ok is False
    assert result.error is not None


def test_each_declared_tool_answers_at_least_once(tmp_path: Path) -> None:
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.email", "catalog@example.com"], cwd=tmp_path, check=True)
    subprocess.run(["git", "config", "user.name", "Catalog Test"], cwd=tmp_path, check=True)
    target = tmp_path / "a.txt"
    target.write_text("content", encoding="utf-8")
    calls: dict[str, dict[str, object]] = {
        "read": {"path": str(target)},
        "write": {"path": str(tmp_path / "b.txt"), "content": "x"},
        "list": {"path": str(tmp_path)},
        "edit": {"path": str(target), "old": "content", "new": "changed"},
        # A command that prints: `true` answers with empty text, which is a
        # correct result and a useless assertion.
        "shell": {"cmd": "printf shell-ok"},
        "search": {"pattern": "changed", "path": str(tmp_path), "literal": True},
        "apply_patch": {
            "edits": [{"path": "patched.txt", "create": True, "content": "patched\n"}]
        },
        "repo_map": {"limit": 10},
        "git_status": {},
        "git_diff": {},
        "git_commit": {"message": "catalog commit", "stage_all": True},
        "delegate_parallel": {"prompts": ["catalog one", "catalog two"]},
        "clarify": {"question": "Catalog question?", "choices": ["a", "b"]},
    }
    # One local server stands in for the web and for a DevTools endpoint:
    # the catalog test must not depend on the real network or a real
    # browser, and a tool that only answers against the internet has not
    # been answered here at all.
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    page = (
        '<html><body><h1>Catalog page</h1>'
        '<a class="result__a" href="https://example.com/">Example result</a>'
        "<p>catalog body</p></body></html>"
    )

    class _Site(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - the handler API names it
            body = b"[]" if self.path.startswith("/json/") else page.encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, format: str, *args: object) -> None:
            pass

    site = HTTPServer(("127.0.0.1", 0), _Site)
    threading.Thread(target=site.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{site.server_port}"

    calls.update(
        {
            "knowledge": {
                "action": "add",
                "text": "catalog fact",
                "source": "test",
                "session": "t",
            },
            "memory": {"action": "add", "target": "user", "fact": "catalog fact"},
            "skill_manage": {
                "action": "create",
                "name": "catalog-made",
                "description": "Made by the catalog test",
                "body": "body\n",
            },
            "skill_view": {"name": "catalog-skill"},
            "web_search": {"query": "catalog", "endpoint": f"{base}/search"},
            "web_extract": {"url": f"{base}/page"},
            "fetch": {"url": f"{base}/page"},
            "http": {"url": f"{base}/page"},
            "sqlite": {"path": "catalog.sqlite", "query": "select 1 as x"},
            "todo": {"action": "add", "text": "catalog task"},
            "cron": {"action": "add", "schedule": "0 7 * * *", "command": "backup"},
            "process": {"action": "start", "cmd": "true"},
            "browser": {"action": "tabs", "cdp_url": base},
            "delegate": {"prompt": "catalog subtask"},
            "recall": {"query": "anything"},
            "tool_search": {"query": "file"},
        }
    )
    # Every declared tool needs a call here, or a declaration could ship with no
    # implementation behind it and this test would still pass.
    assert set(calls) == {tool.name for tool in CATALOG}, "a tool has no call case"
    # Python tools keep their state under the home the engine gives them; the
    # skill the view case reads is created on disk first, the way a user
    # would have written it.
    SkillStore(tmp_path / "skills").create("catalog-skill", "Read by the catalog test", "body\n")
    for tool in CATALOG:
        if tool.name in ("delegate", "delegate_parallel", "clarify"):
            # Delegation and questions run through the loop (delegator /
            # asker), which a catalog test does not have; what it can prove
            # is that the refusal without one is explicit, not a silent
            # no-op.
            with pytest.raises(run.ToolNotRun):
                run.run_tool(tool, calls[tool.name], home=tmp_path)
            continue
        if tool.impl == "python":
            result = run.run_tool(tool, calls[tool.name], home=tmp_path, cwd=tmp_path)
        else:
            result = toolproc.call(tool.name, calls[tool.name], binary=BINARY)
        assert result.ok is True, (tool.name, result.error)
        assert result.text
    site.shutdown()


def test_required_arguments_are_enforced_by_the_binary(tmp_path: Path) -> None:
    for tool in CATALOG:
        schema = tool.schema
        required = schema.get("required", [])
        if not required:
            continue
        payload = json.dumps({})
        with pytest.raises(toolproc.ToolProcessError):
            toolproc.call(tool.name, json.loads(payload), binary=BINARY)
