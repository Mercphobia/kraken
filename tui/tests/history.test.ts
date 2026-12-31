// Input history on disk: path choice, parse guard and serialisation bounds.

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  HISTORY_LIMIT,
  historyPath,
  parseHistory,
  serializeHistory,
} from "../src/history.ts";

test("historyPath prefers KRAKEN_HOME and falls back to the config home", () => {
  assert.equal(historyPath("/custom", "/home/u"), "/custom/tui-history.json");
  assert.equal(historyPath("", "/home/u"), "/home/u/.config/kraken/tui-history.json");
  assert.equal(historyPath(undefined, "/home/u"), "/home/u/.config/kraken/tui-history.json");
});

test("parseHistory refuses anything that is not a list of strings", () => {
  assert.deepEqual(parseHistory("not json"), []);
  assert.deepEqual(parseHistory('{"a": 1}'), []);
  assert.deepEqual(parseHistory('["ok", 3, null, "also"]'), ["ok", "also"]);
});

test("history keeps the newest entries up to the limit", () => {
  const many = Array.from({ length: HISTORY_LIMIT + 20 }, (_, i) => `line ${i}`);
  const kept = parseHistory(serializeHistory(many));
  assert.equal(kept.length, HISTORY_LIMIT);
  assert.equal(kept[kept.length - 1], `line ${HISTORY_LIMIT + 19}`);
  assert.equal(kept[0], "line 20");
});
