// Panels: data-on-open views over the wire (docs/08-tui.md).
//
// Opening a panel is a question, and until the answer arrives the panel
// is pending and renders "not asked yet" -- the plan's name for that
// state -- instead of a blank that would look like an empty answer. Each
// panel fetches exactly one slash command when opened; the keys panel is
// static and fetches nothing. Panel state is data only: which panel is
// visible, and routing replies to the panel that asked, live in the UI
// reducer.

import { ASCII_GLYPHS, type Glyphs } from "./glyphs.ts";
import { stringWidth } from "./layout.ts";
import type { Line } from "./message.ts";
import type { WireRequest } from "./wire.ts";

export type PanelKind = "sessions" | "memory" | "identity" | "replay" | "keys";

export const PANEL_KINDS: PanelKind[] = ["sessions", "memory", "identity", "replay", "keys"];

export type PanelState = {
  kind: PanelKind;
  pending: boolean;
  rows: string[] | null;
  error: string | null;
};

const PANEL_TITLES: Record<PanelKind, string> = {
  sessions: "Sessions",
  memory: "Memory",
  identity: "Identity",
  replay: "Replay",
  keys: "Keys",
};

// The keys panel lists the bindings themselves; it is the one panel whose
// content is known before any fetch, so it never pends.
const KEY_ROWS: string[] = [
  "Ctrl+R sessions",
  "Ctrl+M memory",
  "Ctrl+I identity",
  "Ctrl+P keys (cycle)",
  "Esc close panel",
];

export function closedPanel(kind: PanelKind): PanelState {
  return { kind, pending: false, rows: null, error: null };
}

export function openPanel(kind: PanelKind): PanelState {
  if (kind === "keys") return { kind, pending: false, rows: [...KEY_ROWS], error: null };
  return { kind, pending: true, rows: null, error: null };
}

// The fetch each panel issues on open. Command names are the engine's
// slash surface; the reply's stdout is parsed by fillPanel.
export function panelRequest(kind: PanelKind): WireRequest | null {
  switch (kind) {
    case "sessions":
      return { t: "slash", command: "sessions", args: "--json" };
    case "memory":
      return { t: "slash", command: "knowledge", args: "--json" };
    case "identity":
      return { t: "slash", command: "identity", args: "--json" };
    case "replay":
      return { t: "slash", command: "replay", args: "--summary" };
    case "keys":
      return null;
  }
}

// A reply fills only the panel it answers. JSON replies become one row
// per item; anything else is shown as the lines it arrived as, because
// inventing structure the engine did not send would be a rendering lie.
export function fillPanel(panel: PanelState, stdout: string): PanelState {
  let rows: string[];
  try {
    const parsed: unknown = JSON.parse(stdout);
    if (Array.isArray(parsed)) {
      rows = parsed.map((item) => (typeof item === "string" ? item : JSON.stringify(item)));
    } else {
      rows = [JSON.stringify(parsed)];
    }
  } catch {
    rows = stdout === "" ? [] : stdout.split("\n");
  }
  return { ...panel, pending: false, rows, error: null };
}

export function failPanel(panel: PanelState, stderr: string): PanelState {
  return { ...panel, pending: false, error: stderr };
}

// A one-line rule with the title set into it: "-- Sessions (3) ------". The
// title says which panel this is and how many rows answered; the footer names
// the one key that leaves, so a panel is never a room without a door.
function ruledHeader(title: string, width: number, glyphs: Glyphs): string {
  const label = ` ${title} `;
  const room = Math.max(0, width - stringWidth(label) - 2);
  return `${glyphs.rule.repeat(2)}${label}${glyphs.rule.repeat(room)}`;
}

export function renderPanel(
  panel: PanelState, width = 40, glyphs: Glyphs = ASCII_GLYPHS
): Line[] {
  const count = panel.rows !== null ? ` (${panel.rows.length})` : "";
  const header: Line = {
    text: ruledHeader(`${PANEL_TITLES[panel.kind]}${count}`, width, glyphs),
    role: "title",
  };
  const footer: Line = { text: "Esc close", role: "dim" };
  if (panel.pending) return [header, { text: "  not asked yet", role: "dim" }, footer];
  if (panel.error !== null) return [header, { text: `  ${panel.error}`, role: "error" }, footer];
  const rows = (panel.rows ?? []).map((text) => ({ text: `  ${text}`, role: "text" as const }));
  if (rows.length === 0) return [header, { text: "  (no rows)", role: "dim" }, footer];
  return [header, ...rows, footer];
}
