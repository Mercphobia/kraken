// Message rendering (docs/04-wire.md events -> transcript lines).
//
// The reducer is pure: events in, transcript out. Streaming deltas
// accumulate without producing lines until the turn ends, because a
// half-finished answer is not yet a line of history.

import { test } from "node:test";
import assert from "node:assert/strict";

import { createTranscript, applyEvent, TOOL_RESULT_LINES } from "../src/message.ts";
import { UNICODE_GLYPHS } from "../src/glyphs.ts";

test("a full turn renders ready, prompt, then the streamed answer", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "ready", version: "0.1.0", model: "echo", session: "s1" });
  assert.equal(t.lines[0].role, "title");
  assert.equal(t.lines[0].text, "* Kraken | echo");
  assert.ok(t.lines.some((line) => line.text.includes("kraken v0.1.0")), "version is listed");
  const afterReady = t.lines.length;
  t = applyEvent(t, { t: "turn.start", turn: "t1", prompt: "hello" });
  t = applyEvent(t, { t: "delta", turn: "t1", text: "Hello " });
  t = applyEvent(t, { t: "delta", turn: "t1", text: "world" });
  assert.equal(t.streaming, "Hello world");
  // a blank spacer row plus the prompt: nothing from the deltas yet
  assert.equal(t.lines.length, afterReady + 2);
  t = applyEvent(t, { t: "turn.end", turn: "t1", answer: "Hello world", ms: 12 });
  assert.equal(t.streaming, "");
  const tail = t.lines.slice(-2);
  assert.deepEqual(tail.map((line) => line.text), ["hello", "Hello world"]);
  assert.equal(tail[0].role, "userLine");
  assert.equal(tail[0].prefix, "> ");
  assert.equal(tail[1].role, "text");
  assert.equal(tail[1].prefix, "* ");
});

test("turn.end falls back to the answer when nothing streamed", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "turn.end", turn: "t1", answer: "direct", ms: 1 });
  assert.deepEqual(t.lines.map((line) => line.text), ["direct"]);
});

test("tool call and result lines carry name, summary, and outcome role", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "tool.call", call_id: "c1", name: "read", summary: "read a.txt", risk: "low" });
  t = applyEvent(t, { t: "tool.result", call_id: "c1", ok: true, text: "contents", ms: 3 });
  t = applyEvent(t, { t: "tool.result", call_id: "c2", ok: false, text: "denied", ms: 1 });
  assert.equal(t.lines[0].text, "read a.txt");
  assert.equal(t.lines[0].role, "tool");
  assert.equal(t.lines[0].prefix, "* ");
  assert.equal(t.lines[1].text, "contents");
  assert.equal(t.lines[1].role, "dim");
  assert.equal(t.lines[1].prefix, "  | ");
  assert.equal(t.lines[2].text, "3ms");
  assert.equal(t.lines[2].role, "dim");
  assert.equal(t.lines[2].prefix, "  | ");
  assert.equal(t.lines[3].text, "denied");
  assert.equal(t.lines[3].role, "toolError");
  assert.equal(t.lines[3].prefix, "  | ");
  assert.equal(t.lines[4].text, "1ms");
  assert.equal(t.lines[4].role, "dim");
});

test("a long tool result is clamped and the hidden lines are counted", () => {
  let t = createTranscript();
  const text = Array.from({ length: 20 }, (_, i) => `line ${i + 1}`).join("\n");
  t = applyEvent(t, { t: "tool.result", call_id: "c1", ok: true, text, ms: 5 });
  const content = t.lines.filter((line) => line.text.startsWith("line "));
  assert.equal(content.length, TOOL_RESULT_LINES);
  const marker = t.lines.at(-1)!;
  assert.equal(marker.text, "... 8 lines hidden | 5ms");
  assert.equal(marker.role, "dim");
  assert.equal(marker.prefix, "  | ");
});

test("a tool result with no text still shows its duration", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "tool.result", call_id: "c1", ok: true, text: "", ms: 7 });
  assert.deepEqual(t.lines.map((line) => line.text), ["7ms"]);
});

test("a markdown table renders as aligned columns under a rule", () => {
  const answer = [
    "| name | value |",
    "|------|-------|",
    "| a | 1 |",
    "| long | 22 |",
  ].join("\n");
  let t = createTranscript();
  t = applyEvent(t, { t: "turn.end", turn: "t1", answer, ms: 1 });
  assert.deepEqual(
    t.lines.map((line) => line.text),
    ["name | value", "------------", "a    | 1", "long | 22"],
  );
  assert.equal(t.lines[0].role, "section");
  assert.equal(t.lines[1].role, "dim");
  assert.equal(t.lines[2].role, "text");
});

