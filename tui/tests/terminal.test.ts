// Terminal probing against the real process (docs/03-platform.md).
//
// The test runner reaches this file through pipes, so the honest result
// here is tier plain -- the same shape CI and the sandbox produce. If this
// file is ever run attached to a real terminal, the tier assertions below
// stop applying; the gate never runs it that way.

import { test } from "node:test";
import assert from "node:assert/strict";

import { detectCaps } from "../src/platform.ts";
import { gatherProbes, openRawTerminal } from "../src/terminal.ts";

test("gathered probes classify this piped process as plain", () => {
  const probes = gatherProbes();
  assert.equal(probes.stdinTTY, false);
  assert.equal(probes.stdoutTTY, false);
  const caps = detectCaps(probes);
  assert.equal(caps.tier, "plain");
  assert.ok(caps.width > 0);
  assert.ok(caps.height > 0);
});

test("raw mode refuses quietly on a pipe instead of throwing", () => {
  const terminal = openRawTerminal();
  assert.equal(terminal, null);
});
