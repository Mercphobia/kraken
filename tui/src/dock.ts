// Approval dock (docs/08-tui.md): the diff an approval is about, with the
// hints that operate it.
//
// Three rules from the plan, each earned by a past failure:
// - Collapsed shows the first 12 diff lines plus a hidden count; Tab
//   expands, Tab again collapses, and the choice is never inherited by
//   the next approval.
// - When space runs out, truncation cuts diff content, never the hint --
//   an expanded dock whose "Tab collapse" scrolled off has no way back.
// - The pin verdict has three states. An absent hash is not a match.

import { ASCII_GLYPHS, type Glyphs } from "./glyphs.ts";
import type { Line } from "./message.ts";
import type { Role } from "./themes.ts";
import type { WireEvent } from "./wire.ts";

// The four answers an approval can take (Hermes parity): once, for this
// session, always (persisted where the config has a rule), or deny.
export type DockChoice = "approve" | "session" | "always" | "deny";

export const DOCK_CHOICES: DockChoice[] = ["approve", "session", "always", "deny"];

export type DockState = {
  callId: string;
  summary: string;
  reason: string;
  diff: string[];
  expanded: boolean;
  // Index into DOCK_CHOICES: 0 once, 1 session, 2 always, 3 deny.
  choice: number;
  // Seconds left before the engine's approval timeout (docs/04 rule 7), set
  // from the request's timeout_s and counted down by ui.tick. Null/undefined
  // when the engine named no timeout.
  remainingS?: number | null;
  deadlineMs?: number | null;
};

// why: 12 is the collapsed height the plan fixes -- enough of the diff to
// judge most approvals without opening the full view.
export const COLLAPSED_DIFF_LINES = 12;

type ApprovalRequest = Extract<WireEvent, { t: "approval.request" }>;

export function dockFromRequest(event: ApprovalRequest, diff: string[]): DockState {
  return {
    callId: event.call_id,
    summary: event.summary,
    reason: event.reason,
    diff,
    expanded: false,
    choice: 0,
  };
}

// Diff lines carry the same signal a patch does: additions green, deletions
// red, hunk headers accent. With color off the +/- prefix still says which.
function diffRole(text: string): Role {
  if (text.startsWith("@@")) return "accent";
  if (text.startsWith("+") && !text.startsWith("+++")) return "ok";
  if (text.startsWith("-") && !text.startsWith("---")) return "error";
  return "text";
}

export function renderDock(dock: DockState, glyphs: Glyphs = ASCII_GLYPHS): Line[] {
  // `warn`, not `accent`: a pending approval is the one thing on screen that
  // waits on the user, and it should read as such.
  const countdown = typeof dock.remainingS === "number" ? ` [${dock.remainingS}s]` : "";
  const header: Line = {
    text: `approval: ${dock.summary} (${dock.reason})${countdown}`,
    role: "warn",
  };
  const hint: Line = {
    text: dock.expanded
      ? "Tab collapse | Alt+Y approve | Alt+N reject"
      : "Tab full diff | Alt+Y approve | Alt+N reject",
    role: "dim",
  };
  const diffLine = (text: string): Line => ({ text, role: diffRole(text) });
  const labels = ["once", "session", "always", "deny"];
  const picked = labels
    .map((label, index) => (index === dock.choice ? `[${label}]` : ` ${label} `))
    .join(" ");
  const chooser: Line = { text: `  ${picked}  (o/s/a/d, Enter)`, role: "dim" };
  if (dock.expanded) {
    return [header, ...dock.diff.map(diffLine), chooser, hint];
  }
  const shown = dock.diff.slice(0, COLLAPSED_DIFF_LINES);
  const hidden = dock.diff.length - shown.length;
  const lines: Line[] = [header, ...shown.map(diffLine)];
  if (hidden > 0) lines.push({ text: `${glyphs.ellipsis} ${hidden} lines hidden`, role: "dim" });
  lines.push(chooser);
  lines.push(hint);
  return lines;
}

// Cut a rendered dock to maxRows: header first, hint last, and the diff
// content in the middle is what gives. Both survivors are structural --
// losing the header loses the question, losing the hint loses the keys.
export function truncateDockLines(lines: Line[], maxRows: number): Line[] {
  if (lines.length <= maxRows || maxRows < 2) return lines.slice(0, Math.max(0, maxRows));
  return [...lines.slice(0, maxRows - 1), lines[lines.length - 1]];
}

export type PinVerdict = "match" | "different" | "unverifiable";

export function pinVerdict(expected: string | null, actual: string | null): PinVerdict {
  if (expected === null || actual === null || expected === "" || actual === "") {
    return "unverifiable";
  }
  return expected === actual ? "match" : "different";
}

export function verdictHint(verdict: PinVerdict, glyphs: Glyphs = ASCII_GLYPHS): string {
  switch (verdict) {
    case "match":
      return `${glyphs.check} matches pin`;
    case "different":
      return `${glyphs.cross} PIN DIFFERS`;
    case "unverifiable":
      return "no pin to verify";
  }
}
