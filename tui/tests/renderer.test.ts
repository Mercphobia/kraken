// Renderer selection: React + Ink by default (Hermes shape), the built-in
// frame painter with KRAKEN_TUI_RENDERER=frame (or cell / classic).

import { test } from "node:test";
import assert from "node:assert/strict";

import { inkRendererWanted } from "../src/renderer.ts";

test("Ink is the default renderer and frame/cell/classic opt out", () => {
  assert.equal(inkRendererWanted({}), true);
  assert.equal(inkRendererWanted({ KRAKEN_TUI_RENDERER: "" }), true);
  assert.equal(inkRendererWanted({ KRAKEN_TUI_RENDERER: "ink" }), true);
  assert.equal(inkRendererWanted({ KRAKEN_TUI_RENDERER: "frame" }), false);
  assert.equal(inkRendererWanted({ KRAKEN_TUI_RENDERER: " CELL " }), false);
  assert.equal(inkRendererWanted({ KRAKEN_TUI_RENDERER: "classic" }), false);
});
