// Keymap: raw terminal bytes to named keys to UI actions.
//
// One prohibition shapes this file (docs/08-tui.md): a block must never
// swallow another chord. The historical failure was an overlay testing
// for the letter "p" without testing ctrl, which killed Ctrl+P. The
// structural fix: chords are matched before any plain-letter routing, in
// every context, so a plain-letter branch can only ever see keys that
// are not chords.
//
// Ctrl+M and Ctrl+I share their bytes with Enter and Tab, so their named
// bindings arrive via the CSI u encoding (ESC [ code ; 5 u) that modern
// terminals also offer; parseKey understands both forms.

import type { PanelKind } from "../panels.ts";

export type KeyEvent = { raw: string; name: string; ctrl: boolean; alt: boolean };

export function parseKey(raw: string): KeyEvent {
  const csiU = /^\x1b\[(\d+);(\d+)u$/.exec(raw);
  if (csiU !== null) {
    const code = Number.parseInt(csiU[1], 10);
    const modifier = Number.parseInt(csiU[2], 10);
    return {
      raw,
      name: String.fromCodePoint(code).toLowerCase(),
      ctrl: modifier >= 5,
      alt: modifier === 3 || modifier === 4 || modifier >= 7,
    };
  }
  if (raw.startsWith("\x1b") && raw.length === 2) {
    return { raw, name: raw[1].toLowerCase(), ctrl: false, alt: true };
  }
  switch (raw) {
    case "\t":
      return { raw, name: "tab", ctrl: false, alt: false };
    case "\r":
    case "\n":
      return { raw, name: "enter", ctrl: false, alt: false };
    case "\x1b":
      return { raw, name: "escape", ctrl: false, alt: false };
    case "\x7f":
      return { raw, name: "backspace", ctrl: false, alt: false };
  }
  if (raw.length === 1 && raw < "\x20") {
    // Control bytes \x01-\x1a are Ctrl+letter by construction.
    return { raw, name: String.fromCharCode(raw.charCodeAt(0) + 96), ctrl: true, alt: false };
  }
  return { raw, name: raw, ctrl: false, alt: false };
}

export type UiAction =
  | { type: "open-panel"; panel: PanelKind }
  | { type: "close-panel" }
  | { type: "cycle-picker" }
  | { type: "dock-tab" }
  | { type: "dock-decide"; approved: boolean }
  | { type: "editor"; raw: string }
  | { type: "none" };

export type RouteContext = { overlay: PanelKind | null; dockOpen: boolean };

export function routeKey(ctx: RouteContext, key: KeyEvent): UiAction {
  // Chords first, in every context -- see the file header.
  if (key.ctrl && key.name === "r") return { type: "open-panel", panel: "sessions" };
  if (key.ctrl && key.name === "m") return { type: "open-panel", panel: "memory" };
  if (key.ctrl && key.name === "i") return { type: "open-panel", panel: "identity" };
  if (key.ctrl && key.name === "p") {
    return ctx.overlay === "keys" ? { type: "cycle-picker" } : { type: "open-panel", panel: "keys" };
  }
  if (ctx.dockOpen && key.alt && key.name === "y") return { type: "dock-decide", approved: true };
  if (ctx.dockOpen && key.alt && key.name === "n") return { type: "dock-decide", approved: false };
  if (ctx.dockOpen && key.name === "tab" && !key.ctrl && !key.alt) return { type: "dock-tab" };
  if (key.name === "escape" && !key.ctrl && !key.alt && ctx.overlay !== null) {
    return { type: "close-panel" };
  }
  // A panel is modal for plain keys: they do nothing, and above all they
  // do not fall through to the editor behind the panel.
  if (ctx.overlay !== null) return { type: "none" };
  // Alt combinations without a dock have no binding; control bytes and
  // everything else belong to the editor, which knows its own keys.
  if (key.alt) return { type: "none" };
  return { type: "editor", raw: key.raw };
}

// Every hint the UI displays, paired with the key and context that must
// answer it. The pairing test runs each of these through parseKey and
// routeKey: a hint whose binding answers "none" is a promise the UI
// cannot keep, and the hint rules (docs/08-tui.md, P3) say to delete it.
export const HINT_BINDINGS: Array<{
  hint: string;
  raw: string;
  ctx: RouteContext;
  expect: UiAction["type"];
}> = [
  { hint: "Ctrl+R sessions", raw: "\x12", ctx: { overlay: null, dockOpen: false }, expect: "open-panel" },
  { hint: "Ctrl+M memory", raw: "\x1b[109;5u", ctx: { overlay: null, dockOpen: false }, expect: "open-panel" },
  { hint: "Ctrl+I identity", raw: "\x1b[105;5u", ctx: { overlay: null, dockOpen: false }, expect: "open-panel" },
  { hint: "Ctrl+P keys", raw: "\x10", ctx: { overlay: null, dockOpen: false }, expect: "open-panel" },
  { hint: "Tab full diff", raw: "\t", ctx: { overlay: null, dockOpen: true }, expect: "dock-tab" },
  { hint: "Alt+Y approve", raw: "\x1by", ctx: { overlay: null, dockOpen: true }, expect: "dock-decide" },
  { hint: "Alt+N reject", raw: "\x1bn", ctx: { overlay: null, dockOpen: true }, expect: "dock-decide" },
  { hint: "Esc close panel", raw: "\x1b", ctx: { overlay: "keys", dockOpen: false }, expect: "close-panel" },
];
