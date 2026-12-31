// Screen buffer and diff renderer (docs/08-tui.md).
// allow-non-ascii: wide-character fixtures prove the continuation cell.
//
// The milestone's measurable claim: after one cell changes, the second
// frame is much smaller than the first. The tests below measure exactly
// that instead of asserting a shape and hoping.

import { test } from "node:test";
import assert from "node:assert/strict";

import { createScreen, diff, paintFull, type Caps } from "../src/screen.ts";

const colorCaps: Caps = {
  tier: "tty",
  width: 80,
  height: 24,
  colors: 256,
  unicode: true,
  isTermux: false,
  isAndroid: false,
  clipboard: "none",
  opener: "none",
};

function filledScreen(): ReturnType<typeof createScreen> {
  const screen = createScreen(80, 24);
  for (let y = 0; y < 24; y++) screen.writeText(0, y, "x".repeat(80), {});
  return screen;
}

test("writeText and line round-trip plain text", () => {
  const screen = createScreen(10, 2);
  screen.writeText(0, 0, "hello", {});
  screen.writeText(2, 1, "world", {});
  assert.equal(screen.line(0), "hello     ");
  assert.equal(screen.line(1), "  world   ");
});

test("a wide character takes two cells, the second a continuation", () => {
  const screen = createScreen(6, 1);
  screen.writeText(0, 0, "あい", {});
  assert.equal(screen.line(0), "あい  ");
  assert.equal(screen.cellAt(0, 0).ch, "あ");
  assert.equal(screen.cellAt(1, 0).ch, ""); // continuation marker
  assert.equal(screen.cellAt(2, 0).ch, "い");
});

test("first frame paints every row with absolute cursor moves", () => {
  const screen = createScreen(4, 2);
  screen.writeText(0, 0, "ab", {});
  const frame = diff(null, screen, colorCaps);
  assert.ok(frame.includes("\x1b[1;1H"));
  assert.ok(frame.includes("\x1b[2;1H"));
  assert.ok(frame.includes("ab"));
});

test("identical frames diff to nothing", () => {
  const a = filledScreen();
  const b = filledScreen();
  assert.equal(diff(a, b, colorCaps), "");
});

test("one changed cell makes a much smaller second frame", () => {
  const before = filledScreen();
  const after = filledScreen();
  after.writeText(40, 12, "y", {});
  const first = diff(null, before, colorCaps);
  const second = diff(before, after, colorCaps);
  assert.ok(second.includes("y"));
  assert.ok(
    second.length < first.length / 4,
    `second frame ${second.length} bytes vs first ${first.length}`,
  );
});

test("color depth follows caps: 256 indexed, 16 basic, 0 none", () => {
  const styled = createScreen(4, 1);
  styled.writeText(0, 0, "err", { fg: 203 });
  assert.ok(diff(null, styled, colorCaps).includes("38;5;203"));
  const basic = diff(null, styled, { ...colorCaps, colors: 16 });
  assert.ok(basic.includes("[91m"), basic);
  const none = diff(null, styled, { ...colorCaps, colors: 0 });
  assert.ok(!none.includes("38;5") && !none.includes("[91m"), none);
});

test("paintFull addresses every row absolutely and never emits a newline", () => {
  const screen = createScreen(10, 3);
  screen.writeText(0, 0, "hello", { fg: 2 });
  screen.writeText(0, 2, "bye", {});
  const out = paintFull(screen, colorCaps);
  // Absolute row addressing, one per row: a repaint that never relies on
  // the cursor wrapping cannot push the screen, whatever the terminal did
  // between frames.
  assert.ok(out.includes("\x1b[1;1H"));
  assert.ok(out.includes("\x1b[2;1H"));
  assert.ok(out.includes("\x1b[3;1H"));
  assert.ok(!out.includes("\n"), "a newline is the one byte that can scroll");
  assert.ok(out.includes("hello") && out.includes("bye"));
  // A styled span is closed, so the row after it does not inherit the color.
  assert.ok(out.includes("\x1b[0m"));
});
