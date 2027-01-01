// React + Ink view (tui/src/ink/app.ts): the Hermes-shaped renderer over the
// same UiState. ink-testing-library renders to a string, so the frame is
// asserted like any other pure output.
//
// Ink is an optional dependency: the test skips itself when tui/node_modules
// has not been installed (bootstrap runs the tests before npm install).

import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";

import { ASCII_GLYPHS, UNICODE_GLYPHS } from "../src/glyphs.ts";
import type { InkView } from "../src/ink/app.ts";

type InkModules = {
  createElement: typeof import("react").createElement;
  render: typeof import("ink-testing-library").render;
  App: typeof import("../src/ink/app.ts").App;
};

let cached: InkModules | null | undefined;

async function inkModules(): Promise<InkModules | null> {
  if (cached !== undefined) return cached;
  try {
    const [react, testing, app] = await Promise.all([
      import("react"),
      import("ink-testing-library"),
      import("../src/ink/app.ts"),
    ]);
    cached = { createElement: react.createElement, render: testing.render, App: app.App };
  } catch {
    cached = null;
  }
  return cached;
}

function view(overrides: Partial<InkView>): InkView {
  return {
    width: 40,
    height: 6,
    lines: [],
    input: "",
    cursor: 0,
    glyphs: ASCII_GLYPHS,
    ...overrides,
  };
}

test("the ink app renders the transcript, working line, editor and status", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const instance = ink.render(
    ink.createElement(ink.App, {
      view: view({
        height: 10,
        lines: [{ text: "hello from the transcript", role: "text" }],
        input: "draft",
        cursor: 5,
        status: "s1 | tokens left: 10",
        working: "working | 2s",
        spinner: "*",
        prompt: ">",
      }),
    }),
  );
  const frame = instance.lastFrame() ?? "";
  assert.ok(frame.includes("hello from the transcript"), frame);
  assert.ok(frame.includes("draft"), frame);
  assert.ok(frame.includes("tokens left"), frame);
  assert.ok(frame.includes("working"), frame);
  instance.unmount();
});

test("the ink app shows dock lines and swaps the transcript for an overlay", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const dock = ink.render(
    ink.createElement(ink.App, {
      view: view({
        lines: [{ text: "hidden transcript", role: "text" }],
        dockLines: [{ text: "approval: write x (risk)", role: "warn" }],
      }),
    }),
  );
  const dockFrame = dock.lastFrame() ?? "";
  assert.ok(dockFrame.includes("approval: write x"), dockFrame);
  dock.unmount();

  const overlay = ink.render(
    ink.createElement(ink.App, {
      view: view({
        lines: [{ text: "hidden transcript", role: "text" }],
        overlayLines: [
          { text: "Sessions (3)", role: "section" },
          { text: "  s1", role: "text" },
        ],
      }),
    }),
  );
  const overlayFrame = overlay.lastFrame() ?? "";
  assert.ok(overlayFrame.includes("Sessions (3)"), overlayFrame);
  assert.ok(!overlayFrame.includes("hidden transcript"), overlayFrame);
  overlay.unmount();
});

test("the ink app frames overlays and docks in rounded borders", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const dock = ink.render(
    ink.createElement(ink.App, {
      view: view({
        height: 10,
        dockLines: [{ text: "approval: run the tests?", role: "warn" }],
      }),
    }),
  );
  const dockFrame = dock.lastFrame() ?? "";
  assert.ok(dockFrame.includes("approval: run the tests?"), dockFrame);
  assert.ok(dockFrame.includes("\u256d"), dockFrame);
  assert.ok(dockFrame.includes("\u2570"), dockFrame);
  dock.unmount();

  const overlay = ink.render(
    ink.createElement(ink.App, {
      view: view({ height: 10, overlayLines: [{ text: "Sessions", role: "section" }] }),
    }),
  );
  const overlayFrame = overlay.lastFrame() ?? "";
  assert.ok(overlayFrame.includes("Sessions"), overlayFrame);
  assert.ok(overlayFrame.includes("\u256d"), overlayFrame);
  overlay.unmount();
});

