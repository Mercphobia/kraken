// Screen buffer and diff renderer (docs/08-tui.md).
//
// A frame is a grid of cells. A wide character occupies two cells: its own
// and a continuation cell whose ch is "", so a row's text is the join of
// its cells and the second column never prints anything of its own.
//
// diff walks rows, skips identical ones outright, and within a changed row
// repaints only the span from the first to the last differing cell --
// cursor addressing is absolute when the line changes (H) and the span
// starts at the first changed column. Style is reset before every switch,
// and a style's SGR is emitted at most once per run of equal-styled cells.

import { charWidth } from "./layout.ts";
import { toBasic16 } from "./themes.ts";
import type { Caps } from "./platform.ts";

export type { Caps } from "./platform.ts";

// fg and bg are 256-palette indexes; the renderer reduces them to the depth
// Caps allows. Attributes are limited to the ones the plan names; italic is
// here for the working/streaming line, which the plan draws dim in Pi's
// style of "in progress, not yet history".
export type Style = {
  fg?: number;
  bg?: number;
  bold?: boolean;
  dim?: boolean;
  underline?: boolean;
  italic?: boolean;
};

export type Cell = { ch: string; style: Style };

function blankCell(): Cell {
  return { ch: " ", style: {} };
}

export class ScreenBuffer {
  readonly width: number;
  readonly height: number;
  private readonly cells: Cell[][];

  constructor(width: number, height: number) {
    this.width = width;
    this.height = height;
    this.cells = Array.from({ length: height }, () =>
      Array.from({ length: width }, () => blankCell()),
    );
  }

  cellAt(x: number, y: number): Cell {
    return this.cells[y][x];
  }

  writeText(x: number, y: number, text: string, style: Style): void {
    if (y < 0 || y >= this.height) return;
    let cx = x;
    for (const ch of text) {
      const w = charWidth(ch);
      if (w === 2) {
        if (cx + 1 >= this.width) break; // no room for the pair
        this.cells[y][cx] = { ch, style };
        this.cells[y][cx + 1] = { ch: "", style };
        cx += 2;
      } else {
        if (cx >= this.width) break;
        this.cells[y][cx] = { ch, style };
        cx += 1;
      }
    }
  }

  line(y: number): string {
    return this.cells[y].map((cell) => cell.ch).join("");
  }
}

export function createScreen(width: number, height: number): ScreenBuffer {
  return new ScreenBuffer(width, height);
}

function stylesEqual(a: Style, b: Style): boolean {
  return (
    a.fg === b.fg &&
    a.bg === b.bg &&
    Boolean(a.bold) === Boolean(b.bold) &&
    Boolean(a.dim) === Boolean(b.dim) &&
    Boolean(a.underline) === Boolean(b.underline) &&
    Boolean(a.italic) === Boolean(b.italic)
  );
}

function cellsEqual(a: Cell, b: Cell): boolean {
  return a.ch === b.ch && stylesEqual(a.style, b.style);
}

function sgr(style: Style, colors: number): string {
  const codes: string[] = [];
  if (style.fg !== undefined && colors > 0) {
    if (colors >= 256) {
      codes.push(`38;5;${style.fg}`);
    } else {
      const basic = toBasic16(style.fg);
      codes.push(basic < 8 ? `${30 + basic}` : `${90 + (basic - 8)}`);
    }
  }
  if (style.bg !== undefined && colors > 0) {
    if (colors >= 256) {
      codes.push(`48;5;${style.bg}`);
    } else {
      const basic = toBasic16(style.bg);
      codes.push(basic < 8 ? `${40 + basic}` : `${100 + (basic - 8)}`);
    }
  }
  if (style.bold) codes.push("1");
  if (style.dim) codes.push("2");
  if (style.underline) codes.push("4");
  if (style.italic) codes.push("3");
  return codes.length > 0 ? `\x1b[${codes.join(";")}m` : "";
}

function renderSpan(screen: ScreenBuffer, y: number, from: number, to: number, caps: Caps): string {
  let out = "";
  let current: Style | null = null;
  for (let x = from; x <= to; x++) {
    const cell = screen.cellAt(x, y);
    if (current === null || !stylesEqual(current, cell.style)) {
      if (current !== null) out += "\x1b[0m";
      out += sgr(cell.style, caps.colors);
      current = cell.style;
    }
    out += cell.ch;
  }
  if (current !== null && sgr(current, caps.colors) !== "") out += "\x1b[0m";
  return out;
}

export function diff(prev: ScreenBuffer | null, next: ScreenBuffer, caps: Caps): string {
  let out = "";
  for (let y = 0; y < next.height; y++) {
    if (prev === null) {
      out += `\x1b[${y + 1};1H` + renderSpan(next, y, 0, next.width - 1, caps);
      continue;
    }
    let first = -1;
    let last = -1;
    for (let x = 0; x < next.width; x++) {
      if (!cellsEqual(prev.cellAt(x, y), next.cellAt(x, y))) {
        if (first < 0) first = x;
        last = x;
      }
    }
    if (first < 0) continue; // identical line: not repainted
    out += `\x1b[${y + 1};${first + 1}H` + renderSpan(next, y, first, last, caps);
  }
  return out;
}

// The static repaint the client ships with: every row addressed absolutely,
// no newline anywhere. A diff cursor-walks around changed spans, and once a
// terminal between frames has scrolled -- a Termux soft-keyboard resize, a
// notification, output from a stray background process -- the walk writes
// into the wrong rows and the frame desyncs until the next full clear. This
// repaint cannot desync: it addresses every row of the fixed frame by
// absolute position, and a frame that never emits a newline can never push
// the screen. The cost is the whole buffer per frame, which at terminal
// sizes is a single write of a few kilobytes.
export function paintFull(screen: ScreenBuffer, caps: Caps): string {
  let out = "";
  for (let y = 0; y < screen.height; y++) {
    out += `\x1b[${y + 1};1H` + renderSpan(screen, y, 0, screen.width - 1, caps);
  }
  return out;
}
