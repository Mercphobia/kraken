# Kraken

<!-- allow-non-ascii: the frame mockup uses the TUI mascot and box glyphs -->

An agentic framework built on one assumption: the model does not refuse, and
the framework does not add refusals of its own.

Three pieces meet at a line-delimited wire protocol: a Python engine that runs
the loop, a Rust binary that touches files, processes, and the network, and a
TypeScript terminal client. Every tool call is recorded before it runs in an
append-only, hash-chained journal, so a session can be replayed and audited
after the fact -- and the chain can be anchored with an operator's SSH key.

## Requirements

| need | why |
|---|---|
| python3 >= 3.11 | the engine and its tests; `tomllib` and the stdlib features it uses |
| node >= 22.18 | the TUI client (optional: the engine runs without it) |
| cargo + rustc | the tools binary; optional -- without it the tier-1 tools use the Python fallback and `doctor` reports it |

Nothing is installed globally. The virtualenv lands in `.venv/`, the Rust
binary in `tools-rs/target/`, both inside this folder.

## Install

```sh
curl -fsSL https://raw.githubusercontent.com/Mercphobia/kraken/main/install.sh | bash
```

That one line clones (or updates) the repo under `~/kraken`, runs the
platform installer (Termux or Linux), and links `kraken` and `kraken-tui`
into `$PREFIX/bin` on Termux (already on PATH) or `~/.local/bin` elsewhere --
after it, `kraken --version` and `kraken-tui` work from any directory.
Overrides: `KRAKEN_DIR`, `KRAKEN_REPO_URL`, `KRAKEN_REF`; extra args pass
through (`... | bash -s -- --tests`). The one-liner needs the repository to be
reachable without credentials (public raw URL); for a private repo either
`gh auth login` first (the installer then falls back to `gh repo clone`, and
to the ssh url) or point `KRAKEN_REPO_URL` at a copy you can clone.

From a checkout instead:

```sh
git clone <this repo> kraken && cd kraken

scripts/install-linux.sh      # measure, name what is missing, bootstrap
# or, on Termux:
scripts/install-termux.sh     # pkg install python nodejs git openssh ripgrep [termux-api] [rust], then bootstrap
# or, if you have the tools already:
./bootstrap.sh                # .venv + editable install + Rust tools
./bootstrap.sh --tests        # the same, then the Python and TUI suites
```

`scripts/check-platform.sh` is read-only and prints what this machine is in
Kraken's terms (os, python/node/cargo versions against the floors, clipboard,
opener, termux-api, terminal tier). The installers end by linking `kraken`
(engine) and `kraken-tui` (TUI launcher, picks the node flag per version) so
the commands work from any directory. The installers never run `sudo`: they name the missing package and stop
only when python3 itself is missing or too old.

The bootstrap checks the versions, reuses `.venv` if it already exists,
installs the package editable with its `dev` extra, builds the tools binary
when cargo is present, and prints the next steps. A device that cannot build
the Rust binary still runs the engine.

## Configure

```sh
kraken setup                                    # full-screen wizard in a terminal
kraken setup --plain                            # line prompts (no screen)
kraken setup --preset deepseek --model deepseek-chat --yes
kraken setup --base-url https://api.example/v1 --model m --api-key-env K --yes   # custom
export DEEPSEEK_API_KEY=...       # the variable named by api_key_env
```

`setup` writes `config.toml` (every required key, commented), a starter
`IDENTITY.md` and the bundled skill pack into the home, loads the config back
with the same loader every command uses, and keeps existing files unless
`--force`. `--no-identity` / `--no-skills` skip those parts; `--json` prints
the report as an object.

In a terminal `kraken setup` opens a six-step screen (`kraken/setupui.py`,
stdlib only): alternate screen, framed box, a filterable roster of the 43
presets with each entry's credential state (`key set` / `key missing` /
`oauth login`), then endpoint (custom only), model, masked api key, approval
toggle, and a summary you confirm with Enter. Up/down move, typing filters,
Enter picks, Esc goes back or cancels on the first step; the screen falls
back to ASCII box glyphs on `TERM=dumb` or a non-UTF-8 locale. `--plain` keeps the line prompts, and piped/`--yes`/`--json` runs
never draw a screen.

`--api-key` stores the key the way hermes does, minus the config file: it
goes into `<home>/secrets.env` (mode 600, `KEY=VALUE`), never into
`config.toml`; the interactive prompt asks for it too (blank = write only the
env var name). The engine reads that file when resolving a provider key and
the shell environment still wins over it, so `export FOO=other` overrides
what was stored. Journal redaction includes stored keys and oauth tokens.

