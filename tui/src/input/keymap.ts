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
import { DOCK_CHOICES, type DockChoice } from "../dock.ts";

export type KeyEvent = { raw: string; name: string; ctrl: boolean; alt: boolean };

// One read() can carry several keys: a paste arrives as one chunk, and a fast
// typist's letters can coalesce in the tty buffer. parseKey/applyKey speak one
// key at a time, so a chunk is split here first -- treating "hello\r" as one
// unknown key dropped the whole line (docs/08-tui.md: a paste is how text
// arrives, and a chunk is not a key).
//
// Escape sequences stay whole: CSI runs from ESC [ to a final byte in @..~,
// and Alt+char is ESC followed by exactly one character. A lone ESC at the end
// of the chunk is the Escape key itself.
export function splitKeys(chunk: string): string[] {
  const chars = Array.from(chunk);
  const keys: string[] = [];
  let i = 0;
  while (i < chars.length) {
    const ch = chars[i];
    if (ch !== "\x1b") {
      keys.push(ch);
      i += 1;
      continue;
    }
    const next = chars[i + 1];
    if (next === "[") {
      // CSI: ESC [ parameter/intermediate bytes, then one final byte.
      let j = i + 2;
      while (j < chars.length) {
        const code = chars[j].codePointAt(0) ?? 0;
        j += 1;
        if (code >= 0x40 && code <= 0x7e) break;
      }
      const last = chars[j - 1] ?? "";
      const lastCode = last.codePointAt(0) ?? 0;
      if (j > i + 2 && lastCode >= 0x40 && lastCode <= 0x7e) {
        keys.push(chars.slice(i, j).join(""));
        i = j;
      } else {
        // Unterminated CSI: the ESC was a bare Escape press, the rest is text.
        keys.push("\x1b");
        i += 1;
      }
      continue;
    }
    if (next !== undefined) {
      keys.push(ch + next);
      i += 2;
      continue;
    }
    keys.push("\x1b");
    i += 1;
  }
  return keys;
}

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
  | { type: "cycle-approval" }
  | { type: "dock-tab" }
  | { type: "dock-decide"; approved: boolean }
  | { type: "dock-move"; delta: number }
  | { type: "dock-pick"; intent: DockChoice }
  | { type: "cancel" }
  | { type: "files"; raw: string }
  | { type: "commands"; raw: string }
  | { type: "models"; raw: string }
  | { type: "toggle-expand" }
  | { type: "scroll"; delta: number }
  | { type: "editor"; raw: string }
  | { type: "none" };

export type RouteContext = {
  overlay: PanelKind | null;
  dockOpen: boolean;
  // Index of the highlighted approval choice (DOCK_CHOICES) while the dock is open.
  dockChoice?: number;
  busy?: boolean;
  // True when the editor buffer is empty: `?` opens the shortcuts panel only
  // then, so a question mark in a sentence still types normally.
  draftEmpty?: boolean;
};

