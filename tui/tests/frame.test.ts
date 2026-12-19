// Frame composition: transcript above, editor on the last row.
// allow-non-ascii: a wide-character fixture proves cursor columns.
//
// Frames are built from state and Caps only, so composition is tested at
// phone size (40 columns) where overflow mistakes actually happen.

import { test } from "node:test";
import assert from "node:assert/strict";

import { buildFrame, cursorPosition } from "../src/frame.ts";
import type { Caps } from "../src/platform.ts";
import type { Line } from "../src/message.ts";

const caps: Caps = {
  tier: "tty",
  width: 20,
  height: 5,
  colors: 256,
  unicode: true,
  isTermux: false,
  isAndroid: false,
  clipboard: "none",
  opener: "none",
};

function lines(...texts: string[]): Line[] {
  return texts.map((text) => ({ text, role: "text" as const }));
}

test("transcript fills the rows above the input row", () => {
  const frame = buildFrame({ lines: lines("a", "b"), input: "", cursor: 0 }, caps);
  assert.equal(frame.line(0).trimEnd(), "a");
  assert.equal(frame.line(1).trimEnd(), "b");
  assert.equal(frame.line(4).trimEnd(), ">");
});

test("overflow keeps the newest lines, not the oldest", () => {
  const frame = buildFrame(
    { lines: lines("1", "2", "3", "4", "5", "6", "7"), input: "", cursor: 0 },
    caps,
  );
  assert.deepEqual(
    [frame.line(0), frame.line(1), frame.line(2), frame.line(3)].map((l) => l.trimEnd()),
    ["4", "5", "6", "7"],
  );
});

test("the input row shows the draft after the prompt marker", () => {
  const frame = buildFrame({ lines: [], input: "hello", cursor: 5 }, caps);
  assert.equal(frame.line(4).trimEnd(), "> hello");
});

test("cursor position counts columns, including wide characters", () => {
  assert.deepEqual(cursorPosition({ lines: [], input: "ab", cursor: 2 }, caps), { x: 4, y: 4 });
  assert.deepEqual(cursorPosition({ lines: [], input: "あ", cursor: 1 }, caps), { x: 4, y: 4 });
  assert.deepEqual(cursorPosition({ lines: [], input: "ab", cursor: 0 }, caps), { x: 2, y: 4 });
});

test("a status line takes one row above the editor and leaves the rest to the transcript", () => {
  const frame = buildFrame(
    { lines: lines("a", "b", "c", "d"), input: "", cursor: 0, status: "TAINTED" },
    caps,
  );
  // height 5: rows 0-2 transcript (newest lines win), row 3 status, row 4 editor.
  assert.equal(frame.line(0).trimEnd(), "b");
  assert.equal(frame.line(1).trimEnd(), "c");
  assert.equal(frame.line(2).trimEnd(), "d");
  assert.equal(frame.line(3).trimEnd(), "TAINTED");
  assert.equal(frame.line(4).trimEnd(), ">");
});

test("no status means no row is spent on it", () => {
  const frame = buildFrame({ lines: lines("a", "b"), input: "", cursor: 0 }, caps);
  assert.equal(frame.line(3).trimEnd(), "");
  assert.equal(frame.line(4).trimEnd(), ">");
});
