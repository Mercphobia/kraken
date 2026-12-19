// Frame composition: transcript above, editor on the last row.
//
// buildFrame is a pure function of transcript lines, editor state, and
// Caps, so composition is testable at any size -- including the 40-column
// phone width where overflow mistakes actually happen. When the
// transcript overflows, the newest lines win: the reader is following the
// tail of the conversation, not its beginning.

import { createScreen, type ScreenBuffer } from "./screen.ts";
import { styleFor } from "./themes.ts";
import { stringWidth } from "./layout.ts";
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
};

export function buildFrame(frame: FrameInput, caps: Caps): ScreenBuffer {
  const screen = createScreen(caps.width, caps.height);
  const inputRow = caps.height - 1;
  // A status line only costs a row when it has something to say: a quiet
  // session keeps every row for the transcript.
  const status = frame.status ?? "";
  const statusRow = status !== "" ? caps.height - 2 : -1;
  const contentRows = status !== "" ? Math.max(0, caps.height - 2) : caps.height - 1;
  if (frame.overlayLines !== undefined) {
    frame.overlayLines.slice(0, contentRows).forEach((line, i) => {
      screen.writeText(0, i, line.text, styleFor(line.role, caps));
    });
  } else {
    const dockLines =
      frame.dockLines !== undefined ? truncateDockLines(frame.dockLines, contentRows) : [];
    const transcriptRows = contentRows - dockLines.length;
    const visible = transcriptRows > 0 ? frame.lines.slice(-transcriptRows) : [];
    visible.forEach((line, i) => {
      screen.writeText(0, i, line.text, styleFor(line.role, caps));
    });
    dockLines.forEach((line, i) => {
      screen.writeText(0, transcriptRows + i, line.text, styleFor(line.role, caps));
    });
  }
  if (statusRow >= 0 && statusRow !== inputRow) {
    screen.writeText(0, statusRow, status, styleFor("accent", caps));
  }
  // The editor is a single visual row in this milestone; newlines in a
  // multiline draft show as spaces here while the draft keeps them.
  const shown = frame.input.replaceAll("\n", " ");
  screen.writeText(0, inputRow, `> ${shown}`, styleFor("text", caps));
  return screen;
}

export function cursorPosition(frame: FrameInput, caps: Caps): { x: number; y: number } {
  // The editor counts the cursor in code points, so slice by code points
  // too -- String.slice would split the difference on astral characters.
  const before = Array.from(frame.input).slice(0, frame.cursor).join("").replaceAll("\n", " ");
  return { x: 2 + stringWidth(before), y: caps.height - 1 };
}
