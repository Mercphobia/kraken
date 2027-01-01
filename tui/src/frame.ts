// Frame composition, pi-style: transcript, working line, editor box, footer.
//
// buildFrame is a pure function of transcript lines, editor state, and Caps,
// so composition is testable at any size -- including the 40-column phone
// width where overflow mistakes actually happen. When the transcript overflows,
// the newest lines win: the reader is following the tail of the conversation,
// not its beginning.
//
// Layout, top to bottom (rows are reserved bottom-up so the editor never moves
// when the transcript grows):
//
//   transcript   lines, streaming text, then the approval dock when one is pending
//   working      spinner + "working" + a rule, only while a turn is running
//   editor       a rounded box around the draft (one row on a terminal too short
//                for the box; the frame never spends rows it does not have)
//   footer       status line: session, approval, isolation, tokens left, TAINTED, model

import { createScreen, type ScreenBuffer } from "./screen.ts";
import { styleFor, type Role } from "./themes.ts";
import { highlightLine } from "./syntax.ts";
import { charWidth, stringWidth, wrap } from "./layout.ts";
import { truncateDockLines } from "./dock.ts";
import type { Glyphs } from "./glyphs.ts";
import { ASCII_GLYPHS } from "./glyphs.ts";
import type { Caps } from "./platform.ts";
import type { Line } from "./message.ts";

export type FrameInput = {
  lines: Line[];
  input: string;
  cursor: number;
  // An open panel replaces the transcript area entirely.
  overlayLines?: Line[];
  // The approval dock sits above the working line; the transcript keeps
  // whatever rows the dock does not need.
  dockLines?: Line[];
  // Footer text. Empty means no footer row.
  status?: string;
  // Editor prompt mark. Defaults to ">"; the client passes the glyph table's
  // mark (which is ">" on any terminal that cannot show the unicode one).
  prompt?: string;
  // Text streaming in from the model right now: drawn dim italic after the
  // transcript, committed to a normal line when turn.end arrives.
  streaming?: string;
  // Rows scrolled back from the tail (0 follows the newest line).
  scroll?: number;
  // Reasoning trace streaming beside the answer: drawn dim above the
  // streaming fragment, capped by the same tail slice as everything else.
  thinking?: string;
  // Working indicator text (the engine is busy). Empty means no working row.
  working?: string;
  // Glyph drawn before `working`; the spinner cycles it each tick. Defaults to
  // the glyph table's spinner so tests and ASCII fall back to one character.
  spinner?: string;
  // Hint shown inside the editor while the draft is empty. Never replaces the
  // prompt mark and never counts as input.
  placeholder?: string;
  // Drawn after the streaming fragment as a cursor (the answer is still
  // arriving); empty draws nothing.
  streamingCursor?: string;
  // Mark in front of the streaming text, so a reply being written looks like
  // the block it becomes when turn.end commits it.
  streamingPrefix?: string;
  // Glyph table; the default is the ASCII one so tests do not depend on a
  // locale (the client passes glyphsFor(caps)).
  glyphs?: Glyphs;
  // pi-style footer rows (cwd line + stats line from footer.ts). When given
  // they replace the single status line.
  footer?: string[];
};

export type FrameLayout = {
  top: number;
  contentRows: number;
  inputRow: number;
  boxTop: number;
  boxed: boolean;
  workingRow: number;
  footerRow: number;
};

function hasText(value: string | undefined): value is string {
  return value !== undefined && value !== "";
}

