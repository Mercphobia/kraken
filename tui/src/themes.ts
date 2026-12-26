// Themes: semantic roles resolved against the palette the terminal has.
//
// A role names a meaning (error, dim), never a color. Resolution follows
// Caps.colors (docs/08-tui.md): at 256 the palette index is used as-is, at
// 16 it is mapped into the basic set, at 0 the foreground is dropped and
// only attributes remain -- the theme must stay readable with no color at
// all, because color is never the only signal.

import type { Caps } from "./platform.ts";
import type { Style } from "./screen.ts";

export type Role =
  | "text"
  | "dim"
  | "accent"
  | "error"
  | "ok"
  | "warn"
  | "title"
  | "border"
  | "prompt"
  | "section"
  | "user"
  | "tool"
  | "toolError"
  | "working"
  | "mascot"
  | "userLine"
  | "code"
  | "syntaxKeyword"
  | "syntaxString"
  | "syntaxNumber"
  | "syntaxComment"
  | "syntaxFunction"
  | "syntaxType"
  | "syntaxOperator"
  | "statusBar"
  | "selected";

export type ThemeName = "purple" | "ocean" | "ember" | "forest";

export const THEME_NAMES: ThemeName[] = ["purple", "ocean", "ember", "forest"];

let currentTheme: ThemeName = "purple";

export function setTheme(name: string): ThemeName {
  const lowered = name.trim().toLowerCase();
  if ((THEME_NAMES as string[]).includes(lowered)) {
    currentTheme = lowered as ThemeName;
  }
  return currentTheme;
}

export function currentThemeName(): ThemeName {
  return currentTheme;
}

// Palette indexes are the xterm 256 set. The default is a soft purple:
// 183 for accents and titles, 141 for the mascot and section labels, 203 a
// soft red for errors, 214 an amber for warnings, 114 a soft green for ok,
// 245 a mid gray for dim text. Every role keeps its meaning when color is
// dropped: dim and warn carry an attribute too, and the text says what it is.
const BASE: Record<Role, Style> = {
  text: {},
  dim: { fg: 245, dim: true },
  accent: { fg: 183 },
  error: { fg: 203 },
  ok: { fg: 114 },
  warn: { fg: 214, bold: true },
  title: { fg: 183, bold: true },
  border: { fg: 240 },
  prompt: { fg: 183, bold: true },
  // Pi-style blocks: a user prompt and a tool call/result sit on a full-width
  // tinted band instead of a prefix marker. 237 is a slate, 236 a dark
  // neutral-green; they read as blocks without shouting.
  section: { fg: 141, bold: true },
  user: { fg: 255, bg: 237 },
  tool: { fg: 252, bg: 236 },
  toolError: { fg: 203, bg: 236 },
  working: { fg: 245, dim: true, italic: true },
  mascot: { fg: 141, bold: true },
  // The user's prompt in the transcript: bold, no band -- the "> " mark and
  // weight carry it the way Claude Code's transcript does.
  userLine: { fg: 255, bold: true },
  code: { fg: 252, bg: 235 },
  syntaxKeyword: { fg: 213, bold: true },
  syntaxString: { fg: 114 },
  syntaxNumber: { fg: 209 },
  syntaxComment: { fg: 243, italic: true },
  syntaxFunction: { fg: 117 },
  syntaxType: { fg: 222 },
  syntaxOperator: { fg: 250 },
  statusBar: { fg: 252, bg: 236 },
  selected: { fg: 255, bg: 239, bold: true },
};

const THEMES: Record<ThemeName, Partial<Record<Role, Style>>> = {
  purple: {},
  ocean: {
    accent: { fg: 117 },
    title: { fg: 117, bold: true },
    prompt: { fg: 117, bold: true },
    section: { fg: 183, bold: true },
    mascot: { fg: 117, bold: true },
    selected: { fg: 255, bg: 24, bold: true },
  },
  ember: {
    accent: { fg: 209 },
    title: { fg: 209, bold: true },
    prompt: { fg: 209, bold: true },
    section: { fg: 117, bold: true },
    mascot: { fg: 209, bold: true },
    selected: { fg: 255, bg: 239, bold: true },
  },
  forest: {
    accent: { fg: 114 },
    title: { fg: 114, bold: true },
    prompt: { fg: 114, bold: true },
    section: { fg: 183, bold: true },
    mascot: { fg: 114, bold: true },
    selected: { fg: 255, bg: 239, bold: true },
  },
};

function paletteFor(theme: ThemeName): Record<Role, Style> {
  const overrides = THEMES[theme];
  return Object.fromEntries(
    (Object.keys(BASE) as Role[]).map((role) => [role, overrides[role] ?? BASE[role]]),
  ) as Record<Role, Style>;
}

// Map a 256-palette index into the 16 basic colors. The color cube
// (16-231) reduces by which channels are strong; the grayscale ramp
// (232-255) reduces to dark or light gray.
export function toBasic16(index: number): number {
  if (index < 16) return index;
  if (index >= 232) return index - 232 < 12 ? 8 : 7;
  const v = index - 16;
  const r = Math.floor(v / 36);
  const g = Math.floor((v % 36) / 6);
  const b = v % 6;
  const bits = (r >= 3 ? 1 : 0) | (g >= 3 ? 2 : 0) | (b >= 3 ? 4 : 0);
  return Math.max(r, g, b) >= 4 ? 8 + bits : bits;
}

export function styleFor(role: Role, caps: Caps, theme: ThemeName = currentTheme): Style {
  const base = paletteFor(theme)[role];
  if (caps.colors === 0) return { ...base, fg: undefined, bg: undefined };
  if (caps.colors === 16) {
    return {
      ...base,
      fg: base.fg === undefined ? undefined : toBasic16(base.fg),
      bg: base.bg === undefined ? undefined : toBasic16(base.bg),
    };
  }
  return { ...base };
}
