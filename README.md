# Kraken

An agentic framework built on one assumption: the model does not refuse, and the
framework does not add refusals of its own.

The design lives in `docs/`. Start with `docs/00-overview.md`; it maps the other
files and lists the principles the rest of the plan derives from.

Read in this order:

```
docs/00-overview.md            principles, file map
docs/01-konsep.md              what Kraken is, and what it is not
docs/02-arsitektur.md          five layers, one turn
docs/03-platform.md            measured platform facts, three terminal tiers
docs/09-abliterated.md         compliance: identity, system prompt, harness
docs/13-harness-inventaris.md  67 harness mechanisms, keep / later / reject
docs/14-tanpa-filter.md        the ban list, and the tests that guard it
docs/15-solid.md               code shape, module map, machine checks
docs/16-aturan-koding.md       12 working rules
docs/17-commit-and-language.md English-only, signed commits
```

## Status

**Planning.** No engine code yet; the plan is the deliverable until it is
approved. `scripts/`, `gate.sh`, and `.githooks/` are live and enforce the repo
rules on the plan itself.

## Repo rules

Every commit is signed (SSH ed25519) and every committed string is English.
Both are enforced by scripts rather than by habit:

```bash
./gate.sh                       # language, tests, journal, signatures
python3 scripts/check_language.py
python3 scripts/check_commit_msg.py <message-file>
bash scripts/verify_commits.sh
```

Signing setup, message format, and the one place Indonesian is allowed
(`docs/`) are specified in `docs/17-commit-and-language.md`.

## Requirements

Python 3.11 or newer, Node 20 or newer (22.6+ to run TypeScript without a build
step). Both are measured, not assumed: see `docs/03-platform.md`.

## License

MIT. See `LICENSE`.