export function layoutFor(frame: FrameInput, caps: Caps): FrameLayout {
  const height = caps.height;
  const footerLines =
    frame.footer !== undefined && frame.footer.length > 0
      ? frame.footer.slice(0, 2)
      : hasText(frame.status)
        ? [frame.status]
        : [];
  const footerRow = footerLines.length > 0 ? height - footerLines.length : -1;
  const below = height - footerLines.length;
  // why: the box costs three rows; a terminal shorter than eight rows cannot
  // hold a box and any transcript, so the editor there is the single row.
  const boxed = height >= 8;
  const boxTop = boxed ? Math.max(0, below - 3) : -1;
  const inputRow = boxed ? boxTop + 1 : Math.max(0, below - 1);
  const aboveEditor = boxed ? boxTop : inputRow;
  const workingRow =
    hasText(frame.working) && aboveEditor - 1 >= 0 ? aboveEditor - 1 : -1;
  const contentBottom = workingRow >= 0 ? workingRow : aboveEditor;
  return {
    top: 0,
    contentRows: Math.max(0, contentBottom),
    inputRow,
    boxTop,
    boxed,
    workingRow,
    footerRow,
  };
}

export function buildFrame(frame: FrameInput, caps: Caps): ScreenBuffer {
  const screen = createScreen(caps.width, caps.height);
  const glyphs = frame.glyphs ?? ASCII_GLYPHS;
  const layout = layoutFor(frame, caps);
  const { top, contentRows, inputRow, boxTop, boxed, workingRow, footerRow } = layout;

  if (frame.overlayLines !== undefined) {
    if (contentRows >= 4 && caps.width >= 12) {
      const fitted = fitFramed(frame.overlayLines, caps.width - 4, contentRows - 2);
      const start = Math.max(top, contentRows - (fitted.length + 2));
      drawOverlayBox(screen, start, fitted, caps, glyphs);
    } else {
      const fitted = fitFramed(frame.overlayLines, caps.width, contentRows);
      const start = Math.max(top, contentRows - fitted.length);
      fitted.forEach((line, i) => {
        drawLine(screen, start + i, line, caps);
      });
    }
  } else {
    // Dock and panel share one rule: the header (first line) and the hint
    // (last line) are pinned; the body between them wraps to the width and
    // whatever does not fit is cut, never the hint (docs/08).
    const dockLines =
      frame.dockLines !== undefined ? fitFramed(frame.dockLines, caps.width, contentRows) : [];
    const transcriptRows = Math.max(0, contentRows - dockLines.length);
    // The transcript is wrapped before measuring: a long answer must not be
    // clipped at the right edge, and the row budget counts wrapped rows.
    const thinking: Line[] = hasText(frame.thinking)
      ? wrapped(
          frame.thinking.split("\n").map((text, index) => ({
            text: cleanInline(text),
            role: "dim" as const,
            prefix: index === 0 ? "~ " : "  ",
          })),
          caps.width,
        )
      : [];
    const streamLines = hasText(frame.streaming) ? frame.streaming.split("\n") : [];
    const streaming: Line[] = streamLines.map((text, index) => ({
      text: index === streamLines.length - 1 ? cleanInline(text) + (frame.streamingCursor ?? "") : cleanInline(text),
      role: "working" as const,
      prefix: index === 0 ? frame.streamingPrefix : "  ",
    }));
    const tail = [...wrapped(frame.lines, caps.width), ...thinking, ...wrapped(streaming, caps.width)];
    // Scrollback: offset counts rows back from the tail, clamped to the
    // history that exists so a PageUp past the top just stops.
    const maxOffset = Math.max(0, tail.length - Math.max(0, transcriptRows));
    const offset = Math.min(Math.max(0, frame.scroll ?? 0), maxOffset);
    const visible =
      transcriptRows > 0
        ? tail.slice(Math.max(0, tail.length - transcriptRows - offset), tail.length - offset)
        : [];
    const heroOnly =
      frame.lines.length > 0 && frame.lines.every((line) => line.hero === true);
    const heroDrawn =
      heroOnly &&
      offset === 0 &&
      !hasText(frame.streaming) &&
      dockLines.length === 0 &&
      drawHeroSideBySide(screen, frame.lines, caps, top, transcriptRows);
    if (!heroDrawn) {
      visible.forEach((line, i) => {
        drawLine(screen, top + i, line, caps);
      });
    }
    dockLines.forEach((line, i) => {
      drawLine(screen, top + transcriptRows + i, line, caps);
    });
  }

  if (workingRow >= 0) {
    drawWorking(screen, workingRow, frame.working ?? "", glyphs, caps, frame.spinner);
  }

  drawEditor(screen, frame, layout, glyphs, caps);

  if (footerRow >= 0) {
    if (frame.footer !== undefined && frame.footer.length > 0) {
      frame.footer.slice(0, 2).forEach((line, index) => {
        const row = footerRow + index;
        if (row >= caps.height) return;
        const style = styleFor("dim", caps);
        for (let x = 0; x < caps.width; x++) screen.writeText(x, row, " ", style);
        screen.writeText(0, row, line.slice(0, caps.width), style);
      });
    } else {
      drawFooter(screen, footerRow, frame.status ?? "", caps);
    }
  }
  return screen;
}

