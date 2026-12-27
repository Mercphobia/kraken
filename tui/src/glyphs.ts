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
  // Horizontal rule used to frame panel headers and the working line.
  rule: string;
  // Continuation mark for hidden lines.
  ellipsis: string;
  // Verdict marks (pin match / pin differs).
  check: string;
  cross: string;
  // Box corners and edges for the editor frame.
  tl: string;
  tr: string;
  bl: string;
  br: string;
  v: string;
  // Spinner mark for the working line.
  spinner: string;
  // Separator between footer facts.
  sep: string;
  // Mascot mascot, three lines of block art (9 cells wide). Empty in ASCII.
  logo: string[];
  // Transcript marks, Claude Code shape but in glyphs the DejaVu/Termux font
  // actually has: U+25CF dot and U+21B3 corner are one cell there, while the
  // Claude originals U+23FA and U+23BF would be tofu boxes.
  welcomeMark: string;
  userMark: string;
  blockMark: string;
  resultMark: string;
};

export const UNICODE_GLYPHS: Glyphs = {
  prompt: "\u276f",
  rule: "\u2500",
  ellipsis: "\u2026",
  check: "\u2713",
  cross: "\u2717",
  tl: "\u256d",
  tr: "\u256e",
  bl: "\u2570",
  br: "\u256f",
  v: "\u2502",
  spinner: "\u280b",
  sep: "\u00b7",
  logo: [
    "    \u2584\u2588\u2588\u2588\u2588\u2588\u2588\u2584",
    "  \u2584\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2584",
    "  \u2588\u2588\u2588  \u2588\u2588  \u2588\u2588\u2588",
    "  \u2580\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2580",
    " \u2584\u2588\u2580\u2588\u2588\u2580\u2588\u2588\u2580\u2588\u2588\u2580\u2588\u2584",
    " \u2580 \u2584\u2588 \u2588\u2580\u2580\u2588 \u2588\u2584 \u2580",
  ],
  welcomeMark: "\u273b ",
  userMark: "> ",
  blockMark: "\u25cf ",
  resultMark: "  \u21b3 ",
};

export const ASCII_GLYPHS: Glyphs = {
  prompt: ">",
  rule: "-",
  ellipsis: "...",
  check: "ok",
  cross: "x",
  tl: "+",
  tr: "+",
  bl: "+",
  br: "+",
  v: "|",
  spinner: "*",
  sep: "|",
  logo: [],
  welcomeMark: "* ",
  userMark: "> ",
  blockMark: "* ",
  resultMark: "  | ",
};

// A glyph table is only usable when the terminal said UTF-8 and is not the
// plain tier. Both conditions are what the caps already encode.
export function glyphsFor(caps: Caps): Glyphs {
  return caps.unicode && caps.tier !== "plain" ? UNICODE_GLYPHS : ASCII_GLYPHS;
}
