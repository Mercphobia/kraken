// Frame composition: transcript above, editor on the last row.
// allow-non-ascii: a wide-character fixture proves cursor columns.
//
// Frames are built from state and Caps only, so composition is tested at
// phone size (40 columns) where overflow mistakes actually happen.

import { test } from "node:test";
import assert from "node:assert/strict";

import { buildFrame, cursorPosition } from "../src/frame.ts";
import { ASCII_GLYPHS } from "../src/glyphs.ts";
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

test("scroll shows earlier rows instead of the tail", () => {
  const many = Array.from({ length: 8 }, (_, index) => `r${index}`);
  const base = buildFrame(
    { lines: lines(...many), input: "", cursor: 0 },
    { ...caps, width: 20, height: 5 },
  );
  assert.equal(base.line(0).trimEnd(), "r4");
  const scrolled = buildFrame(
    { lines: lines(...many), input: "", cursor: 0, scroll: 2 },
    { ...caps, width: 20, height: 5 },
  );
  assert.equal(scrolled.line(0).trimEnd(), "r2");
  const beyond = buildFrame(
    { lines: lines(...many), input: "", cursor: 0, scroll: 99 },
    { ...caps, width: 20, height: 5 },
  );
  assert.equal(beyond.line(0).trimEnd(), "r0");
});

test("streaming thinking draws dim above the answer fragment", () => {
  const frame = buildFrame(
    {
      lines: [],
      input: "",
      cursor: 0,
      thinking: "weigh it",
      streaming: "answer",
      streamingPrefix: "*",
    },
    { ...caps, width: 40, height: 6 },
  );
  const rows = Array.from({ length: 5 }, (_, index) => frame.line(index));
  const thinkAt = rows.findIndex((row) => row.includes("weigh it"));
  const answerAt = rows.findIndex((row) => row.includes("answer"));
  assert.ok(thinkAt >= 0 && answerAt >= 0, rows.join("|"));
  assert.ok(thinkAt < answerAt, rows.join("|"));
  assert.ok(rows[thinkAt].includes("~"), rows[thinkAt]);
});

test("streaming text drops markdown markers the committed answer removes", () => {
  const frame = buildFrame(
    {
      lines: [],
      input: "",
      cursor: 0,
      streaming: "# Title **bold** `code`",
      streamingPrefix: "*",
    },
    { ...caps, width: 60, height: 5 },
  );
  const row = frame.line(0);
  assert.ok(row.includes("Title bold code"), row);
  assert.ok(!row.includes("#") && !row.includes("**") && !row.includes("`"), row);
});

test("a markdown link renders as label plus url", () => {
  const frame = buildFrame({ lines: lines("[docs](http://x.y)"), input: "", cursor: 0 }, caps);
  assert.equal(frame.line(0).trimEnd(), "docs (http://x.y)");
});