test("the ink app wraps long transcript lines to the view width", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const long = "word ".repeat(30).trim();
  const instance = ink.render(
    ink.createElement(ink.App, {
      view: view({ width: 24, height: 8, lines: [{ text: long, role: "text" }] }),
    }),
  );
  const frame = instance.lastFrame() ?? "";
  const rows = frame.split("\n").filter((row) => row.includes("word"));
  assert.ok(rows.length >= 2, frame);
  for (const row of rows) {
    assert.ok(row.length <= 24, `row wider than the view: ${row}`);
  }
  instance.unmount();
});

const PI_INFO = {
  cwd: "/home/u/proj",
  branch: "main",
  version: "0.4.0",
  session: "s1",
  model: "deepseek-v4.1",
  thinking: "off",
  approval: "ask",
  isolation: "none",
  tokensLeft: 1200,
  tokensLimit: null as number | null,
  costIn: 0,
  costOut: 0,
  usage: { prompt: 0, completion: 0, cacheRead: 0, cacheWrite: 0, toolCalls: 0 },
  tainted: false,
};

test("the ink app paints the pi-style header, editor rules and footer", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const header = ink.render(
    ink.createElement(ink.App, {
      view: view({
        width: 60,
        height: 12,
        glyphs: UNICODE_GLYPHS,
        info: PI_INFO,
        lines: [{ text: "kraken v0.4.0", role: "title", hero: true }],
      }),
    }),
  );
  const headerFrame = header.lastFrame() ?? "";
  assert.ok(headerFrame.includes("kraken"), headerFrame);
  assert.ok(headerFrame.includes("v0.4.0"), headerFrame);
  assert.ok(headerFrame.includes("/ commands"), headerFrame);
  assert.ok(headerFrame.includes("ctrl+p"), headerFrame);
  header.unmount();

  const body = ink.render(
    ink.createElement(ink.App, {
      view: view({
        width: 100,
        height: 14,
        glyphs: UNICODE_GLYPHS,
        info: PI_INFO,
        lines: [{ text: "hello", role: "text" }],
      }),
    }),
  );
  const frame = body.lastFrame() ?? "";
  assert.ok(frame.includes("\u2500".repeat(20)), "the editor is framed by rules");
  assert.ok(frame.includes("/home/u/proj"), frame);
  assert.ok(frame.includes("approval ask"), frame);
  assert.ok(frame.includes("deepseek-v4.1"), frame);
  body.unmount();
});

test("a tool call and its result render as one block under a bold title", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const G = UNICODE_GLYPHS;
  const instance = ink.render(
    ink.createElement(ink.App, {
      view: view({
        width: 60,
        height: 16,
        glyphs: G,
        info: PI_INFO,
        lines: [
          { text: "refactor the parser", role: "userLine", prefix: G.userMark },
          { text: "read src/parser.ts", role: "tool", prefix: G.blockMark },
          { text: "export function parse() {", role: "dim", prefix: G.resultMark },
          { text: "  return tokens;", role: "dim", prefix: " ".repeat(G.resultMark.length) },
          { text: "done", role: "text" },
        ],
      }),
    }),
  );
  const frame = instance.lastFrame() ?? "";
  const rows = frame.split("\n");
  const titleRow = rows.findIndex((row) => row.includes("read src/parser.ts"));
  assert.ok(titleRow >= 0, frame);
  assert.ok(rows[titleRow].includes(G.blockMark.trim()), frame);
  assert.ok(rows[titleRow + 1].includes("export function parse() {"), frame);
  assert.ok(frame.includes("done"), frame);
  instance.unmount();
});

test("a long tool result folds to ten lines with a ctrl+o hint until expanded", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const G = UNICODE_GLYPHS;
  const rows: Array<{ text: string; role: string; prefix?: string }> = [
    { text: "read src/big.ts", role: "tool", prefix: G.blockMark },
  ];
  for (let at = 0; at < 15; at++) {
    rows.push({
      text: `line ${at + 1}`,
      role: "dim",
      prefix: at === 0 ? G.resultMark : " ".repeat(G.resultMark.length),
    });
  }
  const collapsed = ink.render(
    ink.createElement(ink.App, {
      view: view({ width: 60, height: 24, glyphs: G, info: PI_INFO, lines: rows as never }),
    }),
  );
  const folded = collapsed.lastFrame() ?? "";
  assert.ok(folded.includes("line 10"), folded);
  assert.ok(!folded.includes("line 15"), folded);
  assert.ok(folded.includes("5 more lines, ctrl+o to expand"), folded);
  collapsed.unmount();

  const expanded = ink.render(
    ink.createElement(ink.App, {
      view: view({
        width: 60,
        height: 24,
        glyphs: G,
        info: PI_INFO,
        expanded: true,
        lines: rows as never,
      }),
    }),
  );
  const open = expanded.lastFrame() ?? "";
  assert.ok(open.includes("line 15"), open);
  assert.ok(!open.includes("ctrl+o to expand"), open);
  expanded.unmount();
});


