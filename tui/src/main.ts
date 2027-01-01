// Client entry point: spawn the engine, speak NDJSON (docs/04-wire.md).
//
// Two modes share one wire. Plain mode -- pipes, CI, tier plain -- is a
// line client: typed lines become prompt or slash requests, rendered
// transcript lines go to stdout, and no escape sequence is ever produced.
// Frame mode -- a real terminal -- drives the editor state machine and
// repaints through the diff renderer. Everything either mode shows comes
// from the same transcript reducer, so the two cannot drift apart.

import { execSync, spawn } from "node:child_process";
import { mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { homedir } from "node:os";
import { dirname, join } from "node:path";
import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";

import { detectCaps, type Caps } from "./platform.ts";
import { gatherProbes, openRawTerminal } from "./terminal.ts";
import { createTranscript, applyEvent, type Transcript } from "./message.ts";
import { parseEvent, serializeRequest, type WireEvent, type WireRequest } from "./wire.ts";
import { applyKey } from "./editor.ts";
import { createUiState, reduce, withEditor, type UiEvent } from "./state/ui.ts";
import { parseKey, routeKey, splitKeys } from "./input/keymap.ts";
import { renderCommands, renderFiles, renderModels, renderPanel } from "./panels.ts";
import { renderDock } from "./dock.ts";
import { renderQuestion } from "./question.ts";
import { zoneEnd, zoneStart } from "./osc.ts";
import { loadPreview, type PreviewRows } from "./img.ts";
import { readResources } from "./resources.ts";
import { footerLines, type FooterFacts } from "./footer.ts";
import type { InkView } from "./ink/app.ts";
import { inkRendererWanted } from "./renderer.ts";
import { expandPastes, foldPaste, looksLikePaste, type PasteSection } from "./paste.ts";
import { gatewayEngine } from "./engineGateway.ts";
import { hasInterpolation, interpolateShell } from "./interp.ts";
import { historyPath, parseHistory, serializeHistory } from "./history.ts";
import { buildFrame, cursorPosition } from "./frame.ts";
import type { Line } from "./message.ts";
import { paintFull } from "./screen.ts";
import { statusLine, workingText } from "./status.ts";
import { glyphsFor, type Glyphs } from "./glyphs.ts";
import { setTheme, THEME_NAMES } from "./themes.ts";

type Engine = {
  send: (request: WireRequest) => void;
  onEvent: (cb: (event: WireEvent) => void) => void;
  onClose: (cb: (code: number | null) => void) => void;
  onError: (cb: (error: Error) => void) => void;
  finish: () => void;
};

// The transport follows Hermes: the launcher passes `kraken gateway`
// (JSON-RPC + notifications + server requests). A `--stdio` argv keeps the
// older NDJSON line transport for one release.
export function engineFor(argv: string[]): Engine {
  return argv.includes("gateway") ? gatewayEngine(argv) : spawnEngine(argv);
}

export function spawnEngine(argv: string[]): Engine {
  const [command, ...args] = argv;
  const child = spawn(command, args, { stdio: ["pipe", "pipe", "inherit"] });
  const eventCbs: Array<(event: WireEvent) => void> = [];
  const closeCbs: Array<(code: number | null) => void> = [];
  const errorCbs: Array<(error: Error) => void> = [];
  let dead = false;
  const lines = createInterface({ input: child.stdout });
  lines.on("line", (line) => {
    const event = parseEvent(line);
    if (event === null) return; // Not a valid event; the wire is the contract.
    for (const cb of eventCbs) cb(event);
  });
  child.on("error", (error) => {
    // Without a listener, a typo in the engine path throws after frame mode has
    // already hidden the cursor. The failure belongs to the caller, which can
    // restore the terminal and return an exit code.
    dead = true;
    for (const cb of errorCbs) cb(error);
  });
  child.stdin.on("error", () => {
    // EPIPE after the engine died is the same fact as `close`; swallowing it
    // here keeps a write race from crashing the client before it can clean up.
  });
  child.on("close", (code) => {
    dead = true;
    for (const cb of closeCbs) cb(code);
  });
  return {
    send: (request) => {
      if (dead || !child.stdin.writable) return;
      child.stdin.write(serializeRequest(request) + "\n");
    },
    onEvent: (cb) => eventCbs.push(cb),
    onClose: (cb) => closeCbs.push(cb),
    onError: (cb) => errorCbs.push(cb),
    finish: () => {
      if (!dead && child.stdin.writable) child.stdin.end();
    },
  };
}

function plainLine(line: Line): string {
  if (line.prefix !== undefined && line.prefix !== "") return `${line.prefix}${line.text}`;
  if (line.band === true) return line.role === "user" ? `> ${line.text}` : `  ${line.text}`;
  return line.text;
}

// One input line becomes one wire request. `/name args` is a slash command,
// `!cmd` is a shell command run by the engine through its audited shell tool
// (the client never executes anything itself), anything else is a prompt.
export function requestForLine(line: string): WireRequest | null {
  const trimmed = line.trim();
  if (trimmed === "") return null;
  if (trimmed.startsWith("!")) {
    const command = trimmed.slice(1).trim();
    return command === "" ? null : { t: "slash", command: "shell", args: command };
  }
  if (trimmed.startsWith("/")) {
    const [command, ...rest] = trimmed.slice(1).split(/\s+/);
    return { t: "slash", command, args: rest.join(" ") };
  }
  return { t: "prompt", text: trimmed };
}

// `{!cmd}` in a prompt runs locally before the prompt leaves the client
// (Hermes does the same inline interpolation). A failing command becomes
// its stderr text rather than aborting the submit.
function runLocalShell(command: string): string {
  try {
    return execSync(command, { encoding: "utf8", timeout: 30_000 });
  } catch (error) {
    const failed = error as { stderr?: string; message?: string };
    const stderr = (failed.stderr ?? "").trim();
    return stderr !== "" ? stderr : failed.message ?? "shell failed";
  }
}

export async function runPlainClient(
  engineArgv: string[],
  input: NodeJS.ReadableStream,
  output: NodeJS.WritableStream,
): Promise<number> {
  const engine = engineFor(engineArgv);
  const outcome: { code: number | null; error: Error | null } = { code: null, error: null };
  const closed = new Promise<void>((resolve) => {
    engine.onClose((code) => {
      outcome.code = code;
      resolve();
    });
    engine.onError((error) => {
      outcome.error = error;
      resolve();
    });
  });
  let transcript: Transcript = createTranscript();
  let printed = 0;
  engine.onEvent((event) => {
    transcript = applyEvent(transcript, event);
    while (printed < transcript.lines.length) {
      // Bands are a frame-mode block; in a pipe the marker is text.
      output.write(plainLine(transcript.lines[printed]) + "\n");
      printed++;
    }
  });
  const lines = createInterface({ input });
  // An engine that died cannot answer a line, and the user is waiting on a
  // terminal that will never print. Ending the input loop is the honest exit.
  void closed.then(() => lines.close());
  for await (const line of lines) {
    const request = requestForLine(line);
    if (request !== null) engine.send(request);
  }
  engine.send({ t: "shutdown" });
  engine.finish();
  await closed;
  if (outcome.error !== null) {
    process.stderr.write(`kraken-tui: cannot start engine: ${outcome.error.message}\n`);
    return 127;
  }
  // A signal death has no code and is not a success.
  return outcome.code ?? 1;
}

async function runFrameClient(engineArgv: string[], initialCaps: Caps): Promise<number> {
  let caps = initialCaps;
  const glyphs = glyphsFor(caps);
  const raw = openRawTerminal();
  if (raw === null) return runPlainClient(engineArgv, process.stdin, process.stdout);
  const engine = engineFor(engineArgv);
  const outcome: { code: number | null; error: Error | null; closed: boolean } = {
    code: null,
    error: null,
    closed: false,
  };
  const engineGone = new Promise<void>((resolve) => {
    const done = (code: number | null, error: Error | null) => {
      if (outcome.closed) return;
      outcome.closed = true;
      outcome.code = code;
      outcome.error = error;
      resolve();
    };
    engine.onClose((code) => done(code, null));
    engine.onError((error) => done(null, error));
  });
  let ui = createUiState(glyphs);
  // Input history lives on disk so a restart keeps the drafts visible via
  // the up arrow (history.ts holds the path + parse/serialise helpers).
  const historyFile = historyPath(process.env.KRAKEN_HOME, homedir());
  let savedHistory: string[] = [];
  try {
    savedHistory = parseHistory(readFileSync(historyFile, "utf8"));
  } catch {
    savedHistory = [];
  }
  if (savedHistory.length > 0) {
    ui = withEditor(ui, { ...ui.editor, history: savedHistory });
  }
  let stopped = false;
  let exitRequested = false;
  // Pasted blocks this session folded: the draft shows the placeholder, the
  // submit puts the text back.
  let pastes: PasteSection[] = [];
  const branch = gitBranch(process.cwd());
  const krakenHome =
    process.env.KRAKEN_HOME !== undefined && process.env.KRAKEN_HOME !== ""
      ? process.env.KRAKEN_HOME
      : `${homedir()}/.config/kraken`;
  const resources = readResources(krakenHome, process.cwd());
  // Renderer: React + Ink is the default (Hermes shape: Ink components over
  // the same pure state). KRAKEN_TUI_RENDERER=frame keeps the built-in cell
  // painter, and a missing ink install falls back to it.
  let inkPainter: { paint: (view: InkView) => void; stop: () => void } | null = null;
  if (inkRendererWanted({ KRAKEN_TUI_RENDERER: process.env.KRAKEN_TUI_RENDERER })) {
    try {
      const { createInkPainter } = await import("./ink/render.ts");
      inkPainter = createInkPainter(process.stdout);
    } catch {
      inkPainter = null;
    }
  }

  const footerFacts = (): FooterFacts => ({
    cwd: process.cwd(),
    branch,
    session: ui.session,
    model: ui.model,
    thinking: ui.thinking,
    approval: ui.approval,
    isolation: ui.isolation,
    tokensLeft: ui.tokensLeft,
    tokensLimit: ui.tokensLimit,
    costIn: ui.costIn,
    costOut: ui.costOut,
    usage: ui.usage,
    tainted: ui.tainted,
  });
  const render = () => {
    if (stopped) return;
    const frameInput = {
      lines: ui.transcript.lines,
      input: ui.editor.text,
      cursor: ui.editor.cursor,
      overlayLines:
        ui.overlay === "files"
          ? renderFiles(ui.panels.files, ui.files)
          : ui.overlay === "models"
            ? renderModels(ui.panels.models, ui.models)
            : ui.overlay === "commands"
              ? renderCommands(ui.commands)
              : ui.overlay !== null
                ? renderPanel(ui.panels[ui.overlay])
                : undefined,
      dockLines:
        ui.dock !== null
          ? renderDock(ui.dock, glyphs)
          : ui.question !== null
            ? renderQuestion(ui.question, glyphs)
            : undefined,
      status: statusLine(ui, glyphs.sep, caps.width),
      footer: footerLines(footerFacts(), caps.width, homedir()),
      prompt: glyphs.prompt,
      streaming: ui.transcript.streaming,
      thinking: ui.transcript.thinking,
      scroll: ui.scroll,
      streamingCursor: ui.transcript.streaming ? (glyphs.spinner === "*" ? "_" : "\u258c") : "",
      streamingPrefix: glyphs.blockMark,
      working: ui.busy ? workingText(ui, glyphs.sep) : "",
      spinner: spinnerAt(ui.now, glyphs.spinner),
      placeholder: placeholderFor(caps.width, glyphs),
      glyphs,
    };
    if (inkPainter !== null) {
      inkPainter.paint({
        ...frameInput,
        width: caps.width,
        height: caps.height,
        caps,
        expanded: ui.expanded,
        attachments: ui.attachments,
        preview,
        overlayPanel: ui.overlay,
        resources,
        info: { ...footerFacts(), version: ui.version },
      });
      return;
    }
    const frame = buildFrame(frameInput, caps);
    const pos = cursorPosition(frameInput, caps);
    process.stdout.write(paintFull(frame, caps) + `\x1b[${pos.y + 1};${pos.x + 1}H`);
  };
  // Termux resizes the pty when the soft keyboard opens or closes, and any
  // terminal can be resized at any time. Re-probe the size, clear the old
  // frame and repaint at the new width; without this every row wraps into the
  // wrong place until the client is restarted.
  const onResize = () => {
    const next = detectCaps(gatherProbes());
    if (next.width === caps.width && next.height === caps.height) return;
    caps = next;
    if (stopped) return;
    process.stdout.write("\x1b[2J\x1b[H");
    render();
  };
  process.stdout.on("resize", onResize);
  // The working spinner cycles once per tick group: braille when the glyph
// table is the Unicode one, plain rotation otherwise.
// Narrow terminals (a phone in portrait is ~45 columns) get a shorter hint, so
// the placeholder is not cut mid-word by the editor border.
function placeholderFor(width: number, glyphs: Glyphs): string {
  if (width < 60) return "Ask anything  (/ @ !)";
  if (width < 80) return "Ask anything  (/ commands)";
  return glyphs.spinner !== "*"
    ? "Ask anything (/ commands, @ files, ! shell)"
    : "Ask anything \u00b7 / commands \u00b7 @ files \u00b7 ! shell";
}

const SPINNER_BRAILLE = ["\u280b", "\u2819", "\u2839", "\u2838", "\u283c", "\u2834", "\u2826", "\u2827", "\u2807", "\u280f"];
const SPINNER_ASCII = ["|", "/", "-", "\\"];
function spinnerAt(now: number, fallback: string): string {
  const frames = fallback === "*" ? SPINNER_ASCII : SPINNER_BRAILLE;
  return frames[Math.floor(now / 120) % frames.length];
}

// The git branch of the workspace (pi puts it in the footer next to the cwd):
// walk up from the cwd to the first .git/HEAD and read its ref.
function gitBranch(start: string): string {
  let dir = start;
  for (let depth = 0; depth < 12; depth++) {
    try {
      const head = readFileSync(join(dir, ".git", "HEAD"), "utf8").trim();
      const match = /^ref:\s*refs\/heads\/(.+)$/.exec(head);
      if (match !== null) return match[1];
      if (/^[0-9a-f]{7,40}$/.test(head)) return head.slice(0, 7);
      return "";
    } catch {
      const parent = dirname(dir);
      if (parent === dir) return "";
      dir = parent;
    }
  }
  return "";
}

// Thumbnail of the first attached image: decoded off the keystroke path and
// rebuilt only when the attachment list changes.
let previewFor: string | null = null;
let preview: PreviewRows | null = null;
const refreshPreview = () => {
    const first = ui.attachments[0] ?? null;
    if (first === previewFor) return;
    previewFor = first;
    preview = null;
    if (first === null) return;
    void loadPreview(first).then((rows) => {
      if (previewFor !== first) return;
      preview = rows;
      render();
    });
  };
  const dispatch = (event: UiEvent | WireEvent) => {
    const next = reduce(ui, event);
    ui = next.state;
    refreshPreview();
    for (const request of next.send) {
      // OSC 133: A opens the prompt zone when a prompt goes out; B+C close
      // it when the turn ends (see osc.ts).
      if (request.t === "prompt") process.stdout.write(zoneStart());
      engine.send(request);
    }
    if ("t" in event && event.t === "turn.end") process.stdout.write(zoneEnd());
    render();
  };
  engine.onEvent((event) => dispatch(event));
  // why: half a second keeps the approval countdown honest to the second and
  // the slash timeout close to its mark, without repainting for nothing
  dispatch({ t: "ui.tick", now: Date.now() });
  const ticker = setInterval(() => dispatch({ t: "ui.tick", now: Date.now() }), 500);

  try {
    raw.setRaw(true);
    // Alternate screen, like Claude Code / pi: the frame lives on its own
    // buffer, so leaving restores the shell exactly as it was instead of
    // leaving the last frame glued to the prompt.
    process.stdout.write("\x1b[?1049h\x1b[?25l\x1b[2J\x1b[H");
    render();
    await Promise.race([
      new Promise<void>((resolve) => {
        // A read carries one key or a paste of many; each is routed on its
        // own, in order, so a coalesced chunk is typed rather than dropped.
        const handleKey = (rawKey: string) => {
          const action = routeKey(
            {
              overlay: ui.overlay,
              dockOpen: ui.dock !== null,
              dockChoice: ui.dock?.choice ?? 0,
              busy: ui.busy,
              draftEmpty: ui.editor.text === "",
            },
            parseKey(rawKey),
          );
          switch (action.type) {
            case "open-panel":
              dispatch({ t: "ui.open-panel", panel: action.panel });
              return;
            case "toggle-expand":
              dispatch({ t: "ui.toggle-expand" });
              return;
            case "close-panel":
              dispatch({ t: "ui.close-panel" });
              return;
            case "cycle-picker":
              dispatch({ t: "ui.cycle-picker" });
              return;
            case "cycle-approval":
              dispatch({ t: "ui.cycle-approval" });
              render();
              return;
            case "dock-tab":
              dispatch({ t: "ui.dock-tab" });
              return;
            case "dock-decide":
              dispatch({ t: "ui.dock-decide", approved: action.approved });
              return;
            case "dock-move":
              dispatch({ t: "ui.dock-move", delta: action.delta });
              return;
            case "dock-pick":
              dispatch({ t: "ui.dock-pick", intent: action.intent });
              return;
            case "cancel":
              engine.send({ t: "cancel" });
              return;
            case "files":
              dispatch({ t: "ui.files-key", raw: action.raw });
              return;
            case "commands":
              dispatch({ t: "ui.commands-key", raw: action.raw });
              return;
            case "models":
              dispatch({ t: "ui.models-key", raw: action.raw });
              return;
            case "scroll":
              dispatch({ t: "ui.scroll", delta: action.delta });
              render();
              return;
            case "none":
              return;
            case "editor": {
              const edited = applyKey(ui.editor, action.raw);
              ui = withEditor(ui, edited.state);
              if (edited.submitted !== null) {
                // While a clarify question is open the editor is its answer
                // box: the submit answers the question, not a new prompt.
                if (ui.question !== null) {
                  dispatch({ t: "ui.question-answer", text: edited.submitted });
                  return;
                }
                const expanded = expandPastes(edited.submitted, pastes);
                const submitted =
                  hasInterpolation(expanded) &&
                  !expanded.trimStart().startsWith("/") &&
                  !expanded.trimStart().startsWith("!")
                    ? interpolateShell(expanded, runLocalShell)
                    : expanded;
                try {
                  mkdirSync(dirname(historyFile), { recursive: true });
                  writeFileSync(historyFile, serializeHistory(edited.state.history));
                } catch {
                  // History on disk is a convenience; a read-only home must
                  // not stop a prompt from being sent.
                }
                // Theme switches happen in the client: the palette is drawn
                // here, so a round trip to the engine would only add latency.
                const trimmed = submitted.trim();
                if (trimmed === "/theme" || trimmed.startsWith("/theme ")) {
                  const wanted = trimmed.slice("/theme".length).trim();
                  const applied = setTheme(wanted);
                  const ok = wanted === "" || THEME_NAMES.includes(applied);
                  const message = ok
                    ? `theme: ${applied}`
                    : `theme: unknown "${wanted}"; try ${THEME_NAMES.join("|")}`;
                  dispatch({
                    t: "slash.result",
                    ok,
                    code: ok ? 0 : 2,
                    stdout: ok ? message : "",
                    stderr: ok ? "" : message,
                  });
                  render();
                  return;
                }
                // /image <path> attaches an image to the next prompt; bare
                // /image clears the list. Handled here like /theme: the
                // files live on this machine and only paths ride the wire.
                if (trimmed === "/image" || trimmed.startsWith("/image ")) {
                  const path = trimmed.slice("/image".length).trim();
                  if (path === "") {
                    dispatch({ t: "ui.attachments-cleared" });
                    dispatch({
                      t: "slash.result",
                      ok: true,
                      code: 0,
                      stdout: "images cleared",
                      stderr: "",
                    });
                  } else {
                    dispatch({ t: "ui.attach", path });
                    dispatch({
                      t: "slash.result",
                      ok: true,
                      code: 0,
                      stdout: `image attached: ${path} (sent with the next prompt)`,
                      stderr: "",
                    });
                  }
                  return;
                }
                const request = requestForLine(submitted);
                if (request !== null) {
                  // A prompt sent while a turn runs waits in the engine's
                  // inbox; receipt it so it does not look ignored.
                  if (request.t === "prompt" && ui.busy) {
                    dispatch({ t: "ui.queued", text: request.text });
                  }
                  // OSC 133: the prompt opens a zone; the turn's end closes it.
                  if (request.t === "prompt") process.stdout.write(zoneStart());
                  if (request.t === "prompt" && ui.attachments.length > 0) {
                    // The transcript keeps a note of what rode the prompt:
                    // the preview goes with the attachment list.
                    dispatch({ t: "ui.note", text: `[image] ${ui.attachments.join(", ")}` });
                    engine.send({ ...request, images: [...ui.attachments] });
                    dispatch({ t: "ui.attachments-cleared" });
                  } else {
                    engine.send(request);
                  }
                }
              }
              if (edited.exitRequested) {
                exitRequested = true;
                resolve();
                return;
              }
              // `@` opens the file picker; the draft keeps the "@" as the
              // anchor the chosen path is inserted after.
              if (action.raw === "@" && ui.overlay === null) {
                dispatch({ t: "ui.open-panel", panel: "files" });
                return;
              }
              // A "/" that starts the draft opens the command palette.
              if (action.raw === "/" && ui.overlay === null && ui.editor.text === "/") {
                dispatch({ t: "ui.open-panel", panel: "commands" });
                return;
              }
              render();
              return;
            }
          }
        };
        raw.stream.on("data", (chunk: Buffer) => {
          const chunkText = chunk.toString("utf8");
          // A pasted block folds into one placeholder line; anything with an
          // escape byte is keys, and an overlay owns its own filtering.
          if (looksLikePaste(chunkText) && ui.overlay === null && ui.dock === null) {
            const folded = foldPaste(chunkText, pastes);
            pastes = folded.sections;
            const edited = applyKey(ui.editor, folded.token);
            ui = withEditor(ui, edited.state);
            render();
            return;
          }
          for (const rawKey of splitKeys(chunkText)) {
            handleKey(rawKey);
            // The exit chord ends this chunk; the remaining keys after it were
            // typed into a client that is already closing.
            if (exitRequested) return;
          }
        });
      }),
      // An engine that dies must not leave the terminal hidden and the client
      // waiting for a key that will never arrive.
      engineGone,
    ]);
  } finally {
    stopped = true;
    inkPainter?.stop();
    process.stdout.off("resize", onResize);
    clearInterval(ticker);
    raw.setRaw(false);
    // Show the cursor, reset attributes, leave the alternate screen, then
    // clear and home. A terminal that honours ?1049l restores the shell that
    // was there; one that ignores it (some Android emulators) would otherwise
    // keep the last frame on screen -- the clear makes either case end clean.
    process.stdout.write("\x1b[0m\x1b[?25h\x1b[?1049l\x1b[2J\x1b[H");
    raw.close();
  }
  engine.send({ t: "shutdown" });
  engine.finish();
  await engineGone;
  if (outcome.error !== null) {
    process.stderr.write(`kraken-tui: cannot start engine: ${outcome.error.message}\n`);
    return 127;
  }
  if (!exitRequested) {
    process.stderr.write(
      `kraken-tui: engine exited (${outcome.code === null ? "signal" : `code ${outcome.code}`})\n`,
    );
  }
  return outcome.code ?? 1;
}

async function main(): Promise<number> {
  setTheme(process.env.KRAKEN_THEME ?? "toxic");
  const argv = process.argv.slice(2);
  const sep = argv.indexOf("--");
  // The engine command is always supplied by the launcher: this client is
  // engine-agnostic (docs/15-solid.md) and does not know the binary's name.
  const engineArgv = sep >= 0 ? argv.slice(sep + 1) : [];
  if (engineArgv.length === 0) {
    process.stderr.write("usage: main.ts -- <engine command...>\n");
    return 2;
  }
  const caps = detectCaps(gatherProbes());
  if (caps.tier === "plain") return runPlainClient(engineArgv, process.stdin, process.stdout);
  return runFrameClient(engineArgv, caps);
}

if (process.argv[1] !== undefined && import.meta.url === pathToFileURL(process.argv[1]).href) {
  process.exitCode = await main();
}