// One transcript-style line: a band fills its whole row with the role's
// background and pads the text one column in, the way a pi block looks; a
// plain line is just text from column zero.
const PREFIX_ROLE: Partial<Record<Role, Role>> = {
  userLine: "prompt",
  text: "accent",
  section: "accent",
  tool: "section",
  dim: "border",
  toolError: "error",
  code: "accent",
};

// The live fragment is not rendered yet: strip the markdown markers the
// committed answer removes, so streaming text reads like the block it
// becomes.
function cleanInline(text: string): string {
  return text
    .replace(/^(\s*)#{1,6}\s+/, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/\*\*([^*]+)\*\*/g, "$1")
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, "$1 ($2)");
}

function drawLine(screen: ScreenBuffer, y: number, line: Line, caps: Caps): void {
  if (y < 0 || y >= screen.height) return;
  if (line.code !== undefined) {
    drawCodeLine(screen, y, line, caps);
    return;
  }
  const style = styleFor(line.role, caps);
  if (!line.band) {
    const prefix = line.prefix ?? "";
    let shown = line.text;
    if (line.role === "section") {
      shown = shown.replace(/^(\s*)#{1,6}\s+/, "$1");
    } else if (line.role === "text") {
      shown = shown
        .replace(/^(\s*)[-*]\s+/, `$1${caps.unicode ? "\u2022" : "-"} `)
        .replace(/`([^`]+)`/g, "$1")
        .replace(/\*\*([^*]+)\*\*/g, "$1")
        .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, "$1 ($2)");
    }
    if (prefix !== "") {
      const markRole = PREFIX_ROLE[line.role];
      screen.writeText(0, y, prefix, markRole === undefined ? style : styleFor(markRole, caps));
      screen.writeText(stringWidth(prefix), y, shown, style);
    } else if (line.align === "center") {
      const x = Math.max(0, Math.floor((screen.width - stringWidth(shown)) / 2));
      screen.writeText(x, y, shown, style);
    } else {
      screen.writeText(0, y, shown, style);
    }
    return;
  }
  for (let x = 0; x < screen.width; x++) screen.writeText(x, y, " ", style);
  screen.writeText(1, y, line.text, style);
}

function drawCodeLine(screen: ScreenBuffer, y: number, line: Line, caps: Caps): void {
  const base = styleFor("code", caps);
  for (let x = 0; x < screen.width; x++) screen.writeText(x, y, " ", base);
  const prefix = line.prefix ?? "";
  let x = 0;
  if (prefix !== "") {
    const mark = styleFor("accent", caps);
    screen.writeText(0, y, prefix, {
      ...mark,
      ...(base.bg !== undefined ? { bg: base.bg } : {}),
    });
    x = stringWidth(prefix);
  }
  for (const segment of highlightLine(line.text, line.code ?? "text")) {
    const tokenStyle = { ...styleFor(segment.role, caps), ...(base.bg !== undefined ? { bg: base.bg } : {}) };
    screen.writeText(x, y, segment.text, tokenStyle);
    x += stringWidth(segment.text);
  }
}

function drawOverlayBox(
  screen: ScreenBuffer, top: number, lines: Line[], caps: Caps, glyphs: Glyphs
): void {
  const bottom = top + lines.length + 1;
  if (top < 0 || bottom >= screen.height) return;
  const border = styleFor("border", caps);
  screen.writeText(0, top, glyphs.tl, border);
  for (let x = 1; x < caps.width - 1; x++) screen.writeText(x, top, glyphs.rule, border);
  screen.writeText(caps.width - 1, top, glyphs.tr, border);
  lines.forEach((line, index) => {
    const y = top + index + 1;
    const style = styleFor(line.role, caps);
    screen.writeText(0, y, glyphs.v, border);
    if (line.band) {
      for (let x = 1; x < caps.width - 1; x++) screen.writeText(x, y, " ", style);
    }
    const shown =
      line.role === "section" ? line.text.replace(/^(\s*)#{1,6}\s+/, "$1") : line.text;
    screen.writeText(2, y, shown, style);
    screen.writeText(caps.width - 2, y, " ", line.band ? style : {});
    screen.writeText(caps.width - 1, y, glyphs.v, border);
  });
  screen.writeText(0, bottom, glyphs.bl, border);
  for (let x = 1; x < caps.width - 1; x++) screen.writeText(x, bottom, glyphs.rule, border);
  screen.writeText(caps.width - 1, bottom, glyphs.br, border);
}

// Claude Code opens with the mascot beside its facts, not above them. When
// the width fits, draw the logo and the text column side by side; narrow
// terminals keep the stacked centered hero.
function drawHeroSideBySide(
  screen: ScreenBuffer,
  lines: Line[],
  caps: Caps,
  top: number,
  rows: number,
): boolean {
  const isMascot = (role: string) => /^mascot[1-6]$/.test(role);
  const mascots = lines.filter((line) => isMascot(line.role));
  const right = lines.filter(
    (line) =>
      line.hero === true &&
      line.text !== "" &&
      !isMascot(line.role) &&
      line.role !== "border",
  );
  if (mascots.length === 0 || right.length === 0) return false;
  const leftWidth = Math.max(...mascots.map((line) => stringWidth(line.text)));
  const rightWidth = Math.max(...right.map((line) => stringWidth(line.text)));
  const gap = 4;
  const blockWidth = leftWidth + gap + rightWidth;
  const totalRows = mascots.length + 1;
  if (caps.width < 56 || blockWidth > caps.width || rows < totalRows) return false;
  const x0 = Math.max(0, Math.floor((caps.width - blockWidth) / 2));
  const y0 = top + (rows - totalRows >= 2 ? 1 : 0);
  mascots.forEach((line, i) => {
    screen.writeText(x0, y0 + i, line.text, styleFor(line.role, caps));
  });
  const rightStart = y0 + Math.max(0, Math.floor((mascots.length - right.length) / 2));
  right.forEach((line, i) => {
    screen.writeText(x0 + leftWidth + gap, rightStart + i, line.text, styleFor(line.role, caps));
  });
  const rule = lines.find((line) => line.hero === true && line.role === "border" && line.text !== "");
  if (rule !== undefined) {
    const ruleText = rule.text.slice(0, blockWidth);
    const rx = x0 + Math.floor((blockWidth - stringWidth(ruleText)) / 2);
    screen.writeText(rx, y0 + mascots.length, ruleText, styleFor("border", caps));
  }
  return true;
}

function drawWorking(
  screen: ScreenBuffer, y: number, text: string, glyphs: Glyphs, caps: Caps, spinner?: string
): void {
  const mark = spinner ?? glyphs.spinner;
  const label = `${mark} ${text}`;
  screen.writeText(0, y, mark, styleFor("accent", caps));
  screen.writeText(stringWidth(mark), y, ` ${text}`, styleFor("working", caps));
  const from = stringWidth(label) + 1;
  const hint = "esc to interrupt";
  const hintX = caps.width - hint.length - 2;
  const showHint = caps.width >= 56 && hintX > from + 1;
  const ruleEnd = showHint ? hintX - 2 : screen.width;
  const rule = styleFor("border", caps);
  for (let x = from; x < ruleEnd; x++) screen.writeText(x, y, glyphs.rule, rule);
  if (showHint) screen.writeText(hintX, y, hint, styleFor("dim", caps));
}

function drawEditor(
  screen: ScreenBuffer, frame: FrameInput, layout: FrameLayout, glyphs: Glyphs, caps: Caps
): void {
  const { inputRow, boxTop, boxed } = layout;
  const prompt = `${frame.prompt ?? ">"} `;
  const shown = frame.input.replaceAll("\n", " ");
  // The prompt mark is its own cell range with its own style, so the mark
  // reads as chrome and the draft reads as text even with color off.
  if (boxed) {
    const border = styleFor("border", caps);
    screen.writeText(0, boxTop, glyphs.tl, border);
    for (let x = 1; x < caps.width - 1; x++) screen.writeText(x, boxTop, glyphs.rule, border);
    screen.writeText(caps.width - 1, boxTop, glyphs.tr, border);

    screen.writeText(0, inputRow, glyphs.v, border);
    screen.writeText(1, inputRow, " ", styleFor("text", caps));
    screen.writeText(2, inputRow, prompt, styleFor("prompt", caps));
    screen.writeText(2 + stringWidth(prompt), inputRow, shown, styleFor("text", caps));
    for (let x = 2 + stringWidth(prompt) + stringWidth(shown); x < caps.width - 1; x++) {
      screen.writeText(x, inputRow, " ", styleFor("text", caps));
    }
    if (shown === "" && hasText(frame.placeholder)) {
      // Truncated by the box: the hint must never spill over the border.
      let hint = "";
      let hintWidth = 0;
      for (const ch of frame.placeholder) {
        const cw = charWidth(ch);
        if (2 + stringWidth(prompt) + hintWidth + cw > caps.width - 1) break;
        hint += ch;
        hintWidth += cw;
      }
      screen.writeText(2 + stringWidth(prompt), inputRow, hint, styleFor("dim", caps));
    }
    screen.writeText(caps.width - 1, inputRow, glyphs.v, border);

    screen.writeText(0, inputRow + 1, glyphs.bl, border);
    for (let x = 1; x < caps.width - 1; x++) {
      screen.writeText(x, inputRow + 1, glyphs.rule, border);
    }
    screen.writeText(caps.width - 1, inputRow + 1, glyphs.br, border);
    return;
  }
  screen.writeText(0, inputRow, prompt, styleFor("prompt", caps));
  screen.writeText(stringWidth(prompt), inputRow, shown, styleFor("text", caps));
  if (shown === "" && hasText(frame.placeholder)) {
    screen.writeText(stringWidth(prompt), inputRow, frame.placeholder, styleFor("dim", caps));
  }
}

// The footer is the status line. TAINTED is the one fact that must not blend
// into the dim text, so it is drawn in the warn style inside the same row.
function drawFooter(screen: ScreenBuffer, y: number, status: string, caps: Caps): void {
  const bar = styleFor("statusBar", caps);
  for (let x = 0; x < screen.width; x++) screen.writeText(x, y, " ", bar);
  const withBar = (style: ReturnType<typeof styleFor>) => ({
    ...style,
    ...(bar.bg !== undefined ? { bg: bar.bg } : {}),
  });
  const marker = "TAINTED";
  const index = status.indexOf(marker);
  const left = screen.width > 2 ? 1 : 0;
  const room = Math.max(0, screen.width - left - 1);
  if (index < 0) {
    screen.writeText(left, y, status.slice(0, room), bar);
  } else {
    const before = status.slice(0, index);
    screen.writeText(left, y, before, bar);
    const x = left + stringWidth(before);
    screen.writeText(x, y, marker, withBar(styleFor("warn", caps)));
    screen.writeText(x + marker.length, y, status.slice(index + marker.length), bar);
  }
  // The Claude Code footer hint, right-aligned, only when the status text left
  // room for it: a narrow phone footer keeps its facts and loses the hint.
  const hint = "? for shortcuts";
  const hintX = caps.width - hint.length - 2;
  if (caps.width >= 60 && hintX >= left + stringWidth(status) + 2) {
    screen.writeText(hintX, y, hint, withBar(styleFor("dim", caps)));
  }
}

// A framed block fits the rows it is given: header first, footer last, body
// wrapped to the width; overflow drops body rows from the end, never a footer.
export function fitFramed(lines: Line[], width: number, rows: number): Line[] {
  if (lines.length === 0 || rows <= 0) return [];
  if (lines.length <= 2) return wrapped(lines, width).slice(0, rows);
  const head = lines[0];
  const foot = lines[lines.length - 1];
  const body = wrapped(lines.slice(1, -1), width);
  return truncateDockLines([head, ...body, foot], rows);
}

// A line that starts with a marker keeps it as a hanging indent when it
// wraps: a diff row continues under its own text ("+ ..." / "  ..."), not
// under the marker, and a "- item" bullet reads as one paragraph.
function hangingMarker(text: string): string {
  if (text.length > 1 && (text[0] === "+" || text[0] === "-" || text[0] === " ")) {
    return text[0] === " " ? " " : `${text[0]} `;
  }
  return "";
}

// Every logical line in, display rows out: long lines are word-wrapped at the
// screen width, spaces preserved (layout.wrap), one row per wrapped piece.
// Band lines wrap two columns narrower because the band pads both sides.
export function wrapped(lines: Line[], width: number): Line[] {
  const out: Line[] = [];
  for (const line of lines) {
    if (line.text === "") {
      out.push(line);
      continue;
    }
    if (line.prefix !== undefined && line.prefix !== "") {
      // The mark stays on the first row; wrapped rows hang under the text.
      const markWidth = stringWidth(line.prefix);
      const { rows } = wrap(line.text, Math.max(1, width - markWidth));
      rows.forEach((piece, index) => {
        out.push({
          text: `${index === 0 ? line.prefix : " ".repeat(markWidth)}${piece}`,
          role: line.role,
          ...(line.band ? { band: true } : {}),
          ...(line.code !== undefined ? { code: line.code } : {}),
        });
      });
      continue;
    }
    const centered = line.align !== undefined ? { align: line.align } : {};
    const hero = line.hero ? { hero: true } : {};
    if (line.band) {
      const { rows } = wrap(line.text, Math.max(1, width - 2));
      for (const text of rows) out.push({ text, role: line.role, band: true });
      continue;
    }
    if (line.code !== undefined) {
      const { rows } = wrap(line.text, width);
      for (const text of rows) out.push({ text, role: line.role, code: line.code });
      continue;
    }
    const marker = line.align === "center" ? "" : hangingMarker(line.text);
    if (marker !== "") {
      const rest = line.text.slice(1).replace(/^ /, "");
      const indent = " ".repeat(marker === " " ? 1 : stringWidth(marker));
      const pieces = wrap(rest, Math.max(1, width - stringWidth(marker))).rows;
      pieces.forEach((piece, i) => {
        out.push({ text: `${i === 0 ? marker : indent}${piece}`, role: line.role });
      });
      continue;
    }
    const { rows } = wrap(line.text, width);
    for (const text of rows) out.push({ text, role: line.role, ...centered, ...hero });
  }
  return out;
}

export function cursorPosition(frame: FrameInput, caps: Caps): { x: number; y: number } {
  const layout = layoutFor(frame, caps);
  // The editor counts the cursor in code points, so slice by code points
  // too -- String.slice would split the difference on astral characters.
  const prefix = `${frame.prompt ?? ">"} `;
  const before = Array.from(frame.input).slice(0, frame.cursor).join("").replaceAll("\n", " ");
  // Inside the box the border and its padding take two columns.
  const start = layout.boxed ? 2 : 0;
  return { x: start + stringWidth(prefix) + stringWidth(before), y: layout.inputRow };
}
