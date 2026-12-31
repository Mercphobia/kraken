// Frame composition with panels and dock (docs/08-tui.md): an open panel
// replaces the transcript area; the dock sits directly above the input
// row and shrinks the transcript, and when the dock is too tall for the
// screen its diff content is cut -- never its hint.

import { test } from "node:test";
import assert from "node:assert/strict";

import { buildFrame } from "../src/frame.ts";
import { renderPanel, openPanel } from "../src/panels.ts";
import { dockFromRequest, renderDock } from "../src/dock.ts";
import type { Caps } from "../src/platform.ts";
import type { Line } from "../src/message.ts";

const caps: Caps = {
  tier: "tty",
  width: 30,
  height: 6,
  colors: 256,
  unicode: true,
  isTermux: false,
  isAndroid: false,
  clipboard: "none",
  opener: "none",
};

const transcript: Line[] = ["one", "two", "three", "four", "five"].map((text) => ({
  text,
  role: "text" as const,
}));

test("an open panel replaces the transcript area", () => {
  const frame = buildFrame(
    { lines: transcript, input: "", cursor: 0, overlayLines: renderPanel(openPanel("sessions")) },
    caps,
  );
  const rows = [0, 1, 2, 3, 4].map((y) => frame.line(y).trimEnd());
  assert.ok(rows.some((row) => row.includes("Sessions")), rows.join(" | "));
  assert.ok(rows.some((row) => row.includes("not asked yet")), rows.join(" | "));
  assert.ok(!rows.some((row) => row === "five"), "transcript is behind the panel");
});

test("the dock sits above the input and shrinks the transcript", () => {
  const dock = dockFromRequest(
    { t: "approval.request", call_id: "c1", summary: "edit identity", reason: "risk" },
    ["+ line a", "+ line b"],
  );
  const frame = buildFrame(
    { lines: transcript, input: "", cursor: 0, dockLines: renderDock(dock) },
    caps,
  );
  const rows = [0, 1, 2, 3, 4, 5].map((y) => frame.line(y).trimEnd());
  // height 6: rows 0-4 above input(5). Dock takes all 5 rows (header, 2
  // diff, the four-choice row, hint), so no transcript row survives.
  assert.ok(rows[0].includes("approval: edit identity"), rows.join(" | "));
  assert.ok(rows.some((row) => row.includes("[once]")), rows.join(" | "));
  assert.ok(rows[4].includes("Alt+Y"), rows.join(" | "));
  assert.equal(rows[5], ">");
});

test("an oversized dock is truncated with its hint intact", () => {
  const bigDiff = Array.from({ length: 30 }, (_, i) => `diff line ${i + 1}`);
  const dock = { ...dockFromRequest(
    { t: "approval.request", call_id: "c1", summary: "big change", reason: "risk" },
    bigDiff,
  ), expanded: true };
  const frame = buildFrame(
    { lines: transcript, input: "", cursor: 0, dockLines: renderDock(dock) },
    caps,
  );
  const rows = [0, 1, 2, 3, 4].map((y) => frame.line(y).trimEnd());
  assert.ok(rows[4].includes("Tab collapse"), `hint must survive: ${rows.join(" | ")}`);
  assert.ok(rows.some((row) => row.includes("approval: big change")));
});
