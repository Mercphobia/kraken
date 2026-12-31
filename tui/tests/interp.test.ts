// Inline shell interpolation (`{!cmd}`): pure expansion over an injected
// runner, so no shell is needed to test it.

import { test } from "node:test";
import assert from "node:assert/strict";

import { hasInterpolation, interpolateShell } from "../src/interp.ts";

test("hasInterpolation only matches a non-empty {!cmd} block", () => {
  assert.equal(hasInterpolation("plain text"), false);
  assert.equal(hasInterpolation("{!}"), false);
  assert.equal(hasInterpolation("{!git rev-parse --abbrev-ref HEAD}"), true);
});

test("interpolateShell replaces each block with the command's output", () => {
  const seen: string[] = [];
  const run = (command: string) => {
    seen.push(command);
    return command === "pwd" ? "/tmp\n" : "main\n";
  };
  const out = interpolateShell("cwd {!pwd} branch {! git branch }", run);
  assert.equal(out, "cwd /tmp branch main");
  assert.deepEqual(seen, ["pwd", "git branch"]);
});

test("a trailing newline is dropped but embedded newlines are kept", () => {
  const out = interpolateShell("[{!x}]", () => "a\nb\n");
  assert.equal(out, "[a\nb]");
});

test("text without a block is returned unchanged", () => {
  const out = interpolateShell("no shell here", () => {
    throw new Error("should not run");
  });
  assert.equal(out, "no shell here");
});
