// Status line text: the four facts that must always be visible (docs/08).

import { test } from "node:test";
import assert from "node:assert/strict";

import { createUiState } from "../src/state/ui.ts";
import { headerLine, statusLine } from "../src/status.ts";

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

test("auto is marked, not hidden", () => {
  const ui = { ...createUiState(), approval: "auto", isolation: "user" };
  const text = statusLine(ui);
  assert.ok(text.startsWith("approval: AUTO"), text);
  assert.ok(text.includes("isolation: user"), text);
});

test("the header names the session and model the engine reported", () => {
  let ui = createUiState();
  assert.equal(headerLine(ui), "kraken");
  ui = {
    ...ui,
    session: "s1",
    model: "deepseek",
  };
  const text = headerLine(ui);
  assert.ok(text.startsWith("kraken"), text);
  assert.ok(text.includes("s1"), text);
  assert.ok(text.includes("deepseek"), text);
});