test("the loader sits between rules with a cancel hint and diff rows tint", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const instance = ink.render(
    ink.createElement(ink.App, {
      view: view({
        width: 60,
        height: 14,
        glyphs: UNICODE_GLYPHS,
        info: PI_INFO,
        working: "working | 3s",
        spinner: "*",
      }),
    }),
  );
  const frame = instance.lastFrame() ?? "";
  assert.ok(frame.includes("working | 3s"), frame);
  assert.ok(frame.includes("esc to cancel"), frame);
  const rules = frame.split("\n").filter((row) => row.includes("\u2500".repeat(20)));
  assert.ok(rules.length >= 4, "loader rules plus editor rules");
  instance.unmount();
});

test("diff rows pick pi toolDiff colours", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const { diffRowColor } = await import("../src/ink/app.ts");
  assert.equal(diffRowColor("+ added"), "#b5bd68");
  assert.equal(diffRowColor("- removed"), "#cc6666");
  assert.equal(diffRowColor("@@ hunk @@"), "#f0c674");
  assert.equal(diffRowColor(" context"), "#808080");
});

test("ctrl+o expands the header hints into the full startup list", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const headerView = (expanded: boolean) =>
    view({
      width: 70,
      height: 18,
      glyphs: UNICODE_GLYPHS,
      info: PI_INFO,
      expanded,
      lines: [{ text: "kraken v0.4.0", role: "title", hero: true }],
    });
  const compact = ink.render(ink.createElement(ink.App, { view: headerView(false) }));
  const compactFrame = compact.lastFrame() ?? "";
  assert.ok(compactFrame.includes("ctrl+o to show full startup help"), compactFrame);
  compact.unmount();

  const full = ink.render(ink.createElement(ink.App, { view: headerView(true) }));
  const fullFrame = full.lastFrame() ?? "";
  assert.ok(fullFrame.includes("ctrl+r sessions"), fullFrame);
  assert.ok(fullFrame.includes("shift+tab approval mode"), fullFrame);
  full.unmount();
});
test("attached images show above the editor until sent", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const instance = ink.render(
    ink.createElement(ink.App, {
      view: view({ width: 60, height: 12, glyphs: UNICODE_GLYPHS, info: PI_INFO, attachments: ["a.png", "b.jpg"] }),
    }),
  );
  const frame = instance.lastFrame() ?? "";
  assert.ok(frame.includes("[img] 2 attached"), frame);
  assert.ok(frame.includes("a.png, b.jpg"), frame);
  assert.ok(frame.includes("/image clears"), frame);
  instance.unmount();
});
test("an attached image preview draws half-block pixels above the editor", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const instance = ink.render(
    ink.createElement(ink.App, {
      view: view({
        width: 60,
        height: 14,
        glyphs: UNICODE_GLYPHS,
        info: PI_INFO,
        attachments: ["shot.png"],
        preview: [
          [
            { ch: "\u2580", fg: "#ff0000", bg: "#0000ff" },
            { ch: "\u2580", fg: "#00ff00", bg: "#000000" },
          ],
        ],
      }),
    }),
  );
  const frame = instance.lastFrame() ?? "";
  assert.ok(frame.includes("\u2580\u2580"), JSON.stringify(frame));
  assert.ok(frame.includes("[img] 1 attached"), frame);
  instance.unmount();
});

