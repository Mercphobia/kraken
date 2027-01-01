// UI state reducer (docs/08-tui.md, State): one pure function, no in-place
// mutation, and four rules the milestone pins down -- foreign events do
// not change state, events never touch the input draft, a reply fills
// only the panel that asked, and an opened panel pends until its answer.

import { test } from "node:test";
import assert from "node:assert/strict";

import { createUiState, reduce } from "../src/state/ui.ts";
import { applyKey } from "../src/editor.ts";

test("a foreign event returns the identical state and sends nothing", () => {
  const state = createUiState();
  const outcome = reduce(state, { t: "mystery.event", payload: 1 });
  assert.equal(outcome.state, state);
  assert.deepEqual(outcome.send, []);
});

test("wire events never touch the editor draft", () => {
  let state = createUiState();
  state = { ...state, editor: { ...state.editor, text: "draft in progress", cursor: 6 } };
  const before = state.editor;
  state = reduce(state, { t: "ready", version: "0.1.0", model: "echo", session: "s1" }).state;
  state = reduce(state, { t: "turn.start", turn: "t1", prompt: "hi" }).state;
  state = reduce(state, { t: "delta", turn: "t1", text: "answer" }).state;
  state = reduce(state, { t: "turn.end", turn: "t1", answer: "answer", ms: 1 }).state;
  assert.equal(state.editor, before);
  assert.equal(state.editor.text, "draft in progress");
});

test("opening a panel pends it and sends its fetch", () => {
  const outcome = reduce(createUiState(), { t: "ui.open-panel", panel: "sessions" });
  assert.equal(outcome.state.overlay, "sessions");
  assert.equal(outcome.state.panels.sessions.pending, true);
  assert.deepEqual(outcome.send, [{ t: "slash", command: "sessions", args: "--json" }]);
});

test("shift-tab cycles the approval mode and sends the slash", () => {
  let state = createUiState();
  state = reduce(state, { t: "ready", version: "0.1.0", model: "m", session: "s", approval: "ask" }).state;
  const outcome = reduce(state, { t: "ui.cycle-approval" });
  assert.equal(outcome.state.approval, "auto");
  assert.deepEqual(outcome.send, [{ t: "slash", command: "mode", args: "auto" }]);
  const wild = reduce(outcome.state, { t: "ui.cycle-approval" });
  assert.equal(wild.state.approval, "wild");
  const plan = reduce(wild.state, { t: "ui.cycle-approval" });
  assert.equal(plan.state.approval, "plan");
  const ask = reduce(plan.state, { t: "ui.cycle-approval" });
  assert.equal(ask.state.approval, "ask");
});

test("a reply fills only the panel that asked", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "sessions" }).state;
  const memoryBefore = state.panels.memory;
  const transcriptBefore = state.transcript;
  const outcome = reduce(state, {
    t: "slash.result",
    ok: true,
    code: 0,
    stdout: '["alpha"]',
    stderr: "",
  });
  state = outcome.state;
  assert.deepEqual(state.panels.sessions.rows, ["alpha"]);
  assert.equal(state.panels.sessions.pending, false);
  assert.equal(state.panels.memory, memoryBefore); // untouched, same object
  assert.equal(state.transcript, transcriptBefore); // the reply was not transcript output
});

test("a failed reply puts the asking panel into its error state", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "identity" }).state;
  state = reduce(state, {
    t: "slash.result",
    ok: false,
    code: 2,
    stdout: "",
    stderr: "unknown slash command 'identity'",
  }).state;
  assert.equal(state.panels.identity.pending, false);
  assert.ok(state.panels.identity.error?.includes("unknown slash command"));
});

test("a slash reply with no panel waiting goes to the transcript", () => {
  const outcome = reduce(createUiState(), {
    t: "slash.result",
    ok: true,
    code: 0,
    stdout: "model: echo",
    stderr: "",
  });
  assert.ok(outcome.state.transcript.lines.some((line) => line.text === "model: echo"));
});

