# Kraken

An agentic framework built on one assumption: the model does not refuse, and the
framework does not add refusals of its own.

## Status

Skeleton only. No engine code yet.

The design plan lives outside this repository, on the author's machine. It is not
committed and not pushed: it states capability boundaries and provider
expectations, which is the one form of documentation this project keeps local
until there is something to document. The reasoning is recorded in the local
working copy under `docs/`, which is git-ignored.

## What is in the repo

```
gate.sh                      one command: language, tests, journal, signatures
scripts/check_language.py    rejects Indonesian and undeclared non-ASCII
scripts/check_commit_msg.py  rejects bad commit messages, runs as a hook
scripts/verify_commits.sh    fails on any unsigned commit
.githooks/commit-msg         commit message format
.githooks/pre-push           refuses a push that carries a plan file
```

These are live and enforced against this repository today. They are the rules the
engine will be written under, not scaffolding for later.

## Repo rules

Every commit is signed (SSH ed25519). Every committed string is English; the
conversation around it is not, but that never lands here. The plan never leaves
the machine.

```bash
./gate.sh
```

## Requirements

Python 3.11 or newer, Node 20 or newer (22.6+ to run TypeScript without a build
step).

## License

MIT. See `LICENSE`.
