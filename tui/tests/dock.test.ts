// Approval dock (docs/08-tui.md): collapsed diff, Tab expands, and when
// space runs out the diff content is cut -- never the hint, because an
// expanded dock whose collapse hint scrolled away has no way back.
//
// The pin verdict has three states: a hash can match, differ, or be
// absent, and showing "matches" for an absent hash is the exact lie the
// hint rules call out.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  dockFromRequest,
  renderDock,
  truncateDockLines,
  pinVerdict,
  verdictHint,
} from "../src/dock.ts";

const request = { t: "approval.request" as const, call_id: "c1", summary: "edit identity", reason: "risk high" };
const diff20 = Array.from({ length: 20 }, (_, i) => `line ${i + 1}`);

test("collapsed dock shows 12 diff lines, a hidden count, and the hint last", () => {
  const dock = dockFromRequest(request, diff20);
  const lines = renderDock(dock);
  const texts = lines.map((line) => line.text);
  assert.ok(texts[0].includes("edit identity"));
  assert.equal(texts.filter((text) => text.startsWith("line ")).length, 12);
  assert.ok(texts.some((text) => text.includes("... 8 lines hidden")), texts.join(" | "));
  assert.ok(texts[texts.length - 1].includes("Tab full diff"), "hint must be last");
  assert.ok(texts[texts.length - 1].includes("Alt+Y"));
});

test("expanded dock shows the whole diff and the collapse hint", () => {
  const dock = { ...dockFromRequest(request, diff20), expanded: true };
  const texts = renderDock(dock).map((line) => line.text);
  assert.equal(texts.filter((text) => text.startsWith("line ")).length, 20);
  assert.ok(!texts.some((text) => text.includes("lines hidden")));
  assert.ok(texts[texts.length - 1].includes("Tab collapse"));
});

test("the dock lists the four choices under the diff and before the hint", () => {
  const dock = dockFromRequest(request, diff20);
  const texts = renderDock(dock).map((line) => line.text);
  const chooser = texts.find((text) => text.includes("[once]"));
  assert.ok(chooser !== undefined, texts.join(" | "));
  assert.ok(chooser.includes("session") && chooser.includes("always") && chooser.includes("deny"));
  assert.ok(texts.indexOf(chooser) < texts.length - 1, "hint stays last");
  const moved = renderDock({ ...dock, choice: 2 }).map((line) => line.text);
  assert.ok(moved.some((text) => text.includes("[always]")), moved.join(" | "));
});

test("a fresh dock never inherits the previous expanded choice", () => {
  const dock = dockFromRequest(request, diff20);
  assert.equal(dock.expanded, false);
});

test("truncation cuts diff content and keeps the hint", () => {
  const dock = { ...dockFromRequest(request, diff20), expanded: true };
  const lines = renderDock(dock);
  const cut = truncateDockLines(lines, 6);
  assert.equal(cut.length, 6);
  assert.ok(cut[cut.length - 1].text.includes("Tab collapse"), "hint survives truncation");
  assert.ok(cut[0].text.includes("edit identity"), "header survives truncation");
});

test("pin verdict has three states and three distinct hints", () => {
  assert.equal(pinVerdict("abc", "abc"), "match");
  assert.equal(pinVerdict("abc", "xyz"), "different");
  assert.equal(pinVerdict(null, "abc"), "unverifiable");
  assert.equal(pinVerdict("abc", null), "unverifiable");
  assert.equal(pinVerdict("", ""), "unverifiable");
  const hints = new Set([verdictHint("match"), verdictHint("different"), verdictHint("unverifiable")]);
  assert.equal(hints.size, 3);
  assert.ok(verdictHint("match").includes("matches pin"));
  assert.ok(verdictHint("different").includes("DIFFERS"));
});

test("the dock header shows the seconds left when the engine named a timeout", () => {
  const lines = renderDock({ ...dockFromRequest(request, []), remainingS: 42 });
  assert.equal(lines[0].text, "approval: edit identity (risk high) [42s]");
  const noCountdown = renderDock(dockFromRequest(request, []));
  assert.equal(noCountdown[0].text, "approval: edit identity (risk high)");
});