test("the keys panel opens without a fetch", () => {
  const outcome = reduce(createUiState(), { t: "ui.open-panel", panel: "keys" });
  assert.deepEqual(outcome.send, []);
  assert.equal(outcome.state.panels.keys.pending, false);
});

test("approval opens the dock; deciding sends the verdict and closes it", () => {
  let state = reduce(createUiState(), {
    t: "approval.request",
    call_id: "c9",
    summary: "edit identity",
    reason: "risk high",
  }).state;
  assert.equal(state.dock?.callId, "c9");
  assert.equal(state.dock?.expanded, false);
  state = reduce(state, { t: "ui.dock-tab" }).state;
  assert.equal(state.dock?.expanded, true);
  const outcome = reduce(state, { t: "ui.dock-decide", approved: true });
  assert.deepEqual(outcome.send, [{ t: "approval", intent: "approve", call_id: "c9" }]);
  assert.equal(outcome.state.dock, null);
});

test("closing a panel keeps its data for the next open", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "keys" }).state;
  state = reduce(state, { t: "ui.close-panel" }).state;
  assert.equal(state.overlay, null);
  assert.ok(state.panels.keys.rows !== null);
});

test("replies fill the panels in the order they were asked", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "sessions" }).state;
  state = reduce(state, { t: "ui.open-panel", panel: "memory" }).state;
  // The second open must not abandon the first question.
  state = reduce(state, {
    t: "slash.result",
    ok: true,
    code: 0,
    stdout: '["session-A"]',
    stderr: "",
  }).state;
  assert.deepEqual(state.panels.sessions.rows, ["session-A"]);
  assert.equal(state.panels.memory.pending, true);
  assert.equal(state.panels.memory.rows, null);

  state = reduce(state, {
    t: "slash.result",
    ok: true,
    code: 0,
    stdout: '["claim-1"]',
    stderr: "",
  }).state;
  assert.deepEqual(state.panels.memory.rows, ["claim-1"]);
});

test("a taint event flips the status flag and prints the reason", () => {
  let state = createUiState();
  assert.equal(state.tainted, false);
  state = reduce(state, { t: "taint", on: true, tool: "fetch", call_id: "c3" }).state;
  assert.equal(state.tainted, true);
  const lines = state.transcript.lines.map((line) => line.text);
  assert.ok(lines.includes("taint: on via fetch"));
  state = reduce(state, { t: "taint", on: false, tool: "", call_id: "" }).state;
  assert.equal(state.tainted, false);
  assert.ok(state.transcript.lines.map((line) => line.text).includes("taint: off"));
});

test("ready carries the approval mode and isolation into the status state", () => {
  const state = reduce(createUiState(), {
    t: "ready",
    version: "0.1.0",
    model: "m",
    session: "s1",
    approval: "auto",
    isolation: "none",
  }).state;
  assert.equal(state.approval, "auto");
  assert.equal(state.isolation, "none");
  assert.equal(state.tokensLeft, null);
  assert.equal(state.session, "s1");
  assert.equal(state.model, "m");
});

test("a token budget event sets what is left; other ceilings leave it alone", () => {
  let state = reduce(createUiState(), {
    t: "budget",
    kind: "tokens",
    count: 120,
    limit: 1000,
    remaining: 880,
  }).state;
  assert.equal(state.tokensLeft, 880);
  state = reduce(state, { t: "budget", kind: "tool_calls", count: 3, limit: 3, remaining: 0 }).state;
  assert.equal(state.tokensLeft, 880);
});

test("busy is true between turn.start and turn.end", () => {
  let state = createUiState();
  assert.equal(state.busy, false);
  state = reduce(state, { t: "turn.start", turn: "t1", prompt: "hi" }).state;
  assert.equal(state.busy, true);
  state = reduce(state, { t: "turn.end", turn: "t1", answer: "yo", ms: 1 }).state;
  assert.equal(state.busy, false);
});

