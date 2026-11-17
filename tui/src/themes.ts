// Themes: semantic roles resolved against the palette the terminal has.
//
// A role names a meaning (error, dim), never a color. Resolution follows
// Caps.colors (docs/08-tui.md): at 256 the palette index is used as-is, at
// 16 it is mapped into the basic set, at 0 the foreground is dropped and
// only attributes remain -- the theme must stay readable with no color at
// all, because color is never the only signal.

import type { Caps } from "./platform.ts";
import type { Style } from "./screen.ts";

export type Role = "text" | "dim" | "accent" | "error" | "ok";

// Palette indexes are the xterm 256 set: 203 a soft red for errors, 78 a
// green for ok, 81 a cyan for accents, 245 a mid gray for dim text.
const PALETTE: Record<Role, Style> = {
  text: {},
  dim: { fg: 245, dim: true },
  accent: { fg: 81 },
  error: { fg: 203 },
  ok: { fg: 78 },
};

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

export function styleFor(role: Role, caps: Caps): Style {
  const base = PALETTE[role];
  if (caps.colors === 0 || base.fg === undefined) return { ...base, fg: undefined };
  if (caps.colors === 16) return { ...base, fg: toBasic16(base.fg) };
  return { ...base };
}