test("pipe lines without a separator row stay plain text", () => {
  let t = createTranscript();
  t = applyEvent(t, {
    t: "turn.end",
    turn: "t1",
    answer: "| just | pipes |\n| not | a table |",
    ms: 1,
  });
  assert.equal(t.lines[0].text, "| just | pipes |");
  assert.equal(t.lines[0].role, "text");
});

test("reasoning deltas stream into a thinking block above the answer", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "turn.start", turn: "t1", prompt: "q" });
  t = applyEvent(t, { t: "delta", turn: "t1", text: "weigh ", channel: "reasoning" });
  t = applyEvent(t, { t: "delta", turn: "t1", text: "options", channel: "reasoning" });
  assert.equal(t.streaming, "", "reasoning is not the answer stream");
  t = applyEvent(t, { t: "delta", turn: "t1", text: "final" });
  assert.equal(t.streaming, "final");
  t = applyEvent(t, { t: "turn.end", turn: "t1", answer: "final", ms: 1 });
  const texts = t.lines.map((line) => line.text);
  const at = texts.indexOf("weigh options");
  assert.ok(at >= 0, texts.join("|"));
  assert.equal(t.lines[at].role, "dim");
  assert.equal(t.lines[at].prefix, "~ ");
  assert.ok(at < texts.indexOf("final"), "thinking sits above the answer");
});

test("a question.request logs the question and its choices", () => {
  const t = applyEvent(createTranscript(), {
    t: "question.request",
    id: "q1",
    question: "Which env?",
    choices: ["dev", "prod"],
  });
  const line = t.lines.find((entry) => entry.text.includes("Which env?"));
  assert.ok(line !== undefined, t.lines.map((entry) => entry.text).join("|"));
  assert.equal(line.role, "dim");
  assert.ok(line.text.includes("dev / prod"), line.text);
});

test("a cleared session.switched resets the transcript", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "turn.start", turn: "t1", prompt: "q" });
  t = applyEvent(t, { t: "turn.end", turn: "t1", answer: "old answer", ms: 1 });
  const cleared = applyEvent(t, {
    t: "session.switched",
    session: "s2",
    model: "m",
    cleared: true,
  });
  const texts = cleared.lines.map((line) => line.text);
  assert.ok(!texts.some((text) => text.includes("old answer")), texts.join("|"));
  assert.ok(texts.some((text) => text.includes("s2")), texts.join("|"));
});

test("session.switched names the new session on a dim line", () => {
  const t = applyEvent(createTranscript(), { t: "session.switched", session: "s2", model: "m" });
  const line = t.lines.find((entry) => entry.text.includes("s2"));
  assert.ok(line !== undefined, t.lines.map((entry) => entry.text).join("|"));
  assert.equal(line.role, "dim");
});

test("approval, error, budget, and slash results render as lines", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "approval.request", call_id: "c1", summary: "run shell", reason: "risk high" });
  t = applyEvent(t, { t: "error", where: "provider", message: "not configured", fatal: false });
  t = applyEvent(t, { t: "budget", kind: "turns", count: 3, limit: 10 });
  t = applyEvent(t, { t: "slash.result", ok: true, code: 0, stdout: "model: echo", stderr: "" });
  assert.deepEqual(
    t.lines.map((line) => line.text),
    [
      "approval needed: run shell (risk high)",
      "error (provider): not configured",
      "budget turns: 3/10",
      "model: echo",
    ],
  );
  assert.equal(t.lines[1].role, "error");
});

test("a dead stream's fragment does not leak into the next turn", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "turn.start", turn: "t1", prompt: "q1" });
  t = applyEvent(t, { t: "delta", turn: "t1", text: "half an ans" });
  t = applyEvent(t, { t: "error", where: "provider", message: "stream died", detail: "", fatal: false });
  t = applyEvent(t, { t: "turn.start", turn: "t2", prompt: "q2" });
  assert.equal(t.streaming, "");
  t = applyEvent(t, { t: "turn.end", turn: "t2", answer: "clean answer", ms: 1 });
  assert.deepEqual(t.lines.at(-1), { text: "clean answer", role: "text", prefix: "* " });
});

test("a fatal error keeps the detail that says how to fix it", () => {
  let t = createTranscript();
  t = applyEvent(t, {
    t: "error",
    where: "provider",
    message: "not configured",
    detail: "set KRAKEN_TEST_KEY",
    fatal: true,
  });
  assert.equal(t.lines[0].text, "error (provider): not configured [set KRAKEN_TEST_KEY]");
});

test("a cancelled turn drops the partial stream instead of recording it", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "turn.start", turn: "t1", prompt: "long question" });
  t = applyEvent(t, { t: "delta", turn: "t1", text: "half an ans" });
  t = applyEvent(t, { t: "turn.end", turn: "t1", answer: "", ms: 3, reason: "cancelled" });
  assert.equal(t.streaming, "");
  // Only the prompt line is history; the unfinished sentence is not.
  assert.deepEqual(
    t.lines.map((line) => line.text),
    ["long question"],
  );
});

