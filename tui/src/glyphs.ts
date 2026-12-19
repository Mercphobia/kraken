// allow-non-ascii: this is the one file in the client where box-drawing and
// symbol glyphs live, per docs/08-tui.md and docs/17-commit-and-language.md.
//
// Everything that is not ASCII (rules, prompt mark, ellipsis, checks) is
// defined here once, with an ASCII fallback for terminals that cannot show it:
// `TERM=dumb`, a non-UTF-8 locale, or the plain tier where the client must not
// emit anything a line reader would choke on. The renderer never prints a box
// character to a terminal that did not claim to support it.

import type { Caps } from "./platform.ts";

export type Glyphs = {
  // Editor prompt mark.
  prompt: string;
  // Horizontal rule used to frame panel headers.
  rule: string;
  // Continuation mark for hidden lines.
  ellipsis: string;
  // Verdict marks (pin match / pin differs).
  check: string;
  cross: string;
};

export const UNICODE_GLYPHS: Glyphs = {
  prompt: "\u276f",
  rule: "\u2500",
  ellipsis: "\u2026",
  check: "\u2713",
  cross: "\u2717",
};

export const ASCII_GLYPHS: Glyphs = {
  prompt: ">",
  rule: "-",
  ellipsis: "...",
  check: "ok",
  cross: "x",
};

// A glyph table is only usable when the terminal said UTF-8 and is not the
// plain tier. Both conditions are what the caps already encode.
export function glyphsFor(caps: Caps): Glyphs {
  return caps.unicode && caps.tier !== "plain" ? UNICODE_GLYPHS : ASCII_GLYPHS;
}
