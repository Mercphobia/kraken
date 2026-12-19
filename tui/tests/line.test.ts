// One input line to one wire request (main.ts). `/` is a slash command,
// `!` is a shell command run by the engine's audited shell tool, anything
// else is a prompt.

import { test } from "node:test";
import assert from "node:assert/strict";

import { requestForLine } from "../src/main.ts";

test("!cmd becomes a shell slash request, never a local exec", () => {
  assert.deepEqual(requestForLine("!ls -la"), { t: "slash", command: "shell", args: "ls -la" });
  assert.equal(requestForLine("!"), null);
  assert.equal(requestForLine("   !   "), null);
});

test("/cmd is a slash command and text is a prompt, unchanged", () => {
  assert.deepEqual(requestForLine("/sessions --json"), {
    t: "slash",
    command: "sessions",
    args: "--json",
  });
  assert.deepEqual(requestForLine("hello @src/a.ts"), { t: "prompt", text: "hello @src/a.ts" });
  assert.equal(requestForLine("   "), null);
});
