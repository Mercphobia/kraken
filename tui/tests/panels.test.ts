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
  fuzzyCommands,
  fuzzyPaths,
  renderCommands,
  renderPanel,
  renderFiles,
  COMMANDS,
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
  assert.deepEqual(panelRequest("todo"), { t: "slash", command: "todo", args: "list" });
  assert.deepEqual(panelRequest("agents"), { t: "slash", command: "agents", args: "--json" });
  assert.deepEqual(panelRequest("models"), { t: "slash", command: "model", args: "--json" });
  assert.deepEqual(panelRequest("tools"), { t: "slash", command: "tools", args: "--json" });
  assert.deepEqual(panelRequest("skills"), { t: "slash", command: "skills", args: "--json" });
  assert.deepEqual(panelRequest("plugins"), { t: "slash", command: "plugins", args: "--json" });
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

test("the files panel fetches the file list on open", () => {
  assert.deepEqual(panelRequest("files"), { t: "slash", command: "files", args: "" });
  assert.equal(openPanel("files").pending, true);
});

test("fuzzyPaths keeps rows whose letters appear in order", () => {
  const rows = ["README.md", "src/main.ts", "tests/test_main.py", "docs/readme.txt"];
  assert.deepEqual(fuzzyPaths(rows, ""), rows);
  assert.deepEqual(fuzzyPaths(rows, "rdme"), ["README.md", "docs/readme.txt"]);
  assert.deepEqual(fuzzyPaths(rows, "main"), ["src/main.ts", "tests/test_main.py"]);
  assert.deepEqual(fuzzyPaths(rows, "zzz"), []);
});

test("renderFiles marks the selection, shows the filter, and keeps its hint", () => {
  const panel = fillPanel(openPanel("files"), JSON.stringify(["a.ts", "b.ts", "c.ts"]));
  const lines = renderFiles(panel, { query: "b", index: 0 });
  const texts = lines.map((line) => line.text);
  assert.ok(texts[0].startsWith("Files (1)"), texts.join(" | "));
  assert.ok(texts.some((text) => text.startsWith("> b.ts")), texts.join(" | "));
  assert.ok(texts.some((text) => text.includes("filter: b")), texts.join(" | "));
  assert.ok(texts[texts.length - 1].includes("Enter insert"), "hint is last");
  assert.ok(!texts.some((text) => text.includes("a.ts")), "filtered out");
});

test("renderFiles shows not asked yet until the list lands", () => {
  const texts = renderFiles(openPanel("files"), { query: "", index: 0 }).map((line) => line.text);
  assert.ok(texts.some((text) => text.includes("not asked yet")));
});

test("the command palette lists the commands the engine answers", () => {
  const names = COMMANDS.map((command) => command.name);
  for (const expected of ["sessions", "knowledge", "verify", "usage", "doctor", "config", "untaint", "shell", "recall", "delete", "anchor"]) {
    assert.ok(names.includes(expected), `${expected} is in the palette`);
  }
  assert.ok(COMMANDS.every((command) => command.description !== ""), "every command says what it does");
  assert.equal(panelRequest("commands"), null, "the palette is static, no fetch");
});

test("fuzzyCommands filters on the name, not the description", () => {
  assert.deepEqual(fuzzyCommands("").length, COMMANDS.length);
  assert.deepEqual(fuzzyCommands("vr").map((c) => c.name), ["verify", "providers", "provider"]);
  assert.deepEqual(fuzzyCommands("doc").map((c) => c.name), ["doctor"]);
  // "list" appears in a description; it must not pull sessions in by itself
  assert.deepEqual(fuzzyCommands("list").map((c) => c.name), []);
});

test("renderCommands marks the selection and keeps its hint last", () => {
  const lines = renderCommands({ query: "re", index: 0 });
  const texts = lines.map((line) => line.text);
  assert.ok(texts[0].startsWith("Commands"), texts.join(" | "));
  assert.ok(texts.some((text) => text.startsWith("> /rename") || text.startsWith("> /replay")), texts.join(" | "));
  assert.ok(texts[texts.length - 1].includes("Enter insert"), texts.join(" | "));
  const empty = renderCommands({ query: "zzz", index: 0 }).map((line) => line.text);
  assert.ok(empty.some((text) => text.includes("(no matches)")));
});