test("busySince follows the clock across a turn", () => {
  let state = createUiState();
  state = reduce(state, { t: "ui.tick", now: 1_000 }).state;
  state = reduce(state, { t: "turn.start", turn: "t1", prompt: "hi" }).state;
  assert.equal(state.busySince, 1_000);
  state = reduce(state, { t: "ui.tick", now: 4_000 }).state;
  assert.equal(state.busySince, 1_000);
  state = reduce(state, { t: "turn.end", turn: "t1", answer: "yo", ms: 1 }).state;
  assert.equal(state.busySince, null);
});

test("a turn started before the clock arms its start on the first tick", () => {
  let state = createUiState();
  state = reduce(state, { t: "turn.start", turn: "t1", prompt: "hi" }).state;
  assert.equal(state.busySince, null);
  state = reduce(state, { t: "ui.tick", now: 2_000 }).state;
  assert.equal(state.busySince, 2_000);
});

test("a prompt submitted while a turn runs is receipted as queued", () => {
  let state = createUiState();
  state = reduce(state, { t: "turn.start", turn: "t1", prompt: "first" }).state;
  state = reduce(state, { t: "ui.queued", text: "second question\nwith a second line" }).state;
  const last = state.transcript.lines.at(-1)!;
  assert.equal(last.text, "queued: second question");
  assert.equal(last.role, "dim");
});

test("@ opens the files picker pending, and its reply fills the list", () => {
  let outcome = reduce(createUiState(), { t: "ui.open-panel", panel: "files" });
  assert.equal(outcome.state.overlay, "files");
  assert.deepEqual(outcome.state.files, { query: "", index: 0 });
  assert.deepEqual(outcome.send, [{ t: "slash", command: "files", args: "" }]);
  const state = reduce(outcome.state, {
    t: "slash.result",
    ok: true,
    code: 0,
    stdout: JSON.stringify(["src/a.ts", "src/b.ts"]),
    stderr: "",
  }).state;
  assert.deepEqual(state.panels.files.rows, ["src/a.ts", "src/b.ts"]);
});

test("typing in the picker filters, arrows move, Enter inserts the path", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "files" }).state;
  state = reduce(state, {
    t: "slash.result",
    ok: true,
    code: 0,
    stdout: JSON.stringify(["src/a.ts", "src/b.ts"]),
    stderr: "",
  }).state;
  // The draft holds the "@" the user typed.
  state = { ...state, editor: applyKey(state.editor, "@").state };
  state = reduce(state, { t: "ui.files-key", raw: "b" }).state;
  assert.equal(state.files?.query, "b");
  state = reduce(state, { t: "ui.files-key", raw: "\r" }).state;
  assert.equal(state.overlay, null);
  assert.equal(state.files, null);
  assert.equal(state.editor.text, "@src/b.ts ");
});

test("backspace edits the filter and escape closes without inserting", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "files" }).state;
  state = reduce(state, { t: "slash.result", ok: true, code: 0, stdout: '["x.ts"]', stderr: "" }).state;
  state = reduce(state, { t: "ui.files-key", raw: "x" }).state;
  state = reduce(state, { t: "ui.files-key", raw: "y" }).state;
  state = reduce(state, { t: "ui.files-key", raw: "\x7f" }).state;
  assert.equal(state.files?.query, "x");
  state = reduce(state, { t: "ui.close-panel" }).state;
  assert.equal(state.files, null);
  assert.equal(state.overlay, null);
});

test("/ opens the command palette; picking a command fills the draft after the /", () => {
  let outcome = reduce(createUiState(), { t: "ui.open-panel", panel: "commands" });
  assert.equal(outcome.state.overlay, "commands");
  assert.deepEqual(outcome.state.commands, { query: "", index: 0 });
  assert.deepEqual(outcome.send, [], "the palette is static");
  let state = { ...outcome.state, editor: applyKey(outcome.state.editor, "/").state };
  state = reduce(state, { t: "ui.commands-key", raw: "v" }).state;
  state = reduce(state, { t: "ui.commands-key", raw: "e" }).state;
  assert.equal(state.editor.text, "/ve");
  assert.equal(state.commands?.query, "ve");
  state = reduce(state, { t: "ui.commands-key", raw: "\r" }).state;
  assert.equal(state.overlay, null);
  assert.equal(state.commands, null);
  assert.equal(state.editor.text, "/verify ");
});