export function routeKey(ctx: RouteContext, key: KeyEvent): UiAction {
  // Chords first, in every context -- see the file header.
  if (key.ctrl && key.name === "r") return { type: "open-panel", panel: "sessions" };
  if (key.ctrl && key.name === "m") return { type: "open-panel", panel: "memory" };
  if (key.ctrl && key.name === "i") return { type: "open-panel", panel: "identity" };
  if (key.ctrl && key.name === "t") return { type: "open-panel", panel: "todo" };
  if (key.ctrl && key.name === "g") return { type: "open-panel", panel: "agents" };
  // pi's app.tools.expand: one chord unfolds tool output and thinking.
  if (key.ctrl && key.name === "o") return { type: "toggle-expand" };
  if (key.raw === "\x1b[Z" && ctx.overlay === null && !ctx.dockOpen) {
    return { type: "cycle-approval" };
  }
  if (key.ctrl && key.name === "p") {
    return ctx.overlay === "keys" ? { type: "cycle-picker" } : { type: "open-panel", panel: "keys" };
  }
  if (
    key.name === "?" &&
    !key.ctrl &&
    !key.alt &&
    ctx.overlay === null &&
    ctx.draftEmpty === true
  ) {
    return { type: "open-panel", panel: "keys" };
  }
  if (ctx.dockOpen && key.alt && key.name === "y") return { type: "dock-decide", approved: true };
  if (ctx.dockOpen && key.alt && key.name === "n") return { type: "dock-decide", approved: false };
  if (ctx.dockOpen && key.name === "tab" && !key.ctrl && !key.alt) return { type: "dock-tab" };
  // While an approval is waiting the dock owns the plain keys: arrows move the
  // choice, Enter takes it, o/s/a/d quick-pick once/session/always/deny.
  if (ctx.dockOpen && !key.ctrl && !key.alt) {
    if (key.raw === "\x1b[D") return { type: "dock-move", delta: -1 };
    if (key.raw === "\x1b[C") return { type: "dock-move", delta: 1 };
    if (key.name === "o") return { type: "dock-pick", intent: "approve" };
    if (key.name === "s") return { type: "dock-pick", intent: "session" };
    if (key.name === "a") return { type: "dock-pick", intent: "always" };
    if (key.name === "d") return { type: "dock-pick", intent: "deny" };
    if (key.name === "enter") {
      const index = Math.min(Math.max(ctx.dockChoice ?? 0, 0), DOCK_CHOICES.length - 1);
      return { type: "dock-pick", intent: DOCK_CHOICES[index] };
    }
  }
  if (key.name === "escape" && !key.ctrl && !key.alt && ctx.overlay !== null) {
    return { type: "close-panel" };
  }
  // The `@` file picker sees every key while it is open: letters filter,
  // arrows move, Enter inserts, Backspace deletes from the filter.
  if (ctx.overlay === "files") return { type: "files", raw: key.raw };
  // The `/` palette sees every key while it is open, like the file picker.
  if (ctx.overlay === "commands") return { type: "commands", raw: key.raw };
  // The model picker filters and selects like the file picker.
  if (ctx.overlay === "models") return { type: "models", raw: key.raw };
  // Transcript scrollback: PageUp/PageDown and Shift+Up/Down move the view
  // back and forward over the committed lines.
  if (ctx.overlay === null) {
    if (key.raw === "\x1b[5~" || key.raw === "\x1b[1;2A") return { type: "scroll", delta: -1 };
    if (key.raw === "\x1b[6~" || key.raw === "\x1b[1;2B") return { type: "scroll", delta: 1 };
  }
  // A panel is modal for plain keys: they do nothing, and above all they
  // do not fall through to the editor behind the panel.
  if (ctx.overlay !== null) return { type: "none" };
  // Ctrl+C during a running turn interrupts it; idle it belongs to the
  // editor (clear the draft, then exit), the same as Hermes.
  if (key.ctrl && key.name === "c" && ctx.busy === true) return { type: "cancel" };
  // Escape cancels a running turn (pi's "escape interrupt"); with nothing
  // running it belongs to the editor, where it does nothing.
  if (key.name === "escape" && !key.ctrl && !key.alt && ctx.busy === true) {
    return { type: "cancel" };
  }
  // Alt+Enter is a newline in the draft and Alt+B/F move by word: they are
  // the editor's keys, not unbound Alt chords.
  if (key.alt && (key.name === "\r" || key.name === "\n" || key.name === "b" || key.name === "f")) {
    return { type: "editor", raw: key.raw };
  }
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
  { hint: "Ctrl+T tasks", raw: "\x14", ctx: { overlay: null, dockOpen: false }, expect: "open-panel" },
  { hint: "Ctrl+G agents", raw: "\x07", ctx: { overlay: null, dockOpen: false }, expect: "open-panel" },
  { hint: "Shift+Tab mode", raw: "\x1b[Z", ctx: { overlay: null, dockOpen: false }, expect: "cycle-approval" },
  { hint: "Ctrl+P keys", raw: "\x10", ctx: { overlay: null, dockOpen: false }, expect: "open-panel" },
  { hint: "Ctrl+O expand", raw: "\x0f", ctx: { overlay: null, dockOpen: false }, expect: "toggle-expand" },
  { hint: "? shortcuts", raw: "?", ctx: { overlay: null, dockOpen: false, draftEmpty: true }, expect: "open-panel" },
  { hint: "Tab full diff", raw: "\t", ctx: { overlay: null, dockOpen: true }, expect: "dock-tab" },
  { hint: "Alt+Y approve", raw: "\x1by", ctx: { overlay: null, dockOpen: true }, expect: "dock-decide" },
  { hint: "Alt+N reject", raw: "\x1bn", ctx: { overlay: null, dockOpen: true }, expect: "dock-decide" },
  { hint: "Esc close panel", raw: "\x1b", ctx: { overlay: "keys", dockOpen: false }, expect: "close-panel" },
  { hint: "Esc interrupt", raw: "\x1b", ctx: { overlay: null, dockOpen: false, busy: true }, expect: "cancel" },
];
