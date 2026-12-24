// End to end through a pipe (docs/11-milestones.md, M4): the client binary
// runs with no TTY, an answer comes back, a journal is written, and the
// output contains no escape sequences.
//
// Two engines: a wire-faithful fake that runs turns and journals them (the
// real stdio server does not run turns yet), and the real kraken binary,
// which must render its ready line and its honest provider error through
// the same client without a single escape byte.

import { test } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

const here = fileURLToPath(new URL(".", import.meta.url));
const repoRoot = fileURLToPath(new URL("../../", import.meta.url));
const clientPath = join(here, "../src/main.ts");
const fakeEnginePath = join(here, "fake-engine.ts");

function runClient(
  engineArgv: string[],
  input: string,
  env: Record<string, string>,
): Promise<{ code: number | null; stdout: string }> {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, [clientPath, "--", ...engineArgv], {
      env: { ...process.env, ...env },
      stdio: ["pipe", "pipe", "pipe"],
    });
    let stdout = "";
    child.stdout.on("data", (chunk) => (stdout += chunk.toString()));
    child.on("error", reject);
    child.on("close", (code) => resolve({ code, stdout }));
    child.stdin.end(input);
  });
}

test("pipe e2e: answer and journal, no escape sequences", { timeout: 30000 }, async () => {
  const dir = mkdtempSync(join(tmpdir(), "kraken-tui-e2e-"));
  const journal = join(dir, "journal.jsonl");
  const { code, stdout } = await runClient(
    [process.execPath, fakeEnginePath],
    "hello kraken\n",
    { FAKE_JOURNAL: journal },
  );
  assert.equal(code, 0);
  assert.ok(stdout.includes("echo: hello kraken"), stdout);
  assert.ok(!stdout.includes("\x1b"), "plain output must not contain escapes");
  const records = readFileSync(journal, "utf8").trim().split("\n").map((l) => JSON.parse(l));
  assert.equal(records.length, 1);
  assert.equal(records[0].prompt, "hello kraken");
  assert.equal(records[0].answer, "echo: hello kraken");
});

test("pipe e2e against the real engine binary", { timeout: 60000 }, async () => {
  const venvPython = join(repoRoot, "../.venv_test/bin/python");
  const python = existsSync(venvPython) ? venvPython : "python3";
  const home = mkdtempSync(join(tmpdir(), "kraken-tui-home-"));
  const { code, stdout } = await runClient(
    [python, "-m", "kraken.cli", "--home", home, "--stdio", "e2e"],
    "hello\n",
    { KRAKEN_HOME: home, PYTHONPATH: repoRoot },
  );
  assert.equal(code, 0);
  assert.ok(stdout.includes("kraken v0.1.0"), stdout);
  assert.ok(stdout.includes("session e2e"), stdout);
  // The stdio server now runs real turns when a provider is configured; this
  // home has only the session, so its honest "not configured" error is the
  // expected rendering through the same client.
  assert.ok(stdout.includes("no provider configured for the stdio server"), stdout);
  assert.ok(!stdout.includes("\x1b"), "plain output must not contain escapes");
});

test("a missing engine exits 127 instead of crashing the client", { timeout: 30000 }, async () => {
  const { code } = await runClient(["/nonexistent/kraken-engine"], "hello\n", {});
  assert.equal(code, 127);
});

test("the client returns the engine's exit code", { timeout: 30000 }, async () => {
  const { code } = await runClient(
    [process.execPath, "-e", "process.exit(3)"],
    "hello\n",
    {},
  );
  assert.equal(code, 3);
});