test("typing a slash command fills the editor and space hands over to args", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "commands" }).state;
  state = { ...state, editor: applyKey(state.editor, "/").state };
  for (const ch of "find") {
    state = reduce(state, { t: "ui.commands-key", raw: ch }).state;
  }
  assert.equal(state.editor.text, "/find");
  assert.equal(state.commands?.query, "find");
  state = reduce(state, { t: "ui.commands-key", raw: " " }).state;
  assert.equal(state.overlay, null);
  assert.equal(state.commands, null);
  assert.equal(state.editor.text, "/find ");
  const typed = applyKey(state.editor, "x").state;
  assert.equal(typed.text, "/find x");
});

test("Enter on an exact typed command sends it immediately", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "commands" }).state;
  state = { ...state, editor: applyKey(state.editor, "/").state };
  for (const ch of "find") {
    state = reduce(state, { t: "ui.commands-key", raw: ch }).state;
  }
  const outcome = reduce(state, { t: "ui.commands-key", raw: "\r" });
  assert.deepEqual(outcome.send, [{ t: "slash", command: "find", args: "" }]);
  assert.equal(outcome.state.overlay, null);
  assert.equal(outcome.state.editor.text, "");
});

test("the dock moves between four choices and picks one with its intent", () => {
  let state = reduce(createUiState(), {
    t: "approval.request",
    call_id: "c1",
    summary: "write x",
    reason: "risk high",
  }).state;
  assert.equal(state.dock?.choice, 0);
  state = reduce(state, { t: "ui.dock-move", delta: 1 }).state;
  assert.equal(state.dock?.choice, 1);
  state = reduce(state, { t: "ui.dock-move", delta: -2 }).state;
  assert.equal(state.dock?.choice, 3);
  const outcome = reduce(state, { t: "ui.dock-pick", intent: "session" });
  assert.equal(outcome.state.dock, null);
  assert.deepEqual(outcome.send, [
    { t: "approval", intent: "session", call_id: "c1" },
  ]);
});

test("a question.request opens the question bar and the answer sends it back", () => {
  let state = reduce(createUiState(), {
    t: "question.request",
    id: "q1",
    question: "Which env?",
    choices: ["dev", "prod"],
    secret: false,
  }).state;
  assert.deepEqual(state.question, {
    id: "q1",
    question: "Which env?",
    choices: ["dev", "prod"],
    secret: false,
  });
  const outcome = reduce(state, { t: "ui.question-answer", text: "prod" });
  assert.equal(outcome.state.question, null);
  assert.deepEqual(outcome.send, [{ t: "question", id: "q1", answer: "prod" }]);
  const empty = reduce(createUiState(), { t: "ui.question-answer", text: "x" });
  assert.deepEqual(empty.send, [], "no question open means nothing is sent");
});

test("ui.scroll moves the view back and clamps at the tail", () => {
  let state = reduce(createUiState(), { t: "ui.scroll", delta: -1 }).state;
  assert.equal(state.scroll, 8);
  state = reduce(state, { t: "ui.scroll", delta: -1 }).state;
  assert.equal(state.scroll, 16);
  state = reduce(state, { t: "ui.scroll", delta: 1 }).state;
  assert.equal(state.scroll, 8);
  state = reduce(state, { t: "ui.scroll", delta: 5 }).state;
  assert.equal(state.scroll, 0);
  const same = reduce(state, { t: "ui.scroll", delta: 1 });
  assert.equal(same.state, state, "scrolling past the tail is a no-op");
});

test("session.switched updates the header session without a second ready block", () => {
  const state = reduce(createUiState(), { t: "session.switched", session: "s9", model: "m2" }).state;
  assert.equal(state.session, "s9");
  assert.equal(state.model, "m2");
});