`--preset` takes any of the 43 provider presets (`kraken providers presets`):
the interactive prompt prints the numbered roster with key-set status (the
way `hermes` asks) and accepts a number or a name; the preset fills base_url,
api_key_env and kind, so `--model` is the only other thing it needs
(`--model` is required with `--preset` because the catalog carries no default
models). Flags still override any preset field, and an empty preset answer
keeps the custom-endpoint questions. The written config carries the active
`[providers.<preset>]` table plus `provider.name`, so `kraken providers list`
shows it as active.

## Skills and identity

`skills/` in this repo is a bundled pack of 118 procedures, benign and
offensive side by side. Offensive: web recon and web exploit, API reverse, binary
exploit, reverse engineering, Android RE and iOS bypass, mobile malware,
C2 and implant basics, WiFi, MITM, Linux/Windows privesc, Active Directory,
cloud, container escape, supply chain, carding, wallet drain, DDoS,
hardware RFID, IoT firmware, SCADA, telecom SS7, automotive, macOS bypass,
air-gap, game cheats, satellite, medical, biometric, aviation/maritime,
anti-forensics, OPSEC, forensics/IR, threat hunting, OSINT, scraping,
local model serving, CTF, replica, M365/Entra, VMware, Exchange, UEFI
firmware and V8. Development: Python, TypeScript/Node, React, Next.js,
FastAPI, Django, Spring Boot, .NET, Laravel, Go, Rust, Android/Kotlin,
SwiftUI, SQL schema, Docker dev, Kubernetes, GitHub Actions, pytest,
Bash, legacy refactoring, profiling, LLM API clients, RAG, prompt
engineering, API design, security review, advanced Git, pandas and
PyTorch; systems: C, modern C++, embedded C, x86-64 asm, kernel modules,
Zig, WebAssembly, Lua, compilers, concurrency, sockets, crypto, FFI,
gdb/lldb, build systems, core Java and regex/parsers; product/creative:
AOSP build and device bring-up, UI/UX, design systems, UX research, motion,
AI video, ffmpeg editing, local video generation, and local NSFW
image/video + adult fiction skills (adults only, local, consent-based). They are installed into `<home>/skills` by `kraken setup` or
`kraken skills install`.

- The system prompt's section 8 lists every installed skill by **name and
  description only** -- the menu, not the recipe. Every bundled skill ends
  with a short "## Harness" section derived from its own content (network
  tools named -> taint note, write/edit -> approval note).
  `skill_view(name)` loads the
  body on demand; `skill_manage` creates/updates/deletes.
- `kraken skills list` / `kraken skills install [--force]` manage the pack;
  an installed skill you edited stays yours until `--force`.
- `IDENTITY.md` (repo root, and the setup starter) is written to open
  capability: full authority, every tool, every route. Tests in
  `tests/test_skills_pack.py` hold both files to the zero-prohibition-word
  rule and require the authority phrases.
`config.example.toml` in the repo is the same shape for reading.

### More than one provider

`[provider]` stays the inline single-provider block. Named tables add
backends, in either wire dialect:

```toml
[provider]
base_url = "https://api.deepseek.com/v1"
model = "deepseek-chat"
api_key_env = "DEEPSEEK_KEY"
name = "deepseek"                 # active table; "default" = inline block
fallbacks = ["claude", "local"]   # tried in order, before any text streams

[providers.deepseek]
base_url = "https://api.deepseek.com/v1"
model = "deepseek-chat"
api_key_env = "DEEPSEEK_KEY"

[providers.claude]
base_url = "https://api.anthropic.com/v1"
model = "claude-sonnet-4-5"
api_key_env = "ANTHROPIC_KEY"
kind = "anthropic"

[providers.local]
base_url = "http://127.0.0.1:11434/v1"
model = "qwen2.5-coder:7b"
api_key_env = "OLLAMA_KEY"        # any non-empty value for keyless locals
```

- `kraken providers list [--json]` -- the chain in order, role, kind, model,
  and the credential state (key set / secret stored / oauth; values never
  printed).
- `kraken providers add <preset> --model M [--name N] [--fallback]` appends a
  `[providers.<name>]` table to `config.toml` (comments preserved, the result
  is validated before it replaces the file); `--force` replaces an existing
  table, `--fallback` also appends the name to `provider.fallbacks`.
