// Keymap (docs/08-tui.md): chords, and the one prohibition -- a block must
// never swallow another chord. The historical bug: an overlay checked for
// the letter "p" without checking ctrl, and Ctrl+P died. These tests pair
// every displayed hint with the binding that must answer it (rule P3).

import { test } from "node:test";
import assert from "node:assert/strict";

import {
  parseKey,
  routeKey,
  splitKeys,
  HINT_BINDINGS,
  type RouteContext,
} from "../src/input/keymap.ts";
import { applyKey, createEditor } from "../src/editor.ts";

const plain: RouteContext = { overlay: null, dockOpen: false };
const docked: RouteContext = { overlay: null, dockOpen: true };
const keysOpen: RouteContext = { overlay: "keys", dockOpen: false };

test("parseKey names control chords, alt forms, and plain keys", () => {
  assert.deepEqual(parseKey("\x12"), { raw: "\x12", name: "r", ctrl: true, alt: false });
  assert.deepEqual(parseKey("\x10"), { raw: "\x10", name: "p", ctrl: true, alt: false });
  assert.deepEqual(parseKey("\x1by"), { raw: "\x1by", name: "y", ctrl: false, alt: true });
  assert.equal(parseKey("\t").name, "tab");
  assert.equal(parseKey("\r").name, "enter");
  assert.equal(parseKey("\x1b").name, "escape");
  const p = parseKey("p");
  assert.deepEqual([p.name, p.ctrl, p.alt], ["p", false, false]);
});

test("ctrl+m and ctrl+i arrive as CSI u: their bytes are enter and tab", () => {
  const m = parseKey("\x1b[109;5u");
  assert.deepEqual([m.name, m.ctrl], ["m", true]);
  const i = parseKey("\x1b[105;5u");
  assert.deepEqual([i.name, i.ctrl], ["i", true]);
});

test("panel chords open their panels", () => {
  assert.deepEqual(routeKey(plain, parseKey("\x12")), { type: "open-panel", panel: "sessions" });
  assert.deepEqual(routeKey(plain, parseKey("\x1b[109;5u")), { type: "open-panel", panel: "memory" });
  assert.deepEqual(routeKey(plain, parseKey("\x1b[105;5u")), { type: "open-panel", panel: "identity" });
  assert.deepEqual(routeKey(plain, parseKey("\x10")), { type: "open-panel", panel: "keys" });
});

test("ctrl+p is not swallowed by the open keys panel: it cycles", () => {
  assert.deepEqual(routeKey(keysOpen, parseKey("\x10")), { type: "cycle-picker" });
});

test("plain letters never reach the editor while a panel is open", () => {
  assert.deepEqual(routeKey(keysOpen, parseKey("p")), { type: "none" });
  assert.deepEqual(routeKey(plain, parseKey("p")), { type: "editor", raw: "p" });
});

test("dock keys act only while the dock is open", () => {
  assert.deepEqual(routeKey(docked, parseKey("\t")), { type: "dock-tab" });
  assert.deepEqual(routeKey(docked, parseKey("\x1by")), { type: "dock-decide", approved: true });
  assert.deepEqual(routeKey(docked, parseKey("\x1bn")), { type: "dock-decide", approved: false });
  assert.deepEqual(routeKey(plain, parseKey("\x1by")), { type: "none" });
  assert.deepEqual(routeKey(plain, parseKey("\t")), { type: "editor", raw: "\t" });
});

test("dock quick keys pick a choice and arrows move the highlight", () => {
  assert.deepEqual(routeKey(docked, parseKey("o")), { type: "dock-pick", intent: "approve" });
  assert.deepEqual(routeKey(docked, parseKey("s")), { type: "dock-pick", intent: "session" });
  assert.deepEqual(routeKey(docked, parseKey("a")), { type: "dock-pick", intent: "always" });
  assert.deepEqual(routeKey(docked, parseKey("d")), { type: "dock-pick", intent: "deny" });
  assert.deepEqual(routeKey(docked, parseKey("\x1b[D")), { type: "dock-move", delta: -1 });
  assert.deepEqual(routeKey(docked, parseKey("\x1b[C")), { type: "dock-move", delta: 1 });
  const second: RouteContext = { overlay: null, dockOpen: true, dockChoice: 2 };
  assert.deepEqual(routeKey(second, parseKey("\r")), { type: "dock-pick", intent: "always" });
});

test("escape closes an open panel and does nothing without one", () => {
  assert.deepEqual(routeKey(keysOpen, parseKey("\x1b")), { type: "close-panel" });
  assert.deepEqual(routeKey(plain, parseKey("\x1b")), { type: "editor", raw: "\x1b" });
});

