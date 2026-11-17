// Layout arithmetic: column widths, wrapping, splitting, boxes.
//
// Pure functions on strings and numbers -- no terminal, no filesystem --
// because layout bugs are the kind you want to reproduce in a test, not on
// a phone screen. Columns are display columns throughout: a CJK character
// costs two, which is the fact every other function here is built on.

// Code point ranges that render double-width (docs/08-tui.md: CJK occupies
// two columns). Hangul jamo and syllables, the CJK blocks, fullwidth
// forms, and the supplementary ideographic planes.
const WIDE_RANGES: ReadonlyArray<readonly [number, number]> = [
  [0x1100, 0x115f],
  [0x2e80, 0xa4cf],
  [0xac00, 0xd7a3],
  [0xf900, 0xfaff],
  [0xfe30, 0xfe4f],
  [0xff00, 0xff60],
  [0xffe0, 0xffe6],
  [0x20000, 0x2fffd],
  [0x30000, 0x3fffd],
];

export function charWidth(ch: string): number {
  const cp = ch.codePointAt(0) ?? 0;
  if (cp === 0) return 0;
  for (const [lo, hi] of WIDE_RANGES) {
    if (cp >= lo && cp <= hi) return 2;
  }
  return 1;
}

export function stringWidth(text: string): number {
  let width = 0;
  for (const ch of text) width += charWidth(ch);
  return width;
}

// Word wrap that never drops a space: spaces are tokens of their own, so
// joining the rows reproduces the input exactly. A word wider than the
// row is hard-broken by columns; nothing else is ever split.
export function wrap(text: string, width: number): { rows: string[]; widths: number[] } {
  const limit = Math.max(1, width);
  const tokens: string[] = [];
  let word = "";
  for (const ch of text) {
    if (ch === " ") {
      if (word !== "") {
        tokens.push(word);
        word = "";
      }
      tokens.push(" ");
    } else {
      word += ch;
    }
  }
  if (word !== "") tokens.push(word);

  const rows: string[] = [];
  let row = "";
  let rowWidth = 0;
  const flush = () => {
    rows.push(row);
    row = "";
    rowWidth = 0;
  };
  for (const token of tokens) {
    const tokenWidth = stringWidth(token);
    if (token !== " " && tokenWidth > limit) {
      if (rowWidth > 0) flush();
      let chunk = "";
      let chunkWidth = 0;
      for (const ch of token) {
        const cw = charWidth(ch);
        if (chunkWidth > 0 && chunkWidth + cw > limit) {
          rows.push(chunk);
          chunk = "";
          chunkWidth = 0;
        }
        chunk += ch;
        chunkWidth += cw;
      }
      row = chunk;
      rowWidth = chunkWidth;
    } else if (rowWidth + tokenWidth <= limit) {
      row += token;
      rowWidth += tokenWidth;
    } else {
      flush();
      row = token;
      rowWidth = tokenWidth;
    }
  }
  flush();
  return { rows, widths: rows.map((r) => stringWidth(r)) };
}

export function pad(text: string, width: number, align: "left" | "right" | "center" = "left"): string {
  const missing = width - stringWidth(text);
  if (missing <= 0) return text;
  if (align === "right") return " ".repeat(missing) + text;
  if (align === "center") {
    const left = Math.floor(missing / 2);
    return " ".repeat(left) + text + " ".repeat(missing - left);
  }
  return text + " ".repeat(missing);
}

export type Part = { fixed?: number; flex?: number };

// Divide total columns between fixed and flex parts. Never negative:
// fixed parts are capped by what remains, in order, and the rounding
// remainder of the flex division goes to the last flex part so the parts
// sum to the total whenever the total allows it.
export function split(total: number, parts: Part[]): number[] {
  const result = parts.map(() => 0);
  let remaining = Math.max(0, total);
  parts.forEach((part, i) => {
    if (part.fixed !== undefined) {
      const take = Math.min(Math.max(0, part.fixed), remaining);
      result[i] = take;
      remaining -= take;
    }
  });
  const flexIndexes = parts
    .map((part, i) => (part.flex !== undefined ? i : -1))
    .filter((i) => i >= 0);
  const weightSum = flexIndexes.reduce((sum, i) => sum + (parts[i].flex ?? 0), 0);
  if (weightSum > 0 && remaining > 0) {
    let given = 0;
    flexIndexes.forEach((idx, k) => {
      if (k === flexIndexes.length - 1) {
        result[idx] = remaining - given;
      } else {
        const share = Math.floor((remaining * (parts[idx].flex ?? 0)) / weightSum);
        result[idx] = share;
        given += share;
      }
    });
  }
  return result;
}

function fitToWidth(text: string, width: number, fill: string): string {
  let out = "";
  let used = 0;
  for (const ch of text) {
    const cw = charWidth(ch);
    if (used + cw > width) break;
    out += ch;
    used += cw;
  }
  return out + fill.repeat(Math.max(0, width - used));
}

// A text box: the text's own lines first, fitted to width, then fill rows
// up to the requested height.
export function rect(text: string, width: number, lines: number, fill = " "): string[] {
  const rows = text.split("\n").map((line) => fitToWidth(line, width, fill));
  while (rows.length < lines) rows.push(fill.repeat(width));
  return rows.slice(0, lines);
}
