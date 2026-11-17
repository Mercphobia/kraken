// Keymap (docs/08-tui.md): chords, and the one prohibition -- a block must
// never swallow another chord. The historical bug: an overlay checked for
// the letter "p" without checking ctrl, and Ctrl+P died. These tests pair
// every displayed hint with the binding that must answer it (rule P3).

import { test } from "node:test";
import assert from "node:assert/strict";

import { parseKey, routeKey, HINT_BINDINGS, type RouteContext } from "../src/input/keymap.ts";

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

test("escape closes an open panel and does nothing without one", () => {
  assert.deepEqual(routeKey(keysOpen, parseKey("\x1b")), { type: "close-panel" });
  assert.deepEqual(routeKey(plain, parseKey("\x1b")), { type: "editor", raw: "\x1b" });
});

test("every displayed hint has a binding that answers it", () => {
  for (const binding of HINT_BINDINGS) {
    const action = routeKey(binding.ctx, parseKey(binding.raw));
    assert.equal(action.type, binding.expect, `hint "${binding.hint}" via ${JSON.stringify(binding.raw)}`);
  }
});
