// Footer text: the four facts that must always be visible (docs/08), in the
// order the pi-style footer prints them.

import { test } from "node:test";
import assert from "node:assert/strict";

import { createUiState } from "../src/state/ui.ts";
import { statusLine } from "../src/status.ts";

test("a fresh session has nothing to show and spends no row", () => {
  assert.equal(statusLine(createUiState()), "");
});

test("every fact from the wire lands on the line", () => {
  const ui = {
    ...createUiState(),
    approval: "ask",
    isolation: "none",
    tokensLeft: 880,
    tainted: true,
  };
  assert.equal(statusLine(ui), "approval: ask | isolation: none | tokens left: 880 | TAINTED");
});

test("session leads and the model closes the footer", () => {
  const ui = {
    ...createUiState(),
    session: "s1",
    model: "deepseek",
    approval: "ask",
    isolation: "none",
    tokensLeft: null,
    tainted: false,
  };
  assert.equal(statusLine(ui), "s1 | approval: ask | isolation: none | deepseek");
});

test("auto is marked, not hidden", () => {
  const ui = { ...createUiState(), approval: "auto", isolation: "user" };
  const text = statusLine(ui);
  assert.ok(text.startsWith("approval: AUTO"), text);
  assert.ok(text.includes("isolation: user"), text);
});

test("the separator comes from the glyph table", () => {
  const ui = { ...createUiState(), approval: "ask", isolation: "none" };
  assert.equal(statusLine(ui, "\u00b7"), "approval: ask \u00b7 isolation: none");
});