test("picking /model in the palette opens the model picker instead of a draft", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "commands" }).state;
  state = { ...state, editor: applyKey(state.editor, "/").state };
  for (const ch of "model") {
    state = reduce(state, { t: "ui.commands-key", raw: ch }).state;
  }
  const outcome = reduce(state, { t: "ui.commands-key", raw: "\r" });
  assert.equal(outcome.state.overlay, "models");
  assert.equal(outcome.state.commands, null);
  assert.equal(outcome.state.editor.text, "");
  assert.deepEqual(outcome.state.models, { query: "", index: 0 });
  assert.deepEqual(outcome.send, [{ t: "slash", command: "model", args: "--json" }]);
});

test("the model picker filters, moves, and switches on Enter", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "models" }).state;
  state = reduce(state, {
    t: "slash.result",
    ok: true,
    code: 0,
    stdout: '["current-model","other-model","third-model"]',
    stderr: "",
  }).state;
  state = reduce(state, { t: "ui.models-key", raw: "\x1b[B" }).state;
  state = reduce(state, { t: "ui.models-key", raw: "\x1b[B" }).state;
  assert.deepEqual(state.models, { query: "", index: 2 });
  const outcome = reduce(state, { t: "ui.models-key", raw: "\r" });
  assert.equal(outcome.state.overlay, null);
  assert.equal(outcome.state.models, null);
  assert.equal(outcome.state.editor.text, "");
  assert.deepEqual(outcome.send, [{ t: "slash", command: "model", args: "third-model" }]);
});

test("typing in the model picker filters the rows", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "models" }).state;
  state = reduce(state, {
    t: "slash.result",
    ok: true,
    code: 0,
    stdout: '["current-model","other-model"]',
    stderr: "",
  }).state;
  for (const ch of "oth") {
    state = reduce(state, { t: "ui.models-key", raw: ch }).state;
  }
  assert.equal(state.models?.query, "oth");
  const outcome = reduce(state, { t: "ui.models-key", raw: "\r" });
  assert.deepEqual(outcome.send, [{ t: "slash", command: "model", args: "other-model" }]);
});

test("backspace on an empty palette filter closes it and removes the slash", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "commands" }).state;
  state = { ...state, editor: applyKey(state.editor, "/").state };
  state = reduce(state, { t: "ui.commands-key", raw: "\x7f" }).state;
  assert.equal(state.overlay, null);
  assert.equal(state.commands, null);
  assert.equal(state.editor.text, "");
});

test("the palette survives a backspace and Escape closes it without touching the draft", () => {
  let state = reduce(createUiState(), { t: "ui.open-panel", panel: "commands" }).state;
  state = { ...state, editor: applyKey(state.editor, "/").state };
  state = reduce(state, { t: "ui.commands-key", raw: "u" }).state;
  state = reduce(state, { t: "ui.commands-key", raw: "s" }).state;
  state = reduce(state, { t: "ui.commands-key", raw: "\x7f" }).state;
  assert.equal(state.commands?.query, "u");
  assert.equal(state.editor.text, "/u");
  state = reduce(state, { t: "ui.close-panel" }).state;
  assert.equal(state.commands, null);
  assert.equal(state.editor.text, "/u");
});

test("an approval with a diff fills the dock with the engine's lines", () => {
  const state = reduce(createUiState(), {
    t: "approval.request",
    call_id: "c1",
    summary: "write x",
    reason: "outside_workspace",
    path: "x.txt",
    diff: ["--- a/x.txt", "+++ b/x.txt", "@@ -0,0 +1 @@", "+hi"],
  }).state;
  assert.deepEqual(state.dock?.diff, ["--- a/x.txt", "+++ b/x.txt", "@@ -0,0 +1 @@", "+hi"]);
});

test("an approval without a diff leaves the dock with no lines", () => {
  const state = reduce(createUiState(), {
    t: "approval.request",
    call_id: "c1",
    summary: "shell: ls",
    reason: "irreversible",
  }).state;
  assert.deepEqual(state.dock?.diff, []);
});

