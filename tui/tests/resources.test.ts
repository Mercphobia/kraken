// readResources: the skill / plugin / prompt-template names the expanded
// startup help lists, read from the same folders the engine loads.

import { test } from "node:test";
import assert from "node:assert/strict";
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

import { readResources } from "../src/resources.ts";

test("readResources lists skills, plugins and prompt templates, ignoring strays", () => {
  const home = mkdtempSync(join(tmpdir(), "kraken-res-"));
  mkdirSync(join(home, "skills", "demo"), { recursive: true });
  writeFileSync(join(home, "skills", "demo", "SKILL.md"), "---\nname: demo\n---\n");
  mkdirSync(join(home, "skills", "empty"), { recursive: true });
  mkdirSync(join(home, "plugins", "hook"), { recursive: true });
  writeFileSync(join(home, "plugins", "hook", "plugin.json"), "{}");
  mkdirSync(join(home, "plugins", "stray"), { recursive: true });
  const cwd = mkdtempSync(join(tmpdir(), "kraken-cwd-"));
  mkdirSync(join(cwd, ".kraken", "commands"), { recursive: true });
  writeFileSync(join(cwd, ".kraken", "commands", "review.md"), "review the diff");
  writeFileSync(join(cwd, ".kraken", "commands", "notes.txt"), "not a prompt");
  const res = readResources(home, cwd);
  assert.deepEqual(res.skills, ["demo"]);
  assert.deepEqual(res.plugins, ["hook"]);
  assert.deepEqual(res.prompts, ["review"]);
});

test("wanting resources in a folder that does not exist is an empty list", () => {
  const res = readResources(join(tmpdir(), "no-such-home-xyz"), join(tmpdir(), "no-such-cwd-xyz"));
  assert.deepEqual(res, { skills: [], plugins: [], prompts: [] });
});
