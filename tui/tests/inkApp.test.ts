// React + Ink view (tui/src/ink/app.ts): the Hermes-shaped renderer over the
// same UiState. ink-testing-library renders to a string, so the frame is
// asserted like any other pure output.
//
// Ink is an optional dependency: the test skips itself when tui/node_modules
// has not been installed (bootstrap runs the tests before npm install).

import { test, type TestContext } from "node:test";
import assert from "node:assert/strict";

import { ASCII_GLYPHS } from "../src/glyphs.ts";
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
      view: view({ overlayLines: [{ text: "Sessions", role: "section" }] }),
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
