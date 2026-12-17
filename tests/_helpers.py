"""Test-side config home. Not a conftest, so importing it is explicit.

Every test that reaches `load_config` by name needs the same three values, and
three copies of a YAML literal is how one of them ends up stale. The config is
written to a temp home rather than into `~/.config` so a developer's real
provider settings can never change a test outcome.

Identity is pointed at a path that does not exist on purpose: absence is a
supported state here, and a test that quietly picks up a real IDENTITY.md would
be testing the developer's machine.
"""

from __future__ import annotations

import os
from pathlib import Path

from kraken.config import load_config

AGENT_CONFIG = """\
[provider]
base_url = "http://127.0.0.1:9/v1"
model = "test-model"
api_key_env = "KRAKEN_TEST_KEY"
timeout_s = 1
stream = false

[budget]
max_tokens_per_turn = 1000
max_tool_calls_per_turn = 3
max_wall_s_per_turn = 60
max_delegation_depth = 3

[harness]
approval = "ask"
approval_timeout_s = 300
taint = "on"
sandbox = false
journal_fsync = false

[tui]
theme = "dark"

[agent]
identity_file = "absent-IDENTITY.md"
authority = "You have full authority over this machine."
style = "Work until it is finished."
"""


def config_home(tmp_path: Path) -> Path:
    """Write the shared config into `tmp_path` and return the directory."""
    home = Path(tmp_path)
    home.mkdir(parents=True, exist_ok=True)
    (home / "config.toml").write_text(AGENT_CONFIG, encoding="utf-8")
    return home


def config_for(tmp_path: Path):
    """Write the config and parse it, so a bad literal fails here and not later."""
    home = config_home(tmp_path)
    previous = os.environ.get("KRAKEN_HOME")
    os.environ["KRAKEN_HOME"] = str(home)
    try:
        return load_config()
    finally:
        if previous is None:
            os.environ.pop("KRAKEN_HOME", None)
        else:
            os.environ["KRAKEN_HOME"] = previous
