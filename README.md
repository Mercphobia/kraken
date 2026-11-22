# Kraken

An agentic framework built on one assumption: the model does not refuse, and the
framework does not add refusals of its own.

The implementation is three pieces that meet at a wire protocol: a Python
engine that runs the loop, a Rust binary that touches files, processes, and
the network, and a TypeScript terminal client. Every action is journaled in
an append-only, hash-chained log, so a session can be replayed and audited
after the fact.

## Quickstart

```sh
git clone <this repo> kraken && cd kraken
./bootstrap.sh            # venv in .venv, editable install, Rust tools built
.venv/bin/kraken doctor   # verify the machine: platform, tools, config, journal, provider
```

Nothing is installed globally. Requirements: python3 >= 3.11, node >= 22.18 for
the TUI client, and cargo for the tools binary (without cargo, the tier-1
tools run on a Python fallback and `doctor` reports the degraded state).
Platform installers wrap the same bootstrap:

```sh
scripts/install-linux.sh     # checks python/node/cargo, then bootstraps
scripts/install-termux.sh    # pkg install python nodejs rust git openssh, then bootstraps
scripts/check-platform.sh    # read-only: what this machine is, in Kraken's terms
```

On Termux the packages come from `pkg`, not from a system package manager; the
installer above runs `pkg install -y` itself. A device that cannot build the
Rust binary still runs the engine: the tier-1 tools fall back to Python and
`doctor` reports it.

Run a turn in-process, or serve one wire session on stdio for the TUI:

```sh
.venv/bin/kraken run "summarize this repo"     # one prompt through the loop
.venv/bin/kraken --stdio                      # NDJSON wire server on stdin/stdout
node tui/src/main.ts -- .venv/bin/kraken --stdio
```

## Layout

```
kraken/            the engine: loop, provider, journal, sessions, harness
kraken/tools/      tool declarations (the catalog is the contract)
kraken/harness/    approval, audit, execution order for every tool call
tools-rs/          the Rust tools binary (shell, read, write, edit, search, list)
tui/               the TypeScript client: plain line mode and frame mode
tests/             the Python suite, including tests/e2e/
scripts/           language/commit/signature checks, installers, platform probe
gate.sh            one command: language, tests, journal, signatures
```

The design plan lives outside the committed tree, on the author's machine:
`docs/` in the working copy is git-ignored by design, and the pre-push hook
refuses a push that carries a plan file.

## Tools

Declared in the catalog with effects, risk, and reversibility; the harness
decides confirmation from the declaration, and every call is journaled.

- **Tier 1 (Rust):** `shell`, `read`, `write`, `edit`, `search`, `list`
- **Tier 2 (Python):** `web_search`, `web_extract`, `fetch`, `todo`
- **Tier 3 (Python):** `knowledge`, `memory`, `skill_view`, `skill_manage`,
  `cron`, `delegate` -- claims with retraction, quota'd cross-session memory,
  on-disk skills, schedules, and child turns with recorded lineage
- **Tier 4 (Python):** `process`, `browser` (Chrome DevTools protocol)

## The TUI

Two tiers, chosen by what the terminal can prove: frame mode on a real TTY,
plain line mode otherwise (pipes, CI, machines without a TTY). Panels fetch
their data when opened -- sessions (Ctrl+R), memory (Ctrl+M), identity
(Ctrl+I), replay, keys (Ctrl+P) -- and an approval dock shows the diff for a
pending call, collapsed at 12 lines, Tab to expand, Alt+Y / Alt+N to decide.

## Platform verification

| claim | status |
|---|---|
| Fresh copy + `./bootstrap.sh --tests` green, no global installs | **verified** (tests/e2e) |
| No-TTY machine: `doctor` exits 0, reports `plain`, TUI runs line mode | **verified** (tests/e2e) |
| TTY machine (VPS): `doctor` reports `tty`, frame mode raw input works | **not yet verified** -- needs a run on a real TTY |
| Termux: `doctor` reports `tty`, frame mode works | **not yet verified** -- needs a run on device |

The unverified rows stay unverified in this file until someone runs them
there; a claim without a run behind it is a guess with good formatting.

## Repo rules

Every commit is signed (SSH ed25519). Every committed string is English; the
conversation around it is not, but that never lands here. Work is test-first,
one milestone per branch, and the gate must be green before a commit:

```bash
./gate.sh
```

## License

MIT. See `LICENSE`.