test("the footer shows pi token stats, context percent and the git branch", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const info = {
    ...PI_INFO,
    tokensLeft: 8000,
    tokensLimit: 10000,
    usage: { prompt: 1200, completion: 340, cacheRead: 5000, cacheWrite: 100, toolCalls: 3 },
  };
  const instance = ink.render(
    ink.createElement(ink.App, {
      view: view({ width: 110, height: 12, glyphs: UNICODE_GLYPHS, info, lines: [{ text: "x", role: "text" }] }),
    }),
  );
  const frame = instance.lastFrame() ?? "";
  assert.ok(frame.includes("(main)"), frame);
  assert.ok(frame.includes("\u21911.2k"), frame);
  assert.ok(frame.includes("\u2193340"), frame);
  assert.ok(frame.includes("R5.0k"), frame);
  assert.ok(frame.includes("W100"), frame);
  assert.ok(frame.includes("20.0%/10.0k"), frame);
  assert.ok(frame.includes("deepseek-v4.1"), frame);
  instance.unmount();
});

test("the footer shows the thinking level beside the model", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const off = ink.render(
    ink.createElement(ink.App, {
      view: view({ width: 110, height: 10, glyphs: UNICODE_GLYPHS, info: PI_INFO }),
    }),
  );
  assert.ok((off.lastFrame() ?? "").includes("thinking off"), off.lastFrame() ?? "");
  off.unmount();
  const high = ink.render(
    ink.createElement(ink.App, {
      view: view({ width: 110, height: 10, glyphs: UNICODE_GLYPHS, info: { ...PI_INFO, thinking: "high" } }),
    }),
  );
  assert.ok((high.lastFrame() ?? "").includes("deepseek-v4.1 \u2022 high"), high.lastFrame() ?? "");
  high.unmount();
});

test("quick pickers draw as a dropdown above the editor, not over the transcript", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const instance = ink.render(
    ink.createElement(ink.App, {
      view: view({
        width: 60,
        height: 16,
        glyphs: UNICODE_GLYPHS,
        overlayPanel: "commands",
        lines: [{ text: "visible transcript", role: "text" }],
        overlayLines: [
          { text: "Commands (2)", role: "section" },
          { text: "/model  switch model", role: "selected" },
          { text: "/theme  change theme", role: "text" },
        ],
      }),
    }),
  );
  const frame = instance.lastFrame() ?? "";
  assert.ok(frame.includes("visible transcript"), frame);
  assert.ok(frame.includes("/model  switch model"), frame);
  assert.ok(frame.includes("\u256d"), frame);
  instance.unmount();

  const panel = ink.render(
    ink.createElement(ink.App, {
      view: view({
        width: 60,
        height: 16,
        glyphs: UNICODE_GLYPHS,
        overlayPanel: "sessions",
        lines: [{ text: "hidden transcript", role: "text" }],
        overlayLines: [{ text: "Sessions", role: "section" }],
      }),
    }),
  );
  const panelFrame = panel.lastFrame() ?? "";
  assert.ok(panelFrame.includes("Sessions"), panelFrame);
  assert.ok(!panelFrame.includes("hidden transcript"), panelFrame);
  panel.unmount();
});

test("expanded startup help lists the loaded resources", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const instance = ink.render(
    ink.createElement(ink.App, {
      view: view({
        width: 80,
        height: 24,
        glyphs: UNICODE_GLYPHS,
        info: PI_INFO,
        expanded: true,
        resources: { skills: ["demo", "other"], plugins: [], prompts: ["review"] },
        lines: [{ text: "kraken v0.4.0", role: "title", hero: true }],
      }),
    }),
  );
  const frame = instance.lastFrame() ?? "";
  assert.ok(frame.includes("skills (2): demo, other"), frame);
  assert.ok(frame.includes("plugins (0)"), frame);
  assert.ok(frame.includes("prompts (1): review"), frame);
  instance.unmount();
});

test("the footer shows $cost when the engine sent token prices", async (t: TestContext) => {
  const ink = await inkModules();
  if (ink === null) return t.skip("ink not installed (cd tui && npm install)");
  const info = {
    ...PI_INFO,
    costIn: 3,
    costOut: 15,
    usage: { prompt: 1_000_000, completion: 100_000, cacheRead: 0, cacheWrite: 0, toolCalls: 1 },
  };
  const instance = ink.render(
    ink.createElement(ink.App, {
      view: view({ width: 120, height: 10, glyphs: UNICODE_GLYPHS, info }),
    }),
  );
  const frame = instance.lastFrame() ?? "";
  // 1M input at $3 + 0.1M output at $15 = $4.500
  assert.ok(frame.includes("$4.500"), frame);
  instance.unmount();
});
