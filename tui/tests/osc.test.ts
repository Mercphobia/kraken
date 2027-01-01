// OSC 133 zone markers (osc.ts): pi's prompt / output markers for terminals
// with shell integration.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  OSC133_ZONE_END,
  OSC133_ZONE_FINAL,
  OSC133_ZONE_START,
  zoneEnd,
  zoneStart,
} from "../src/osc.ts";

test("zone markers use the OSC 133 A, B and C commands pi emits", () => {
  assert.equal(OSC133_ZONE_START, "\x1b]133;A\x07");
  assert.equal(OSC133_ZONE_END, "\x1b]133;B\x07");
  assert.equal(OSC133_ZONE_FINAL, "\x1b]133;C\x07");
  assert.equal(zoneStart(), OSC133_ZONE_START);
  assert.equal(zoneEnd(), `${OSC133_ZONE_END}${OSC133_ZONE_FINAL}`);
});
