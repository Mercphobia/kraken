// Client entry point: spawn the engine, speak NDJSON (docs/04-wire.md).
//
// Two modes share one wire. Plain mode -- pipes, CI, tier plain -- is a
// line client: typed lines become prompt or slash requests, rendered
// transcript lines go to stdout, and no escape sequence is ever produced.
// Frame mode -- a real terminal -- drives the editor state machine and
// repaints through the diff renderer. Everything either mode shows comes
// from the same transcript reducer, so the two cannot drift apart.

import { spawn } from "node:child_process";
import { createInterface } from "node:readline";
import { pathToFileURL } from "node:url";

import { detectCaps, type Caps } from "./platform.ts";
import { gatherProbes, openRawTerminal } from "./terminal.ts";
import { createTranscript, applyEvent, type Transcript } from "./message.ts";
import { parseEvent, serializeRequest, type WireEvent, type WireRequest } from "./wire.ts";
import { applyKey } from "./editor.ts";
import { createUiState, reduce, withEditor, type UiEvent } from "./state/ui.ts";
import { parseKey, routeKey } from "./input/keymap.ts";
import { renderPanel } from "./panels.ts";
import { renderDock } from "./dock.ts";
import { buildFrame, cursorPosition } from "./frame.ts";
import { diff, type ScreenBuffer } from "./screen.ts";

type Engine = {
  send: (request: WireRequest) => void;
  onEvent: (cb: (event: WireEvent) => void) => void;
  onClose: (cb: () => void) => void;
  finish: () => void;
};

export function spawnEngine(argv: string[]): Engine {
  const [command, ...args] = argv;
  const child = spawn(command, args, { stdio: ["pipe", "pipe", "inherit"] });
  const eventCbs: Array<(event: WireEvent) => void> = [];
  const closeCbs: Array<() => void> = [];
  const lines = createInterface({ input: child.stdout });
  lines.on("line", (line) => {
    const event = parseEvent(line);
    if (event === null) return; // Not a valid event; the wire is the contract.
    for (const cb of eventCbs) cb(event);
  });
  child.on("close", () => {
    for (const cb of closeCbs) cb();
  });
  return {
    send: (request) => {
      child.stdin.write(serializeRequest(request) + "\n");
    },
    onEvent: (cb) => eventCbs.push(cb),
    onClose: (cb) => closeCbs.push(cb),
    finish: () => child.stdin.end(),
  };
}

function requestForLine(line: string): WireRequest | null {
  const trimmed = line.trim();
  if (trimmed === "") return null;
  if (trimmed.startsWith("/")) {
    const [command, ...rest] = trimmed.slice(1).split(/\s+/);
    return { t: "slash", command, args: rest.join(" ") };
  }
  return { t: "prompt", text: trimmed };
}

export async function runPlainClient(
  engineArgv: string[],
  input: NodeJS.ReadableStream,
  output: NodeJS.WritableStream,
): Promise<number> {
  const engine = spawnEngine(engineArgv);
  const closed = new Promise<void>((resolve) => engine.onClose(resolve));
  let transcript: Transcript = createTranscript();
  let printed = 0;
  engine.onEvent((event) => {
    transcript = applyEvent(transcript, event);
    while (printed < transcript.lines.length) {
      output.write(transcript.lines[printed].text + "\n");
      printed++;
    }
  });
  const lines = createInterface({ input });
  for await (const line of lines) {
    const request = requestForLine(line);
    if (request !== null) engine.send(request);
  }
  engine.send({ t: "shutdown" });
  engine.finish();
  await closed;
  return 0;
}

async function runFrameClient(engineArgv: string[], caps: Caps): Promise<number> {
  const raw = openRawTerminal();
  if (raw === null) return runPlainClient(engineArgv, process.stdin, process.stdout);
  const engine = spawnEngine(engineArgv);
  const closed = new Promise<void>((resolve) => engine.onClose(resolve));
  let ui = createUiState();
  let prev: ScreenBuffer | null = null;

  const render = () => {
    const frameInput = {
      lines: ui.transcript.lines,
      input: ui.editor.text,
      cursor: ui.editor.cursor,
      overlayLines: ui.overlay !== null ? renderPanel(ui.panels[ui.overlay]) : undefined,
      dockLines: ui.dock !== null ? renderDock(ui.dock) : undefined,
    };
    const frame = buildFrame(frameInput, caps);
    const pos = cursorPosition(frameInput, caps);
    process.stdout.write(diff(prev, frame, caps) + `\x1b[${pos.y + 1};${pos.x + 1}H`);
    prev = frame;
  };
  const dispatch = (event: UiEvent | WireEvent) => {
    const outcome = reduce(ui, event);
    ui = outcome.state;
    for (const request of outcome.send) engine.send(request);
    render();
  };
  engine.onEvent((event) => dispatch(event));

  raw.setRaw(true);
  process.stdout.write("\x1b[?25l"); // hide the cursor; frames place it explicitly
  render();
  await new Promise<void>((resolve) => {
    raw.stream.on("data", (chunk: Buffer) => {
      const action = routeKey(
        { overlay: ui.overlay, dockOpen: ui.dock !== null },
        parseKey(chunk.toString("utf8")),
      );
      switch (action.type) {
        case "open-panel":
          dispatch({ t: "ui.open-panel", panel: action.panel });
          return;
        case "close-panel":
          dispatch({ t: "ui.close-panel" });
          return;
        case "cycle-picker":
          dispatch({ t: "ui.cycle-picker" });
          return;
        case "dock-tab":
          dispatch({ t: "ui.dock-tab" });
          return;
        case "dock-decide":
          dispatch({ t: "ui.dock-decide", approved: action.approved });
          return;
        case "none":
          return;
        case "editor": {
          const outcome = applyKey(ui.editor, action.raw);
          ui = withEditor(ui, outcome.state);
          if (outcome.submitted !== null) {
            const request = requestForLine(outcome.submitted);
            if (request !== null) engine.send(request);
          }
          if (outcome.exitRequested) {
            resolve();
            return;
          }
          render();
          return;
        }
      }
    });
  });
  engine.send({ t: "shutdown" });
  engine.finish();
  raw.setRaw(false);
  process.stdout.write("\x1b[?25h\n");
  raw.close();
  await closed;
  return 0;
}

async function main(): Promise<number> {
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
