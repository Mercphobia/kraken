// Panels (docs/08-tui.md): data fetched on open, pending until it lands.
//
// A panel that has been opened but not answered renders "not asked yet" --
// the plan's wording for the pending state -- never a blank that looks
// like an empty result.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  closedPanel,
  openPanel,
  panelRequest,
  fillPanel,
  failPanel,
  renderPanel,
} from "../src/panels.ts";

test("opening a data panel sets pending and renders not asked yet", () => {
  const panel = openPanel("sessions");
  assert.equal(panel.pending, true);
  assert.equal(panel.rows, null);
  const texts = renderPanel(panel).map((line) => line.text);
  assert.ok(texts.some((text) => text.includes("not asked yet")), texts.join(" | "));
});

test("the keys panel is static: no fetch, no pending", () => {
  const panel = openPanel("keys");
  assert.equal(panel.pending, false);
  assert.ok(panel.rows !== null && panel.rows.length > 0);
  assert.equal(panelRequest("keys"), null);
});

test("each data panel fetches its own command on open", () => {
  assert.deepEqual(panelRequest("sessions"), { t: "slash", command: "sessions", args: "--json" });
  assert.deepEqual(panelRequest("memory"), { t: "slash", command: "knowledge", args: "--json" });
  assert.deepEqual(panelRequest("identity"), { t: "slash", command: "identity", args: "--json" });
  assert.deepEqual(panelRequest("replay"), { t: "slash", command: "replay", args: "--summary" });
});

test("fillPanel parses a JSON array reply into rows and clears pending", () => {
  const panel = fillPanel(openPanel("sessions"), '["alpha", "beta"]');
  assert.equal(panel.pending, false);
  assert.deepEqual(panel.rows, ["alpha", "beta"]);
  const objects = fillPanel(openPanel("memory"), '[{"id": 1}]');
  assert.deepEqual(objects.rows, ['{"id":1}']);
});

test("fillPanel falls back to raw lines for non-JSON replies", () => {
  const panel = fillPanel(openPanel("replay"), "turn 1\nturn 2");
  assert.deepEqual(panel.rows, ["turn 1", "turn 2"]);
});

test("fillPanel does not mutate the panel it was given", () => {
  const before = openPanel("sessions");
  fillPanel(before, '["x"]');
  assert.equal(before.pending, true);
  assert.equal(before.rows, null);
});

test("failPanel records the error and clears pending", () => {
  const panel = failPanel(openPanel("identity"), "unknown slash command");
  assert.equal(panel.pending, false);
  assert.equal(panel.error, "unknown slash command");
  const texts = renderPanel(panel).map((line) => line.text);
  assert.ok(texts.some((text) => text.includes("unknown slash command")));
});

test("a closed panel renders nothing beyond its absence", () => {
  const panel = closedPanel("sessions");
  assert.equal(panel.pending, false);
  assert.equal(panel.rows, null);
});