test("the approval dock counts down and closes itself with a line at zero", () => {
  let state = reduce(createUiState(), { t: "ui.tick", now: 1000 }).state;
  state = reduce(state, {
    t: "approval.request",
    call_id: "c1",
    summary: "write x",
    reason: "outside_workspace",
    timeout_s: 5,
  }).state;
  assert.equal(state.dock?.remainingS, 5);
  state = reduce(state, { t: "ui.tick", now: 4000 }).state;
  assert.equal(state.dock?.remainingS, 2);
  assert.equal(state.dock?.callId, "c1");
  const expired = reduce(state, { t: "ui.tick", now: 7000 }).state;
  assert.equal(expired.dock, null);
  assert.ok(
    expired.transcript.lines.some((line) => line.text.includes("approval timed out")),
    "the transcript says what happened to the question",
  );
});

test("an approval without a timeout keeps the dock open across ticks", () => {
  let state = reduce(createUiState(), { t: "ui.tick", now: 1000 }).state;
  state = reduce(state, {
    t: "approval.request",
    call_id: "c1",
    summary: "shell: ls",
    reason: "irreversible",
  }).state;
  state = reduce(state, { t: "ui.tick", now: 999_999 }).state;
  assert.equal(state.dock?.callId, "c1");
  assert.equal(state.dock?.remainingS, null);
});

test("a panel whose slash is never answered fails with a notice and stops pending", () => {
  let state = reduce(createUiState(), { t: "ui.tick", now: 1000 }).state;
  state = reduce(state, { t: "ui.open-panel", panel: "sessions" }).state;
  assert.deepEqual(state.pendingPanels, ["sessions"]);
  state = reduce(state, { t: "ui.tick", now: 12_000 }).state;
  assert.deepEqual(state.pendingPanels, []);
  assert.ok(state.panels.sessions.error?.includes("no answer in 10s"), String(state.panels.sessions.error));
  assert.equal(state.overlay, "sessions", "the panel stays open to show the error");
});

test("a reply before the deadline clears it, so a later tick is quiet", () => {
  let state = reduce(createUiState(), { t: "ui.tick", now: 1000 }).state;
  state = reduce(state, { t: "ui.open-panel", panel: "sessions" }).state;
  state = reduce(state, { t: "slash.result", ok: true, code: 0, stdout: '["s1"]', stderr: "" }).state;
  assert.deepEqual(state.panelDeadlines, {});
  state = reduce(state, { t: "ui.tick", now: 99_000 }).state;
  assert.equal(state.panels.sessions.error, null);
});
test("ui.toggle-expand folds and unfolds tool output and thinking", () => {
  const first = reduce(createUiState(), { t: "ui.toggle-expand" });
  assert.equal(first.state.expanded, true);
  const second = reduce(first.state, { t: "ui.toggle-expand" });
  assert.equal(second.state.expanded, false);
});

test("/image attaches up to four distinct paths and clearing empties them", () => {
  let state = createUiState();
  for (const path of ["a.png", "b.png", "a.png", "c.png", "d.png", "e.png"]) {
    state = reduce(state, { t: "ui.attach", path }).state;
  }
  assert.deepEqual(state.attachments, ["a.png", "b.png", "c.png", "d.png"]);
  const cleared = reduce(state, { t: "ui.attachments-cleared" });
  assert.deepEqual(cleared.state.attachments, []);
});

test("a settings event updates the thinking level drawn in the footer", () => {
  const state = reduce(createUiState(), { t: "settings", thinking: "high" }).state;
  assert.equal(state.thinking, "high");
});

test("a ui.note appends a dim line to the transcript", () => {
  const state = reduce(createUiState(), { t: "ui.note", text: "[image] shot.png" }).state;
  const line = state.transcript.lines.find((entry) => entry.text.includes("shot.png"));
  assert.ok(line !== undefined);
  assert.equal(line.role, "dim");
});

test("ready carries the token prices for the footer cost", () => {
  const state = reduce(createUiState(), {
    t: "ready",
    version: "1.0",
    model: "m",
    session: "s1",
    cost_input_per_m: 3,
    cost_output_per_m: 15,
  }).state;
  assert.equal(state.costIn, 3);
  assert.equal(state.costOut, 15);
});