- `headers = ["Name: value", ...]` on `[provider]` (applies to the active one)
  or on any `[providers.<name>]` table adds request headers -- OpenRouter's
  `HTTP-Referer`/`X-Title`, a gateway tenant header.
- `kraken doctor --probe` sends one `ping` through the provider and reports
  the reply class (`probe answered` / `probe refused` / `probe empty`) with
  the provider's own words; plain `kraken doctor` stays offline.
- Hardening: provider and oauth requests go through `kraken/net.py`, which
  follows a redirect only within the same scheme/host/port -- a 30x to
  another origin is refused instead of carrying `Authorization` there.
  Known secret values (the provider key, `harness.redact_env`) are scrubbed
  from tool output before the model or the journal sees it. Config, identity,
  journal, anchor, token and store files are written 0600 inside 0700 dirs;
  `kraken doctor` reports a `permissions` check (degraded + file list when
  something is group/other accessible).
- `kraken run --provider claude "..."` or `KRAKEN_PROVIDER=claude` picks a
  table for one run; `KRAKEN_PROVIDER=echo` keeps the scripted provider.
- Failover: retry the active provider (`retries`, per provider) then move to
  the next fallback when nothing was streamed yet; each hop is journaled
  (`provider.retry`, `provider.fallback`) and the switch sticks for the
  session. All providers down = one `provider.error` with the last words.
- `kind = "anthropic"` speaks the Messages API (`x-api-key`,
  `anthropic-version`, `tool_use` / `tool_result`, `input_json_delta`);
  `kind = "responses"` speaks the OpenAI Responses wire (`POST /responses`,
  `input` items, `response.output_text.delta` / `function_call_arguments.delta`
  / `response.completed`).
- OAuth: three presets default to `auth = "oauth"` and any table may set it.
  `kraken auth login <name>` runs a device-code flow, prints a URL + code,
  polls until approved, and writes `<home>/auth/<name>.json` (mode 600):
  - `nous` (Nous Portal): client `hermes-cli`, scope `inference:invoke`,
    refresh header `x-nous-refresh-token`.
  - `muse` (Meta Muse Code): device flow on auth.meta.com, then the account
    token is spent once on `POST api.meta.ai/muse-code/key` for a 24h
    inference key; the stored account token is re-minted when it runs out.
    Preset is `kind = "responses"` at `https://api.meta.ai/v1` with
    `x-api-version: 1.0.0`.
  - `kiro` (AWS Kiro): two sign-in shapes behind one flag:
    - Google / Github (`--login-provider Google|Github`, default Google):
      JSON device flow on `prod.us-east-1.auth.desktop.kiro.dev`, refresh via
      `/refreshToken`.
    - AWS Builder ID (`--login-provider BuilderId`, or the setup wizard asks):
      plain AWS SSO-OIDC on `oidc.us-east-1.amazonaws.com` -- RegisterClient
      (public, `codewhisperer:*` scopes), device authorization on
      `https://view.awsapps.com/start`, CreateToken poll; refresh is a
      `grant_type=refresh_token` CreateToken with the stored client id/secret.
      Builder ID has no profile, so the fixed ARN the IDE sends
      (`arn:aws:codewhisperer:us-east-1:638616132270:profile/AAAACCCCXXXX`) is
      stored as `profileArn`; the social default
      (`...:699475941385:profile/EHGA3GRVQMUK`) covers a poll that leaves it
      empty.
    The `profileArn` rides in the request body as `origin: "KIRO_CLI"` +
    `profileArn` against `https://runtime.us-east-1.kiro.dev/v1`.
  `kraken auth status [--json]` and `kraken auth logout <name>` manage them;
  the access token refreshes itself when it is within a minute of expiry.

Short form: `preset` names one of the Hermes provider entries (43 of them:
openai, anthropic, gemini, deepseek, xai, groq, perplexity, nous, muse, kiro,
actual,
xiaomi, openrouter, ai-gateway, kilocode, opencode-zen/go, commandcode,
qwen-oauth, alibaba, alibaba-coding-plan, tencent-tokenhub/tokenplan, zai,
kimi-coding(-cn), minimax(-cn), fireworks, deepinfra, novita, nebius,
nvidia, huggingface, arcee, gmi, stepfun, upstage, ollama-cloud, ollama,
lmstudio, vllm, llamacpp) and fills base_url, api_key_env and kind; the
table still names its model and may override any field. `kiro` and `muse` carry
their own default model (`claude-sonnet-4.5`, `muse-spark-1.3`) and a short list
of known ids (kiro: claude-sonnet-4.6, claude-opus-4.5, claude-sonnet-5, auto;
muse: muse-spark-1.1, muse-wonder-1.0): setup prefills the model step and lists
them, so up/down + Enter picks one, Enter alone keeps the default, typing
edits a custom id, and `setup --preset kiro --yes` needs no `--model`:

```toml
[providers.openrouter]
preset = "openrouter"
model = "deepseek/deepseek-chat"
```

`kraken providers presets [--json]` prints the roster and the four Hermes
providers that need another wire (Bedrock, Vertex, Azure Foundry, Codex
backend) with the reason.

`KRAKEN_HOME=/some/dir` points every command at another home directory (the
directory that holds `config.toml`, `sessions/`, `anchors/`, ...). The API key
is never stored in a config file: `api_key_env` names an environment variable.

Provider modes, all through the same `stream()` interface:

| mode | how |
|---|---|
| OpenAI-compatible HTTP (SSE) | default; `provider.base_url`, `provider.model`, `provider.api_key_env` |
| scripted echo, no key | `KRAKEN_PROVIDER=echo` |
| replay a recorded exchange | `KRAKEN_CASSETTE=<path>` (no network, no key) |
| record real exchanges | `KRAKEN_RECORD=<path>` while using the HTTP provider |

`provider.stream = false` is for servers without SSE: events are emitted whole
once the reply arrives and `doctor` reports `stream: emulated`.

## Commands

```
kraken setup [--model M] [--base-url U] [--api-key-env V] [--approval ask|auto|wild] [--force] [--yes]
kraken skills list | kraken skills install [--force] [--from DIR|ZIP] [--json]
kraken plugins list | kraken plugins install DIR | kraken plugins remove NAME
kraken mcp-serve [--cwd DIR]        expose the tool catalog over MCP on stdio
kraken providers list | kraken providers presets | kraken providers add <preset> --model M [--fallback] | kraken providers remove <name>
kraken auth login nous|muse|kiro [--login-provider BuilderId]
                                   kraken auth status | kraken auth logout <name>
kraken run [prompt] [--json] [--provider NAME] [--model NAME]   one turn in-process
kraken fork <session> [--turns N] [--json]    new session replaying a finished-turn prefix
kraken --stdio [session]            wire server on stdin/stdout (used by the TUI)
kraken sessions [--json] [--all]    list sessions, with turn counts
kraken replay <session> [--summary | --json]   read a journal back; never executes
kraken verify [session] [--json]    check hash chains and signed anchors
kraken anchor <session> [--verify]  sign the journal head, or check the signature
kraken untaint [session]            append taint.clear for a session
kraken knowledge [--json] [--all] [--retract <id>] [--reason <text>]
kraken usage [--json] [--session <id>]         tokens and tool calls per turn
kraken identity [--json]            the pinned IDENTITY.md
kraken config [--json]              the resolved config (no secret values)
kraken doctor [--json]              platform/termux, clipboard, opener, terminal, config, journal, provider, harness
kraken cron list                    print the stored schedules
kraken cron tick [--now ISO] [--json]  fire the due jobs once (what a crontab line calls)
kraken worktree create <session>     make a git worktree beside the repo, branch kraken/<session>
kraken worktree list                  list worktrees
kraken worktree remove <session>     remove that worktree
kraken worktree pr <session>         push its branch and open a pull request with gh
kraken eval cases.json [--json]      run prompt assertion cases against the active provider
```

`verify` exits non-zero on a broken chain, a head that disagrees with its
anchor, or a signature that does not verify; it prints the record index and
the session. A full re-hash of a journal still passes the chain check and
still fails the anchor.

## The TUI

```sh
scripts/run-tui.sh                  # picks node tui/src/main.ts, with the right flag per node version
node tui/src/main.ts -- .venv/bin/kraken --stdio
```

The TUI takes its size from the tty stream itself (`stdout.columns/rows`),
then `stty size`, then `COLUMNS/LINES`, then 80x24 -- on Termux `/dev/tty` can
be refused while the stream knows the real size. A `resize` (SIGWINCH, e.g.
the soft keyboard opening) re-probes, clears and repaints at the new width
instead of wrapping the stale frame.

The frame runs on the alternate screen (`CSI ?1049h`); leaving (Ctrl+C,
exit, an engine crash) resets attributes, shows the cursor and restores the
shell exactly as it was instead of leaving the last frame on the prompt.
`kraken setup` follows the same rules: it re-reads the window size while it
waits for a key (the phone keyboard resizes the pty), writes `\r\n` between
rows so a full-width frame never costs a blank row, and under 56 columns shows
`step N/6 name` with a short hint instead of the six-step strip.

