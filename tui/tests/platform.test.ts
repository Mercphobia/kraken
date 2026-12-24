// Platform detection (docs/03-platform.md): three tiers, detected in order,
// every step allowed to fail quietly.
//
// detectCaps is a pure function of its probes, so each tier is tested with
// the probes faked -- the same injection the renderer relies on. No test in
// this file needs a real terminal, which is the point: the machine these
// tests were written on does not have one.

import { test } from "node:test";
import assert from "node:assert/strict";

import { detectCaps, type Probes } from "../src/platform.ts";

function probes(overrides: Partial<Probes> = {}): Probes {
  return {
    stdinTTY: false,
    stdoutTTY: false,
    ttyInitOk: false,
    sttySize: null,
    env: {},
    platform: "linux",
    commands: { xclip: false, wlCopy: false, xdgOpen: false, termuxApi: false },
    ...overrides,
  };
}

test("tty tier needs both streams and a working tty open", () => {
  const caps = detectCaps(
    probes({
      stdinTTY: true,
      stdoutTTY: true,
      ttyInitOk: true,
      sttySize: { rows: 40, cols: 120 },
      env: { TERM: "xterm-256color", LANG: "en_US.UTF-8" },
    }),
  );
  assert.equal(caps.tier, "tty");
  assert.equal(caps.width, 120);
  assert.equal(caps.height, 40);
  assert.equal(caps.colors, 256);
  assert.equal(caps.unicode, true);
});

test("a failed tty open falls to ioctl when stty still answers", () => {
  // The measured machine in docs/03-platform.md: node:tty throws
  // ERR_TTY_INIT_FAILED, but `stty size < /dev/tty` works.
  const caps = detectCaps(
    probes({
      stdinTTY: true,
      stdoutTTY: true,
      ttyInitOk: false,
      sttySize: { rows: 24, cols: 80 },
    }),
  );
  assert.equal(caps.tier, "ioctl");
  assert.equal(caps.width, 80);
  assert.equal(caps.height, 24);
});

test("the stream's own size wins over stty and the env (the Termux case)", () => {
  const from_stream = detectCaps(
    probes({
      stdinTTY: true,
      stdoutTTY: true,
      ttyInitOk: true,
      sttySize: null,
      streamSize: { rows: 30, cols: 46 },
      env: { TERM: "xterm-256color", LANG: "en_US.UTF-8", COLUMNS: "80", LINES: "24" },
    }),
  );
  assert.equal(from_stream.tier, "tty");
  assert.equal(from_stream.width, 46);
  assert.equal(from_stream.height, 30);

  const beats_stty = detectCaps(
    probes({
      stdinTTY: true,
      stdoutTTY: true,
      ttyInitOk: true,
      sttySize: { rows: 24, cols: 80 },
      streamSize: { rows: 31, cols: 52 },
    }),
  );
  assert.equal(beats_stty.width, 52);
  assert.equal(beats_stty.height, 31);
});

test("one non-tty stream is enough to leave the tty tier", () => {
  const caps = detectCaps(
    probes({ stdinTTY: true, stdoutTTY: false, ttyInitOk: true, sttySize: { rows: 24, cols: 80 } }),
  );
  assert.equal(caps.tier, "ioctl");
});

test("plain is the floor, sized from COLUMNS and LINES", () => {
  const caps = detectCaps(probes({ env: { COLUMNS: "100", LINES: "30" } }));
  assert.equal(caps.tier, "plain");
  assert.equal(caps.width, 100);
  assert.equal(caps.height, 30);
});

test("plain falls back to 80x24 with no size anywhere", () => {
  const caps = detectCaps(probes());
  assert.equal(caps.tier, "plain");
  assert.equal(caps.width, 80);
  assert.equal(caps.height, 24);
});

test("colors follow TERM: 256, 16, or none for dumb and unset", () => {
  assert.equal(detectCaps(probes({ env: { TERM: "screen-256color" } })).colors, 256);
  assert.equal(detectCaps(probes({ env: { TERM: "xterm" } })).colors, 16);
  assert.equal(detectCaps(probes({ env: { TERM: "dumb" } })).colors, 0);
  assert.equal(detectCaps(probes({ env: {} })).colors, 0);
});

test("unicode follows the locale, not the terminal", () => {
  assert.equal(detectCaps(probes({ env: { LANG: "id_ID.UTF-8" } })).unicode, true);
  assert.equal(detectCaps(probes({ env: { LC_ALL: "C.UTF-8" } })).unicode, true);
  assert.equal(detectCaps(probes({ env: { LANG: "C" } })).unicode, false);
  assert.equal(detectCaps(probes({ env: {} })).unicode, false);
});

test("termux probes give termux clipboard and opener", () => {
  const caps = detectCaps(
    probes({
      platform: "android",
      env: { TERMUX_VERSION: "0.118.0", PREFIX: "/data/data/com.termux/files/usr" },
      commands: { xclip: false, wlCopy: false, xdgOpen: false, termuxApi: true },
    }),
  );
  assert.equal(caps.isTermux, true);
  assert.equal(caps.isAndroid, true);
  assert.equal(caps.clipboard, "termux");
  assert.equal(caps.opener, "termux-open");
});

test("desktop clipboard prefers wayland, then xclip, then none", () => {
  const both = detectCaps(
    probes({ commands: { xclip: true, wlCopy: true, xdgOpen: true, termuxApi: false } }),
  );
  assert.equal(both.clipboard, "wl-copy");
  assert.equal(both.opener, "xdg-open");
  const xOnly = detectCaps(
    probes({ commands: { xclip: true, wlCopy: false, xdgOpen: false, termuxApi: false } }),
  );
  assert.equal(xOnly.clipboard, "xclip");
  assert.equal(xOnly.opener, "none");
  const bare = detectCaps(probes());
  assert.equal(bare.clipboard, "none");
  assert.equal(bare.opener, "none");
  assert.equal(bare.isTermux, false);
  assert.equal(bare.isAndroid, false);
});