test("a provider failure drops the partial stream too", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "turn.start", turn: "t1", prompt: "q" });
  t = applyEvent(t, { t: "delta", turn: "t1", text: "half" });
  t = applyEvent(t, { t: "turn.end", turn: "t1", answer: "", ms: 1, reason: "provider_error" });
  assert.equal(t.streaming, "");
  assert.deepEqual(
    t.lines.map((line) => line.text),
    ["q"],
  );
});

test("the startup block lists the session, model, and harness modes", () => {
  let t = createTranscript();
  t = applyEvent(t, {
    t: "ready",
    version: "0.1.0",
    model: "echo",
    session: "s1",
    approval: "auto",
    isolation: "none",
  });
  assert.deepEqual(
    t.lines.map((line) => line.text),
    [
      "* Kraken | echo",
      "kraken v0.1.0 | session s1",
      "approval: auto | isolation: none",
      "/ commands | @ files | ! shell",
      "ctrl+p keys | esc cancels",
    ],
  );
  assert.equal(t.lines[0].role, "title");
  assert.equal(t.lines[1].align, "center");
});

test("a summary that already names the tool is not prefixed twice", () => {
  let t = createTranscript();
  t = applyEvent(t, {
    t: "tool.call",
    call_id: "c1",
    name: "shell",
    summary: 'shell: {"cmd": "ls"}',
    risk: "exec",
  });
  assert.equal(t.lines[0].text, 'shell: {"cmd": "ls"}');
});

test("the welcome block opens with the mascot and shows the model", () => {
  let t = createTranscript();
  t = applyEvent(
    t,
    { t: "ready", version: "0.1.0", model: "echo", session: "s1", approval: "auto", isolation: "none" },
    UNICODE_GLYPHS,
  );
  assert.equal(t.lines[0].text, "");
  assert.deepEqual(t.lines.slice(1, 7).map((line) => line.role), [
    "mascot1",
    "mascot2",
    "mascot3",
    "mascot4",
    "mascot5",
    "mascot6",
  ]);
  assert.equal(t.lines[7].text, "");
  assert.equal(t.lines[8].role, "title");
  assert.equal(t.lines[8].text, "\u273b Kraken \u00b7 echo");
  assert.ok(t.lines[9].text.includes("kraken v0.1.0"));
  assert.ok(t.lines[10].text.includes("approval:"));
  assert.ok(t.lines[11].text.includes("/ commands"));
  assert.equal(t.lines[13].role, "border");
});

test("a ```diff block colours additions, deletions and hunks by role", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "turn.start", turn: "t1", prompt: "q" });
  t = applyEvent(t, {
    t: "turn.end",
    turn: "t1",
    answer: "```diff\n@@ -1 +1 @@\n-old\n+new\n same\n```",
    ms: 1,
  });
  const at = (text: string) => t.lines.find((line) => line.text === text);
  assert.equal(at("@@ -1 +1 @@")?.role, "accent");
  assert.equal(at("-old")?.role, "error");
  assert.equal(at("+new")?.role, "ok");
  assert.equal(at(" same")?.role, "text");
  assert.equal(at("-old")?.code, undefined);
});

test("a block quote reads dim with the > marker dropped", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "turn.start", turn: "t1", prompt: "q" });
  t = applyEvent(t, { t: "turn.end", turn: "t1", answer: "> quoted line", ms: 1 });
  const quoted = t.lines.find((line) => line.text === "quoted line");
  assert.ok(quoted !== undefined, t.lines.map((line) => line.text).join("|"));
  assert.equal(quoted.role, "dim");
});

test("fenced code blocks carry their language for syntax highlighting", () => {
  let t = createTranscript();
  t = applyEvent(t, {
    t: "turn.end",
    turn: "t1",
    answer: "intro\n```python\ndef run():\n    return 1\n```\n# Heading\noutro",
    ms: 2,
  });
  const code = t.lines.filter((line) => line.code === "python");
  assert.deepEqual(code.map((line) => line.text), ["def run():", "    return 1"]);
  assert.ok(t.lines.some((line) => line.role === "section" && line.text === "# Heading"));
  assert.equal(t.lines.find((line) => line.text === "intro")?.role, "text");
});

test("a fenced block without a language defaults to text", () => {
  let t = createTranscript();
  t = applyEvent(t, { t: "turn.end", turn: "t1", answer: "```\nraw\n```", ms: 1 });
  assert.equal(t.lines.find((line) => line.text === "raw")?.code, "text");
});