test("code lines paint syntax roles over a tinted block", () => {
  const frame = buildFrame(
    {
      lines: [{ text: "def run():", role: "code", code: "python" }],
      input: "",
      cursor: 0,
    },
    caps,
  );
  assert.equal(frame.line(0).trimEnd(), "def run():");
  assert.equal(frame.cellAt(0, 0).style.fg, 213, "keyword");
  assert.equal(frame.cellAt(4, 0).style.fg, 117, "function");
  assert.equal(frame.cellAt(0, 0).style.bg, 235, "token keeps the code background");
  assert.equal(frame.cellAt(19, 0).style.bg, 235, "row padding keeps the code background");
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

test("the footer is the last row and the editor sits above it", () => {
  const frame = buildFrame(
    { lines: lines("a", "b", "c", "d"), input: "", cursor: 0, status: "TAINTED" },
    caps,
  );
  // height 5 (compact editor): rows 0-2 transcript (newest lines win),
  // row 3 editor, row 4 footer.
  assert.equal(frame.line(0).trimEnd(), "b");
  assert.equal(frame.line(1).trimEnd(), "c");
  assert.equal(frame.line(2).trimEnd(), "d");
  assert.equal(frame.line(3).trimEnd(), ">");
  // caps is 20 columns wide here: the shortcut hint only appears when there
  // is room beside the status text (see the wide-footer test below).
  assert.equal(frame.line(4).trimEnd(), " TAINTED");
});

test("a wide hero puts the mascot beside the welcome text, like Claude Code", () => {
  const wide: Caps = { ...caps, width: 80, height: 10 };
  const hero = [
    { text: "LOGO", role: "mascot1" as const, hero: true },
    { text: "Kraken", role: "title" as const, hero: true, align: "center" as const },
    { text: "----", role: "border" as const, hero: true, align: "center" as const },
  ];
  const frame = buildFrame({ lines: hero, input: "", cursor: 0, glyphs: ASCII_GLYPHS }, wide);
  const rows = Array.from({ length: 6 }, (_, index) => frame.line(index));
  const both = rows.find((row) => row.includes("LOGO") && row.includes("Kraken"));
  assert.ok(both !== undefined, rows.join("\n"));
});

test("a narrow hero keeps the stacked layout", () => {
  const narrow: Caps = { ...caps, width: 40, height: 10 };
  const hero = [
    { text: "LOGO", role: "mascot1" as const, hero: true },
    { text: "Kraken", role: "title" as const, hero: true, align: "center" as const },
  ];
  const frame = buildFrame({ lines: hero, input: "", cursor: 0, glyphs: ASCII_GLYPHS }, narrow);
  const rows = Array.from({ length: 6 }, (_, index) => frame.line(index));
  assert.ok(!rows.some((row) => row.includes("LOGO") && row.includes("Kraken")));
});

test("a wide footer shows the shortcut hint on the right", () => {
  const wide: Caps = { ...caps, width: 80, height: 5 };
  const frame = buildFrame(
    { lines: [], input: "", cursor: 0, status: "approval: ask", glyphs: ASCII_GLYPHS },
    wide,
  );
  const footer = frame.line(4).trim();
  assert.ok(footer.startsWith("approval: ask"), footer);
  assert.ok(footer.endsWith("? for shortcuts"), footer);
});

test("no status means no row is spent on it", () => {
  const frame = buildFrame({ lines: lines("a", "b"), input: "", cursor: 0 }, caps);
  assert.equal(frame.line(3).trimEnd(), "");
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

test("a long panel row wraps and its footer hugs the row above the editor", () => {
  const overlay: Line[] = [
    { text: "── Sessions ───────────────", role: "title" },
    {
      text: "  001A28DB21B8  a_very_long_session_label_that_will_not_fit_on_one_20_column_row",
      role: "text",
    },
    { text: "Esc close", role: "dim" },
  ];
  const tall: Caps = { ...caps, height: 11 };
  const frame = buildFrame({ lines: [], input: "", cursor: 0, overlayLines: overlay }, tall);
  const rows = [0, 1, 2, 3, 4, 5, 6, 7].map((y) => frame.line(y).trimEnd());
  assert.ok(rows.some((row) => row.includes("Sessions")), `popup renders: ${rows.join(" | ")}`);
  const footer = rows.findIndex((row) => row.includes("Esc close"));
  assert.ok(footer >= 0 && rows[footer].endsWith("|"), `footer inside the box: ${rows.join(" | ")}`);
  assert.ok(rows[footer + 1].startsWith("+"), "box closes under the footer");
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

test("a user or tool line is a full-width band, text inset one column", () => {
  const band: Line[] = [
    { text: "write a greeting", role: "user", band: true },
    { text: "plain answer", role: "text" },
  ];
  const frame = buildFrame({ lines: band, input: "", cursor: 0 }, caps);
  // The transcript starts at the top; row 0 is the prompt band, row 1 its answer.
  const y = 0;
  assert.equal(frame.line(y), " write a greeting".padEnd(20));
  for (let x = 0; x < caps.width; x++) {
    assert.equal(frame.cellAt(x, y).style.bg, 237, `cell ${x} of the band is tinted`);
  }
  assert.equal(frame.cellAt(0, y).ch, " ");
  assert.equal(frame.cellAt(1, y).ch, "w");
  // the plain line below carries no background
  assert.equal(frame.cellAt(0, 1).style.bg, undefined);
});

test("the working line is a spinner, the word, and a rule", () => {
  const tall: Caps = { ...caps, height: 10 };
  const frame = buildFrame(
    { lines: [], input: "", cursor: 0, working: "working", glyphs: ASCII_GLYPHS },
    tall,
  );
  // height 10: box rows 7-9, working row 6.
  const text = frame.line(6);
  assert.ok(text.startsWith("* working "), text);
  assert.ok(text.endsWith("-"), "the rule fills the row");
  assert.equal(frame.cellAt(2, 6).style.italic, true);
});

test("a streaming fragment is drawn dim italic above the editor", () => {
  const frame = buildFrame(
    { lines: [], input: "", cursor: 0, streaming: "half an answer" },
    caps,
  );
  assert.equal(frame.line(0).trimEnd(), "half an answer");
  assert.equal(frame.cellAt(0, 0).style.italic, true);
});

test("on a tall terminal the editor is a rounded box with a padded cursor", () => {
  const tall: Caps = { ...caps, height: 10, width: 24 };
  const frame = buildFrame({ lines: [], input: "hi", cursor: 1, glyphs: ASCII_GLYPHS }, tall);
  // box rows 7-9 (no footer): top, input, bottom; the draft sits at column 2.
  assert.equal(frame.line(7), "+" + "-".repeat(22) + "+");
  assert.equal(frame.line(8), "| " + "> hi".padEnd(21) + "|");
  assert.equal(frame.line(9), "+" + "-".repeat(22) + "+");
  assert.deepEqual(
    cursorPosition({ lines: [], input: "hi", cursor: 1, glyphs: ASCII_GLYPHS }, tall),
    { x: 5, y: 8 },
  );
});

test("an empty editor shows the placeholder hint and a draft hides it", () => {
  const tall: Caps = { ...caps, height: 10, width: 40 };
  const hint = buildFrame(
    { lines: [], input: "", cursor: 0, placeholder: "Ask anything", glyphs: ASCII_GLYPHS },
    tall,
  );
  const row = hint.line(8);
  assert.ok(row.includes("Ask anything"), row);
  assert.equal(hint.cellAt(4, 8).style.dim, true);
  const draft = buildFrame(
    { lines: [], input: "hi", cursor: 1, placeholder: "Ask anything", glyphs: ASCII_GLYPHS },
    tall,
  );
  assert.ok(!draft.line(8).includes("Ask anything"));
});

test("the spinner glyph can be overridden and a streaming cursor is appended", () => {
  const tall: Caps = { ...caps, height: 10 };
  const frame = buildFrame(
    { lines: [], input: "", cursor: 0, working: "working", spinner: "X", glyphs: ASCII_GLYPHS },
    tall,
  );
  assert.ok(frame.line(6).startsWith("X working"), frame.line(6));
  const streamed = buildFrame(
    { lines: [], input: "", cursor: 0, streaming: "coming", streamingCursor: "_" },
    caps,
  );
  assert.equal(streamed.line(0).trimEnd(), "coming_");
});

test("a prefixed line hangs its wrapped rows under the text", () => {
  const tall: Caps = { ...caps, height: 10, width: 24 };
  const frame = buildFrame(
    {
      lines: [{ text: "123456789012345678901234567890", role: "text", prefix: "> " }],
      input: "",
      cursor: 0,
      glyphs: ASCII_GLYPHS,
    },
    tall,
  );
  assert.equal(frame.line(0).trimEnd(), "> 1234567890123456789012");
  assert.equal(frame.line(1).trimEnd(), "  34567890");
});

test("a narrow footer keeps its facts and drops the shortcut hint", () => {
  const narrow: Caps = { ...caps, width: 46, height: 10 };
  const frame = buildFrame(
    { lines: [], input: "", cursor: 0, status: "stdio | approval: ask", glyphs: ASCII_GLYPHS },
    narrow,
  );
  assert.ok(!frame.line(9).includes("? for shortcuts"), frame.line(9));
});

test("two footer lines from footerLines replace the single status row", () => {
  const frame = buildFrame(
    { lines: lines("a"), input: "", cursor: 0, footer: ["~/proj (main)", "stats line"] },
    caps,
  );
  assert.equal(frame.line(3).trimEnd(), "~/proj (main)");
  assert.equal(frame.line(4).trimEnd(), "stats line");
});
