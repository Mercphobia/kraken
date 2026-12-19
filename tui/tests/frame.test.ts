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

test("a header takes the top row and the transcript keeps the rest", () => {
  const frame = buildFrame(
    { lines: lines("a", "b", "c"), input: "", cursor: 0, header: "kraken  s1  echo" },
    caps,
  );
  assert.equal(frame.line(0).trimEnd(), "kraken  s1  echo");
  // rows 1-3 hold the newest transcript lines, row 4 is the editor.
  assert.equal(frame.line(2).trimEnd(), "b");
  assert.equal(frame.line(3).trimEnd(), "c");
  assert.equal(frame.line(4).trimEnd(), ">");
});

test("a long transcript line wraps instead of clipping at the edge", () => {
  const long = "alpha beta gamma delta epsilon zeta eta theta";
  const frame = buildFrame({ lines: lines(long), input: "", cursor: 0 }, caps);
  const rows = [0, 1, 2, 3].map((y) => frame.line(y).trimEnd());
  // width 20: the text is on at least two rows and no row runs past the edge.
  assert.ok(rows.filter((row) => row !== "").length >= 2, rows.join(" | "));
  for (const row of rows) assert.ok(row.length <= 20, row);
  const rebuilt = rows.join(" ").replace(/\s+/g, " ").trim();
  assert.ok(rebuilt.includes("alpha beta gamma delta"), rebuilt);
  assert.ok(rebuilt.includes("eta theta"), rebuilt);
});

test("the editor prompt mark is a parameter and the cursor counts its width", () => {
  const frame = buildFrame({ lines: [], input: "hi", cursor: 1, prompt: "Q" }, caps);
  assert.equal(frame.line(4).trimEnd(), "Q hi");
  assert.deepEqual(
    cursorPosition({ lines: [], input: "hi", cursor: 1, prompt: "Q" }, caps),
    { x: 3, y: 4 },
  );
});

test("a long panel row wraps and the footer stays on the last row", () => {
  const overlay: Line[] = [
    { text: "── Sessions ───────────────", role: "title" },
    {
      text: "  001A28DB21B8  a_very_long_session_label_that_will_not_fit_on_one_20_column_row",
      role: "text",
    },
    { text: "Esc close", role: "dim" },
  ];
  const frame = buildFrame({ lines: [], input: "", cursor: 0, overlayLines: overlay }, caps);
  const rows = [0, 1, 2, 3].map((y) => frame.line(y).trimEnd());
  assert.ok(rows[0].includes("Sessions"), rows.join(" | "));
  assert.ok(rows[3] === "Esc close", `footer pinned to the last content row: ${rows.join(" | ")}`);
  assert.ok(rows[1].length <= 20, "body row wrapped to the width");
});

test("a long dock diff line wraps and the hint survives the cut", () => {
  const wide: Caps = { ...caps, width: 60, height: 7 };
  const dock: Line[] = [
    { text: "approval: edit big.txt (risk)", role: "warn" },
    {
      text:
        "+ a_diff_line_that_is_much_longer_than_sixty_columns_so_it_must_wrap_somewhere_here" +
        "_and_keep_going_a_bit_more",
      role: "ok",
    },
    { text: "Tab full diff | Alt+Y approve | Alt+N reject", role: "dim" },
  ];
  const frame = buildFrame({ lines: [], input: "", cursor: 0, dockLines: dock }, wide);
  const last = wide.height - 1;
  const rows = [0, 1, 2, 3, 4].map((y) => frame.line(y).trimEnd());
  assert.ok(rows.some((row) => row.includes("approval: edit big.txt")), rows.join(" | "));
  assert.ok(
    frame.line(last - 1).trimEnd().includes("Tab full diff"),
    `hint must survive the cut: ${rows.join(" | ")}`,
  );
  for (const row of rows) assert.ok(row.length <= 60, `no row past the edge: ${row}`);
  assert.ok(rows.some((row) => row.startsWith("+ a_diff")), "diff content wrapped, not clipped");
});
