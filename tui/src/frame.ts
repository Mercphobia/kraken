// Frame composition: transcript above, editor on the last row.
//
// buildFrame is a pure function of transcript lines, editor state, and
// Caps, so composition is testable at any size -- including the 40-column
// phone width where overflow mistakes actually happen. When the
// transcript overflows, the newest lines win: the reader is following the
// tail of the conversation, not its beginning.

import { createScreen, type ScreenBuffer } from "./screen.ts";
import { styleFor } from "./themes.ts";
import { stringWidth, wrap } from "./layout.ts";
import { truncateDockLines } from "./dock.ts";
import type { Caps } from "./platform.ts";
import type { Line } from "./message.ts";

export type FrameInput = {
  lines: Line[];
  input: string;
  cursor: number;
  // An open panel replaces the transcript area entirely.
  overlayLines?: Line[];
  // The approval dock sits directly above the input row; the transcript
  // keeps whatever rows the dock does not need.
  dockLines?: Line[];
  // Status line text (e.g. TAINTED). Empty means no row is spent on it.
  status?: string;
  // Top bar: session and model. Empty means no header row.
  header?: string;
  // Editor prompt mark. Defaults to ">"; the client passes the glyph table's
  // mark (which is ">" on any terminal that cannot show the unicode one).
  prompt?: string;
};

export function buildFrame(frame: FrameInput, caps: Caps): ScreenBuffer {
  const screen = createScreen(caps.width, caps.height);
  const inputRow = caps.height - 1;

  // A header costs a row only when there is one; the same rule as the status
  // line. A test that composes a frame without them gets the plain
  // transcript-above-editor layout.
  const header = frame.header ?? "";
  const top = header !== "" ? Math.min(1, caps.height - 1) : 0;
  if (header !== "") {
    screen.writeText(0, 0, header, styleFor("title", caps));
  }

  const status = frame.status ?? "";
  const statusRow = status !== "" ? caps.height - 2 : -1;
  const bottom = status !== "" ? Math.max(top, caps.height - 2) : caps.height - 1;
  const contentRows = Math.max(0, bottom - top);

  if (frame.overlayLines !== undefined) {
    // Panel rows keep their own structure: a panel carries a footer hint that
    // must stay on the last row, so rows are not re-wrapped here.
    frame.overlayLines.slice(0, contentRows).forEach((line, i) => {
      screen.writeText(0, top + i, line.text, styleFor(line.role, caps));
    });
  } else {
    // The dock is cut, never wrapped: its hint line is structural (docs/08),
    // and wrapping it would push the keys it names out of the cut.
    const dockLines =
      frame.dockLines !== undefined ? truncateDockLines(frame.dockLines, contentRows) : [];
    const transcriptRows = contentRows - dockLines.length;
    // The transcript is wrapped before measuring: a long answer must not be
    // clipped at the right edge, and the row budget counts wrapped rows.
    const transcript = wrapped(frame.lines, caps.width);
    const visible = transcriptRows > 0 ? transcript.slice(-transcriptRows) : [];
    visible.forEach((line, i) => {
      screen.writeText(0, top + i, line.text, styleFor(line.role, caps));
    });
    dockLines.forEach((line, i) => {
      screen.writeText(0, top + transcriptRows + i, line.text, styleFor(line.role, caps));
    });
  }

  if (statusRow >= 0 && statusRow !== inputRow) {
    screen.writeText(0, statusRow, status, styleFor("accent", caps));
  }

  // The editor is a single visual row in this milestone; newlines in a
  // multiline draft show as spaces here while the draft keeps them.
  const prefix = `${frame.prompt ?? ">"} `;
  const shown = frame.input.replaceAll("\n", " ");
  // The prompt mark is its own cell range with its own style, so the mark
  // reads as chrome and the draft reads as text even with color off.
  screen.writeText(0, inputRow, prefix, styleFor("prompt", caps));
  screen.writeText(stringWidth(prefix), inputRow, shown, styleFor("text", caps));
  return screen;
}

// Every logical line in, display rows out: long lines are word-wrapped at the
// screen width, spaces preserved (layout.wrap), one row per wrapped piece.
export function wrapped(lines: Line[], width: number): Line[] {
  const out: Line[] = [];
  for (const line of lines) {
    if (line.text === "") {
      out.push(line);
      continue;
    }
    const { rows } = wrap(line.text, width);
    for (const text of rows) out.push({ text, role: line.role });
  }
  return out;
}

export function cursorPosition(frame: FrameInput, caps: Caps): { x: number; y: number } {
  // The editor counts the cursor in code points, so slice by code points
  // too -- String.slice would split the difference on astral characters.
  const prefix = `${frame.prompt ?? ">"} `;
  const before = Array.from(frame.input).slice(0, frame.cursor).join("").replaceAll("\n", " ");
  return { x: stringWidth(prefix) + stringWidth(before), y: caps.height - 1 };
}