test("ctrl+c interrupts a running turn and alt+enter/alt+b reach the editor", () => {
  const busy: RouteContext = { overlay: null, dockOpen: false, busy: true };
  assert.deepEqual(routeKey(busy, parseKey("\x03")), { type: "cancel" });
  assert.deepEqual(routeKey(plain, parseKey("\x03")), { type: "editor", raw: "\x03" });
  assert.deepEqual(routeKey(plain, parseKey("\x1b\r")), { type: "editor", raw: "\x1b\r" });
  assert.deepEqual(routeKey(plain, parseKey("\x1bb")), { type: "editor", raw: "\x1bb" });
  // Shift+Enter (CSI u) reaches the editor too, which folds it to a newline.
  assert.deepEqual(routeKey(plain, parseKey("\x1b[13;2u")), {
    type: "editor",
    raw: "\x1b[13;2u",
  });
});

test("PageUp/PageDown and Shift+Up/Down scroll the transcript when no overlay is open", () => {
  assert.deepEqual(routeKey(plain, parseKey("\x1b[5~")), { type: "scroll", delta: -1 });
  assert.deepEqual(routeKey(plain, parseKey("\x1b[6~")), { type: "scroll", delta: 1 });
  assert.deepEqual(routeKey(plain, parseKey("\x1b[1;2A")), { type: "scroll", delta: -1 });
  assert.deepEqual(routeKey(plain, parseKey("\x1b[1;2B")), { type: "scroll", delta: 1 });
  assert.deepEqual(routeKey(keysOpen, parseKey("\x1b[5~")), { type: "none" });
});

test("every displayed hint has a binding that answers it", () => {
  for (const binding of HINT_BINDINGS) {
    const action = routeKey(binding.ctx, parseKey(binding.raw));
    assert.equal(action.type, binding.expect, `hint "${binding.hint}" via ${JSON.stringify(binding.raw)}`);
  }
});

test("splitKeys splits a pasted chunk into the keys the editor expects", () => {
  assert.deepEqual(splitKeys("hello\r"), ["h", "e", "l", "l", "o", "\r"]);
  assert.deepEqual(splitKeys("\x03"), ["\x03"]);
  assert.deepEqual(splitKeys(""), []);
});

test("splitKeys keeps escape sequences whole", () => {
  assert.deepEqual(splitKeys("\x1b[A\x1b[B"), ["\x1b[A", "\x1b[B"]);
  assert.deepEqual(splitKeys("\x1b[3;5~"), ["\x1b[3;5~"]);
  // Ctrl+M via CSI u, the encoding Ctrl+M and Ctrl+I travel in.
  assert.deepEqual(splitKeys("\x1b[109;5u"), ["\x1b[109;5u"]);
  // Alt+Y is ESC followed by one character.
  assert.deepEqual(splitKeys("\x1by"), ["\x1by"]);
  // A lone Escape press at the end of a chunk.
  assert.deepEqual(splitKeys("ab\x1b"), ["a", "b", "\x1b"]);
  // Escape at the end of a chunk followed by ordinary text.
  assert.deepEqual(splitKeys("\x1b[9"), ["\x1b", "[", "9"]);
});

test("a pasted line reaches the editor as one submission", () => {
  let state = createEditor();
  let submitted: string | null = null;
  for (const raw of splitKeys("hello world\r")) {
    const key = parseKey(raw);
    const action = routeKey({ overlay: null, dockOpen: false }, key);
    assert.equal(action.type, "editor");
    if (action.type === "editor") {
      const result = applyKey(state, action.raw);
      state = result.state;
      submitted = result.submitted;
    }
  }
  assert.equal(submitted, "hello world");
});

test("the files picker sees its keys and Escape still closes it", () => {
  const ctx = { overlay: "files" as const, dockOpen: false };
  assert.deepEqual(routeKey(ctx, parseKey("a")), { type: "files", raw: "a" });
  assert.deepEqual(routeKey(ctx, parseKey("\x1b[A")), { type: "files", raw: "\x1b[A" });
  assert.deepEqual(routeKey(ctx, parseKey("\x1b")), { type: "close-panel" });
});

test("the command palette sees its keys and Escape closes it", () => {
  const ctx = { overlay: "commands" as const, dockOpen: false };
  assert.deepEqual(routeKey(ctx, parseKey("v")), { type: "commands", raw: "v" });
  assert.deepEqual(routeKey(ctx, parseKey("\x1b")), { type: "close-panel" });
});

test("? opens the shortcuts panel only on an empty draft", () => {
  const key = parseKey("?");
  const empty = routeKey({ overlay: null, dockOpen: false, draftEmpty: true }, key);
  assert.deepEqual(empty, { type: "open-panel", panel: "keys" });
  const draft = routeKey({ overlay: null, dockOpen: false, draftEmpty: false }, key);
  assert.deepEqual(draft, { type: "editor", raw: "?" });
});
