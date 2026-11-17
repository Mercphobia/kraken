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

import type { Line } from "./message.ts";
import type { WireEvent } from "./wire.ts";

export type DockState = {
  callId: string;
  summary: string;
  reason: string;
  diff: string[];
  expanded: boolean;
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
  };
}

export function renderDock(dock: DockState): Line[] {
  const header: Line = { text: `approval: ${dock.summary} (${dock.reason})`, role: "accent" };
  const hint: Line = {
    text: dock.expanded
      ? "Tab collapse | Alt+Y approve | Alt+N reject"
      : "Tab full diff | Alt+Y approve | Alt+N reject",
    role: "dim",
  };
  if (dock.expanded) {
    return [header, ...dock.diff.map((text) => ({ text, role: "text" as const })), hint];
  }
  const shown = dock.diff.slice(0, COLLAPSED_DIFF_LINES);
  const hidden = dock.diff.length - shown.length;
  const lines: Line[] = [header, ...shown.map((text) => ({ text, role: "text" as const }))];
  if (hidden > 0) lines.push({ text: `... ${hidden} lines hidden`, role: "dim" });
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

export function verdictHint(verdict: PinVerdict): string {
  switch (verdict) {
    case "match":
      return "matches pin";
    case "different":
      return "PIN DIFFERS";
    case "unverifiable":
      return "no pin to verify";
  }
}