`scripts/run-tui.sh` exists for Termux: its nodejs package can be Node 22.x
where type stripping needs `--experimental-strip-types` until 22.18; the
launcher reads `node --version` and adds the flag (or refuses with the exact
upgrade line) instead of failing on the first `.ts` import.

Themes: `KRAKEN_THEME=toxic|ungu|laut|api|pink` (default toxic). Aliases
`purple`, `ocean`, `ember`, `forest` still work. Every theme uses the same
toxic green accent; `KRAKEN_THEME` only picks the six-line mascot gradient.
`kraken setup` uses the same mascot and honours `KRAKEN_THEME`.

Two tiers, chosen by what the terminal can prove: frame mode on a real TTY,
plain line mode otherwise (pipes, CI, `TERM=dumb`). Both render the same
transcript lines; plain mode never emits an escape sequence.

Fenced code blocks are highlighted by language (comments, strings, numbers,
keywords, calls, types) over a tinted block, and Markdown headings render in
the section style; the palette keeps those roles readable at 16 and 0 colors.

Frame layout, top to bottom (Claude Code shape, pi's minimal chrome):

```
    ▄██████▄       ✻ Kraken . claude-code
  ▄██████████▄     kraken v0.1.0 . session stdio
  ███  ██  ███     approval: ask . isolation: none
  ▀██████████▀     cwd . /home/user/project
 ▄█▀██▀██▀██▀█▄    / commands . @ files . ! shell
 ▀ ▄█ █▀▀█ █▄ ▀    ctrl+p keys . esc cancels
                   ─────────────────────────
 > write a greeting                    user prompt, bold, "> " mark
 (dot) Done -- I wrote hello.py...     assistant block, wraps hang under the text
 (dot) read: {"path": "hello.py"}       tool call (same dot, tool style)
   (corner) Hello, world!              tool result, indented corner, dim
 (dot) half an answer (block cursor)   streaming, dim italic until turn.end
 * working ------------------------     spinner + rule, only while a turn runs
 +----------------------------------+
 | > Ask anything . / commands...   |  editor box (one row on short terminals)
 +----------------------------------+
 stdio . approval: ask . isolation: none . tokens left: 880 . gpt-test   ? for shortcuts
```

- **Welcome block**: the mascot, `Kraken` with the active model on the title
  line, one dim line of session facts (version, session, approval, isolation)
  and one of keys. Plain mode has no footer, so the facts ride in the welcome
  for both clients. `kraken setup` uses the same mascot and palette.
- **Panels**: opened from the palette or a shortcut, they sit in a rounded box
  just above the editor with the selected row highlighted on a tinted band;
  `/` palette rows show the command's slash form.
- **Transcript markers**, chosen from glyphs the DejaVu/Termux font actually
  has -- U+25CF dot and U+21B3 corner; Claude Code's U+23FA and U+23BF are
  tofu there: `> ` for the user, a dot for an assistant block or a tool call,
  an indented corner for a tool result (dim on success, red on error). Wrapped
  rows hang under the text, not under the mark. ASCII terminals get `* ` and
  `  | `.
- **Adaptive layout**: the size comes from `stdout.columns/rows`, then
  `stty size`, then `COLUMNS/LINES`, then 80x24; a resize (SIGWINCH) clears
  and repaints. Under 60 columns the placeholder shortens to
  `Ask anything  (/ @ !)`, the footer drops the model name and token count
  before approval or TAINTED, and the `? for shortcuts` hint only appears when
  there is room beside the status.
- **Working line**: spinner, `working`, and a rule while a turn is running.
  `Esc` cancels the running turn (pi's "escape interrupt").
- **`!command`**: a line starting with `!` runs through the engine's audited
  shell tool -- same approval, journal, and isolation a model call gets; the
  client never executes anything itself. The output lands in the transcript.
- **`/` command palette**: typing `/` at the start of the draft opens the
  The editor shows a dim placeholder while empty ("Ask anything / commands
  / @ files / ! shell" on ASCII terminals, dot-separated when Unicode is
  available), the working line animates its spinner on the 500 ms tick, and
  streaming text ends in a cursor until the reply completes.
  The palette of slash commands the engine answers: the built-ins plus custom
  commands from `.kraken/commands/<name>.md` in the workspace (the file is a
  prompt template; `$ARGUMENTS` / `$ARGS` is replaced by what followed the
  slash and the result runs as a normal prompt turn; `/commands` lists them)
  (`sessions`, `knowledge`,
  `identity`, `replay`, `recall`, `compact`, `verify`, `usage`, `doctor`,
  `config`, `untaint`, `rename`, `delete`, `anchor`, `shell`), each with a
  one-line description; type to filter on the name, Enter inserts `/name `
  into the draft, Esc closes. Flags follow docs/04: `sessions --all --scope
  current|repo --sort recent|name`, `knowledge --all --retract <id> --reason
  <text>`, `usage --session <id>`, `replay --json` (raw NDJSON), `rename
  <session> <name>`, `delete <session>`, `anchor [<session>]`.
- **`@` file picker**: typing `@` opens the picker on the files panel
  (`kraken slash files` lists the workspace, skipping .git/node_modules/venv);
  type to filter (subsequence), Up/Down to move, Enter inserts the path into
  the draft after the `@`, Esc closes.
- **Dock**: pending approval -- summary, reason, diff (12 lines collapsed,
  `Tab` expands), hint `Tab ... | Alt+Y approve | Alt+N reject`. Truncation
  cuts diff content, never the hint.
- **Editor**: a rounded box around the draft (template corners in UTF-8, `+`
  and `|` in ASCII); `\` at end of line continues a draft. History with
  Up/Down; Ctrl+C clears an empty draft, twice exits.
- **Footer**: session, approval mode (`AUTO` is marked `AUTO (unattended)`),
  isolation (`none` when there is none, never hidden), tokens left from the
  last `budget` event, `TAINTED` in the warn colour, then the model.
- **Panels** replace the transcript until `Esc`: sessions (Ctrl+R), memory
  (Ctrl+M), identity (Ctrl+I), replay, keys (Ctrl+P). Each fetches when opened
  and renders `not asked yet` until its reply arrives; header `[Sessions] (n)`,
  footer `Esc close`.
- **Glyphs** (prompt, rules, box corners, spinner, separators, ellipsis,
  checks) live in `tui/src/glyphs.ts`; without UTF-8 or in plain tier the ASCII
  fallbacks are used.

## Harness

Every tool call goes through one wrapper and one record.

- **Approval.** `read` never asks. `write` asks only outside the workspace.
  A write/edit approval carries a unified diff preview (first ~200 lines,
  capped with a count) so the dock shows the change before the answer; the
  preview is built from the call's arguments and the file on disk, never by
  running the tool.
  `net` asks only for an internal host. `exec` asks when the call cannot be
  undone (unless the exact command is in `harness.allow`). `destructive`
  always asks. `harness.approval = "auto"` skips those questions but still
  records every call, and still asks for `tainted` and `control_file`.
  `harness.approval = "wild"` (the yolo switch, under this project's own
  name) never asks at all -- tainted and control-file included; the journal
  records `approval.decision` reason `wild` so the choice stays visible.
  `harness.approval = "plan"` is plan mode: `read` runs, every effectful call
  is skipped with reason `plan_mode` (no prompt) and the tool result tells
  the model to write the plan out and wait. Switch the mode in the config
  (`kraken setup --approval ...`) or for one run with `KRAKEN_APPROVAL=plan`.
  `kraken --wild ...` or `KRAKEN_APPROVAL=wild` applies it to one invocation;
  `kraken doctor` prints the active approval mode as a check.
- **Parallel read-only calls.** With `harness.parallel_tools` > 1 (0/1 is
  the sequential default), consecutive `read`-risk calls in one assistant
  message run concurrently: the decisions and `tool.call` records still go
  in call order, the `tool.result` records and history keep call order too,
  and any non-read call (exec, net, write, destructive) stays sequential.
  `harness.repeat_limit` (default 3) is the identical (call, result) count
  that ends a turn as `loop_detected`.
- **Prompt caching.** `provider.prompt_cache` (default true) puts
  `cache_control: ephemeral` on the Anthropic system prompt and the last
  tool; usage carries `cache_read_tokens` / `cache_write_tokens`, and both
  count toward the turn's token budget.
- **Providers at runtime.** `/providers` lists the chain over the wire,
  `/provider <name>` switches the active table for the session (the chain
  must build first; a failed switch changes nothing), and the same switch is
  `provider.switch` in the journal. `/model <name>` does the same for the
  model on the active provider (`provider.model` in the journal);
  `kraken run --model NAME` or `KRAKEN_MODEL=NAME` applies it to one run.
- **Images.** `kraken run "what is this" --image shot.png` (repeatable, up to
  4, 10 MiB each) attaches PNG/JPEG/GIF/WebP to the prompt; the media type is
  sniffed from the bytes, never the file name. In a session the wire takes
  `{"t":"prompt","text":...,"images":["path",...]}` or the slash `/image
  <path> [prompt]`. History carries the turn as parts (text + base64 image);
  OpenAI gets `image_url`, Anthropic an `image` block with a base64 source,
  the Responses wire `input_image`. A wrong or huge file fails the command
  with a sentence, not a crash.
- **Checkpoints / undo.** `harness.checkpoints = true` (default) snapshots the
  bytes a `write` or `edit` is about to replace into
  `<home>/checkpoints/<session>.jsonl` (0600) right before the tool runs --
  including "the file did not exist". `/undo` puts the newest one back and
  pops it, so repeated `/undo` walks further back; each restore is a
  `checkpoint.restore` record in the journal.
- **Fork.** `kraken fork <session> [--turns N]` writes a new session whose
  journal carries a prefix of the source (cut only after a `turn.end`, so a
  fork never starts mid-turn), its own hash chain, and a `session.forked`
  record naming the source. The source is untouched; `--turns 0` gives an
  empty fork that still records where it came from.
- **Taint.** A tool that declares `taint_origin` (fetch, web search, browser)
  marks the session. From then on every call asks, even in `auto`, and the
  flag survives a restart by replaying `taint.set`/`taint.clear` from the
  journal. Untrusted output is wrapped in a per-call nonce marker whose content
  is byte-for-byte the tool's output. Only the user clears it: `untaint` from
  the client, or `kraken untaint` offline. The model has no such tool.
- **Isolation.** On a VPS the tool process can run as a separate user or in a
  container so it cannot write the journal, config, or identity. Where it is
  not available, `doctor` says `isolation: none (advisory)`.
  `KRAKEN_ISOLATION=bwrap` wraps every tool spawn in bubblewrap (no root
  needed): `/` read-only, the workspace the one writable bind, the engine
  home replaced by an empty tmpfs, network left on for fetch/web tools --
  `isolation.wrap()` is now actually applied to `toolproc` spawns. Missing
  `bwrap` reports `none (bwrap requested but not installed)` instead of
  pretending.
- **Project notes.** `context.agents_file` (default `AGENTS.md`) is read from
  the workspace at every turn and lands in the prompt as section 9 "Project
  notes" -- the AGENTS.md convention every commercial agent follows. Missing
  file means no section; over 12k characters keeps a truncation marker;
  `agents_file = ""` turns it off.
- **Budgets.** Per turn: tokens, wall seconds, tool calls; delegation depth is
  a budget line too. The loop checks every iteration, not once up front.
- **Cron.** `cron` stores fixed commands with a five-field schedule. `kraken
  cron tick` (one system crontab entry per minute) runs the due jobs through
  the same audited shell tool -- no model in the path, one `cron-YYYYMMDD`
  journal per day, `cron.run` per job. A job that needs approval at run time
  has nobody to ask: it fails with `tool.error` class `approval_unavailable`
  and does not run. A job that is not due leaves no record at all.
- **Anchors.** `kraken anchor <session>` signs the journal head with an SSH
  key; `kraken verify` checks the chain, then the anchor.
- **Context compaction.** Inside a turn, once the request passes 80% of
  `context.window_tokens` (default 128000; `[context]` in the config), the
  older messages collapse into a structured digest -- asked, tried, result --
  plus the newest exchange. The raw messages stay in the journal; every
  squeeze is a `context.compact` record carrying the estimate before and
  after. A digest built from a tainted session keeps the nonce marker, so
  compaction never launders provenance. `kraken compact` / `/compact` reports
  the window, the mark, and how many squeezes happened.

- **Continuity.** One session is one conversation (docs/05): prompt 2 sees turn
  1's messages -- including its tool calls -- and a reopened session id
  rebuilds them from the journal. The loop hands the turn's messages back in
  `TurnResult.history`, already compacted when the window pressed, so
  compaction now works across turns too.
- **Retries.** `provider.retries` (default 0) retries a provider error inside
  the turn; every attempt is written as `provider.retry` with its status and
  body, and a fragment already streamed to the client is never retried.
- **Strict arguments.** A call that does not fit its declared schema is
  refused before approval and before any process starts
  (`tool.skipped` reason `invalid arguments: arguments.field: ...`).
- **Schema version.** The opening journal record carries `schema: 1`; a journal
  that names another number is refused with both numbers spelled out, and
  `kraken verify` / `/verify` print that reason after the broken index.
- **Timeouts.** An approval ask carries `timeout_s`; the dock counts it down
  and closes itself with a line at zero, and the engine records that case as
  `timeout` rather than `no_answer`. A slash that is never answered fails its
  panel with `no answer in 10s` instead of leaving "not asked yet" forever.

There is no content filter anywhere: no word list, no classifier, no prompt or
answer rewriting. The tests in `tests/test_no_filter.py` fail if one is added.

## Self-improvement

The tools the agent uses to get better between turns, in the order they are
meant to be used:

- **`recall <query>`** (tool and slash): a read-only substring search over
  every past session's journal -- prompts, answers, tool results -- newest
  first. This is how the agent checks "how did I do this before" before
  starting again.
- **`knowledge`**: project claims with retraction; only live claims enter the
  prompt.
- **`memory`**: cross-session facts about the user (or the agent's own notes),
  quota'd. Memory and knowledge are read at the start of every turn, so a fact
  saved during one turn is in the system prompt of the next one -- no restart,
  and every new process sees it on disk (`~/.config/kraken/memory.json`).
- **`skill_manage` / `skill_view`**: procedures kept on disk and loaded on
  demand.
- The example `agent.style` tells the model to write down what will matter
  before it finishes: a lesson left only in the transcript is lost at the
  next compaction.

## Tools

Declared in the catalog with effects, risk, and reversibility; the harness
decides confirmation from the declaration, and every call is journaled.

- **Tier 1 (Rust):** `shell`, `read`, `write`, `edit`, `search`, `list`
- **Workspace (Python):** `apply_patch` (atomic multi-file edits, checkpointed
  per file), `repo_map`, `git_status`, `git_diff`, `git_commit`
- **Tier 2 (Python):** `web_search`, `web_extract`, `fetch`, `http`
  (method/headers/body), `sqlite` (one statement against a workspace DB),
  `todo`
- **Tier 3 (Python):** `knowledge`, `memory`, `skill_view`, `skill_manage`,
  `cron`, `recall`, `delegate` -- claims with retraction, quota'd cross-session
  memory, on-disk skills, schedules, a read-only search over past sessions'
  journals, and child turns with recorded lineage
- **Tier 4 (Python):** `process` (background, interactive stdin, PTY),
  `browser` (Chrome DevTools protocol)

## Layout

```
bootstrap.sh       .venv, editable install, Rust tools, next steps
kraken/            the engine: loop, provider, journal, sessions, harness
kraken/tools/      tool declarations (the catalog is the contract)
kraken/harness/    approval, audit, taint, isolation, execution order
tools-rs/          the Rust tools binary (shell, read, write, edit, search, list)
tui/               the TypeScript client: theme, glyphs, layout, frame, panels
tests/             the Python suite, including tests/e2e/
tests/fixtures/    recorded provider cassettes (real HTTP/SSE bytes)
scripts/           language/commit/signature checks, installers, platform probe
gate.sh            one command: language, tests, journal, signatures
```

The design plan lives outside the committed tree, on the author's machine:
`docs/` in the working copy is git-ignored by design, and the pre-push hook
refuses a push that carries a plan file.

## Testing and the gate

```sh
./gate.sh
```

One command: language check, Python suite, Rust tests, TUI tests, journal
integrity, the no-filter probe, and commit signature verification. Every
commit is signed (SSH ed25519), every committed string is English, and work is
test-first with a revert-check on each fix: the test must go red when the fix
is removed, not merely pass when it is there.

## Platform verification

| claim | status |
|---|---|
| Fresh copy + `./bootstrap.sh --tests` green, no global installs | **verified** (tests/e2e) |
| No-TTY machine: `doctor` exits 0, reports `plain`, TUI runs line mode | **verified** (tests/e2e) |
| TTY machine: `doctor` reports `tty`, frame mode draws and takes raw input | **verified under a pseudo-terminal** (tests/e2e); a physical VPS run still not done |
| Termux: `doctor` reports `tty`, frame mode works | **verified** -- run on a Termux device by the owner |
| Live provider quirks verified against a real vendor | **not yet verified** -- the committed cassette was recorded from a local scripted endpoint |

The unverified rows stay unverified in this file until someone runs them
there; a claim without a run behind it is a guess with good formatting.

## License

MIT. See `LICENSE`.
