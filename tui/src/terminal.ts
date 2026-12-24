// Terminal access: the only module that imports node:tty.
//
// docs/15-solid.md gives this file exactly one job -- touching the real
// terminal -- so everything else can stay pure. Probes are gathered here
// and interpreted by platform.ts; raw mode is opened here and driven by
// main.ts. Every operation is allowed to fail quietly and report the
// failure as data, because a terminal that cannot init is precisely the
// machine the ioctl and plain tiers exist for.

import { ReadStream } from "node:tty";
import { execFileSync } from "node:child_process";
import { accessSync, constants, openSync, closeSync } from "node:fs";
import { delimiter, join } from "node:path";

import type { Probes } from "./platform.ts";

function ttyInitWorks(): boolean {
  try {
    const stream = new ReadStream(0);
    stream.destroy();
    return true;
  } catch {
    return false;
  }
}

function sttySize(): { rows: number; cols: number } | null {
  let fd: number;
  try {
    fd = openSync("/dev/tty", "r");
  } catch {
    return null;
  }
  try {
    const out = execFileSync("stty", ["size"], {
      stdio: [fd, "pipe", "ignore"],
      encoding: "utf8",
    });
    const [rows, cols] = out.trim().split(/\s+/).map((part) => Number.parseInt(part, 10));
    return Number.isFinite(rows) && Number.isFinite(cols) && rows > 0 && cols > 0
      ? { rows, cols }
      : null;
  } catch {
    return null;
  } finally {
    closeSync(fd);
  }
}

function streamSize(): { rows: number; cols: number } | null {
  // Node reads TIOCGWINSZ when it makes stdout a tty stream; on Termux this is
  // the only size probe that needs neither /dev/tty nor `stty`.
  const out = process.stdout as { columns?: number; rows?: number };
  const cols = out.columns;
  const rows = out.rows;
  return typeof cols === "number" && typeof rows === "number" && cols > 0 && rows > 0
    ? { rows, cols }
    : null;
}

function hasCommand(name: string, env: Record<string, string | undefined>): boolean {
  const path = env.PATH ?? "";
  for (const dir of path.split(delimiter)) {
    if (dir === "") continue;
    try {
      accessSync(join(dir, name), constants.X_OK);
      return true;
    } catch {
      // Not in this directory; the next one may have it.
    }
  }
  return false;
}

export function gatherProbes(): Probes {
  const env: Record<string, string | undefined> = { ...process.env };
  return {
    stdinTTY: process.stdin.isTTY ?? false,
    stdoutTTY: process.stdout.isTTY ?? false,
    ttyInitOk: ttyInitWorks(),
    sttySize: sttySize(),
    streamSize: streamSize(),
    env,
    platform: process.platform,
    commands: {
      xclip: hasCommand("xclip", env),
      wlCopy: hasCommand("wl-copy", env),
      xdgOpen: hasCommand("xdg-open", env),
      termuxApi: hasCommand("termux-clipboard-set", env),
    },
  };
}

export type RawTerminal = {
  stream: ReadStream;
  setRaw: (on: boolean) => void;
  close: () => void;
};

// Raw mode is a tty-tier privilege. On any other tier, or when the stream
// refuses, this returns null and the caller falls back to line mode.
export function openRawTerminal(): RawTerminal | null {
  // Frame mode writes cursor addressing to stdout. A TTY on stdin with a pipe
  // on stdout would put escape bytes in that pipe, which is the one thing the
  // plain-mode contract forbids.
  if (!process.stdin.isTTY || !process.stdout.isTTY) return null;
  try {
    const stream = new ReadStream(0);
    return {
      stream,
      setRaw: (on: boolean) => stream.setRawMode(on),
      close: () => stream.destroy(),
    };
  } catch {
    return null;
  }
}
