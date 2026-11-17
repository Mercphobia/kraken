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
import { createTranscript, applyEvent, type Transcript, type WireEvent } from "./message.ts";
import { createEditor, applyKey, type EditorState } from "./editor.ts";
import { buildFrame, cursorPosition } from "./frame.ts";
import { diff, type ScreenBuffer } from "./screen.ts";

type Engine = {
  send: (request: Record<string, unknown>) => void;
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
    let parsed: unknown;
    try {
      parsed = JSON.parse(line);
    } catch {
      return; // Not NDJSON: cannot be an event, and the wire is the contract.
    }
    if (typeof parsed === "object" && parsed !== null && "t" in parsed) {
      for (const cb of eventCbs) cb(parsed as WireEvent);
    }
  });
  child.on("close", () => {
    for (const cb of closeCbs) cb();
  });
  return {
    send: (request) => {
      child.stdin.write(JSON.stringify(request) + "\n");
    },
    onEvent: (cb) => eventCbs.push(cb),
    onClose: (cb) => closeCbs.push(cb),
    finish: () => child.stdin.end(),
  };
}

function requestForLine(line: string): Record<string, unknown> | null {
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
  let transcript: Transcript = createTranscript();
  let editor: EditorState = createEditor();
  let prev: ScreenBuffer | null = null;

  const render = () => {
    const frame = buildFrame({ lines: transcript.lines, input: editor.text, cursor: editor.cursor }, caps);
    const pos = cursorPosition({ lines: transcript.lines, input: editor.text, cursor: editor.cursor }, caps);
    process.stdout.write(diff(prev, frame, caps) + `\x1b[${pos.y + 1};${pos.x + 1}H`);
    prev = frame;
  };
  engine.onEvent((event) => {
    transcript = applyEvent(transcript, event);
    render();
  });

  raw.setRaw(true);
  process.stdout.write("\x1b[?25l"); // hide the cursor; frames place it explicitly
  render();
  await new Promise<void>((resolve) => {
    raw.stream.on("data", (chunk: Buffer) => {
      const outcome = applyKey(editor, chunk.toString("utf8"));
      editor = outcome.state;
      if (outcome.submitted !== null) {
        const request = requestForLine(outcome.submitted);
        if (request !== null) engine.send(request);
      }
      if (outcome.exitRequested) {
        resolve();
        return;
      }
      render();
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
