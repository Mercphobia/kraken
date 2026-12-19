// UI state: one pure reducer for the whole client (docs/08-tui.md).
//
// Every transition goes through reduce; nothing mutates in place. The
// rules the milestone pins down:
// - A foreign event returns the identical state object -- not a copy that
//   merely looks equal -- so "did anything change" is a reference check.
// - Wire events never touch the editor: the draft is the user's, and a
//   turn arriving mid-sentence must not move their cursor.
// - A slash reply fills only the panel that asked for it. One panel can
//   be waiting at a time; a reply with no panel waiting is transcript
//   output, which is where typed slash commands have always gone.
// - Opening a panel pends it and emits its fetch as a send effect.

import {
  applyEvent as applyTranscriptEvent,
  createTranscript,
  type Transcript,
} from "../message.ts";
import { createEditor, type EditorState } from "../editor.ts";
import {
  closedPanel,
  failPanel,
  fillPanel,
  openPanel,
  panelRequest,
  PANEL_KINDS,
  type PanelKind,
  type PanelState,
} from "../panels.ts";
import { dockFromRequest, type DockState } from "../dock.ts";
import { createPicker, pickerNext, type PickerState } from "../picker.ts";
import type { WireEvent, WireRequest } from "../wire.ts";

export type UiState = {
  transcript: Transcript;
  editor: EditorState;
  overlay: PanelKind | null;
  panels: Record<PanelKind, PanelState>;
  dock: DockState | null;
  picker: PickerState;
  // Slash replies carry no request id, so they are matched to the panels in
  // the order the panels asked. A single slot lost every earlier question the
  // moment a second panel opened.
  pendingPanels: PanelKind[];
  // The wire's `taint` event, kept as state because the status line has to
  // keep showing it after the event has been rendered.
  tainted: boolean;
  // Status-line facts, each with a wire source: `ready` names the approval
  // mode and the isolation, a `budget` event carries what is left.
  approval: string;
  isolation: string;
  tokensLeft: number | null;
  // Header facts: which session and which model this client is attached to.
  session: string;
  model: string;
  // A turn is running: the frame draws a working line and Escape cancels.
  busy: boolean;
};

export type UiEvent =
  | WireEvent
  | { t: "ui.open-panel"; panel: PanelKind }
  | { t: "ui.close-panel" }
  | { t: "ui.cycle-picker" }
  | { t: "ui.dock-tab" }
  | { t: "ui.dock-decide"; approved: boolean };

export type ReduceOutcome = { state: UiState; send: WireRequest[] };

// The editor has its own state machine (editor.ts); this is the single
// sanctioned way its result enters the UI state, so the state shape is
// still defined in exactly one place.
export function withEditor(state: UiState, editor: EditorState): UiState {
  return { ...state, editor };
}

export function createUiState(): UiState {
  return {
    transcript: createTranscript(),
    editor: createEditor(),
    overlay: null,
    panels: {
      sessions: closedPanel("sessions"),
      memory: closedPanel("memory"),
      identity: closedPanel("identity"),
      replay: closedPanel("replay"),
      keys: closedPanel("keys"),
    },
    dock: null,
    picker: createPicker(PANEL_KINDS),
    pendingPanels: [],
    tainted: false,
    approval: "",
    isolation: "",
    tokensLeft: null,
    session: "",
    model: "",
    busy: false,
  };
}

const WIRE_KINDS = new Set([
  "ready",
  "turn.start",
  "delta",
  "tool.call",
  "tool.result",
  "approval.request",
  "turn.end",
  "error",
  "budget",
  "taint",
  "slash.result",
]);

function reduceWire(state: UiState, event: WireEvent): ReduceOutcome {
  if (event.t === "slash.result" && state.pendingPanels.length > 0) {
    const [kind, ...rest] = state.pendingPanels;
    const panel = state.panels[kind];
    const filled = event.ok
      ? fillPanel(panel, event.stdout)
      : failPanel(panel, event.stderr !== "" ? event.stderr : event.stdout);
    return {
      state: { ...state, panels: { ...state.panels, [kind]: filled }, pendingPanels: rest },
      send: [],
    };
  }
  if (event.t === "taint") {
    return {
      state: {
        ...state,
        tainted: event.on,
        transcript: applyTranscriptEvent(state.transcript, event),
      },
      send: [],
    };
  }
  if (event.t === "approval.request") {
    return {
      state: {
        ...state,
        transcript: applyTranscriptEvent(state.transcript, event),
        dock: dockFromRequest(event, []),
      },
      send: [],
    };
  }
  const transcript = applyTranscriptEvent(state.transcript, event);
  if (event.t === "turn.start") {
    return { state: { ...state, transcript, busy: true }, send: [] };
  }
  if (event.t === "turn.end") {
    return { state: { ...state, transcript, busy: false }, send: [] };
  }
  if (event.t === "ready") {
    return {
      state: {
        ...state,
        transcript,
        approval: event.approval ?? "",
        isolation: event.isolation ?? "",
        session: event.session,
        model: event.model,
      },
      send: [],
    };
  }
  if (event.t === "budget") {
    // Only the token ceiling is shown on the status line; a wall-clock or
    // tool-call stop keeps the last token figure it knows.
    const tokensLeft =
      event.kind === "tokens" && typeof event.remaining === "number"
        ? event.remaining
        : state.tokensLeft;
    return { state: { ...state, transcript, tokensLeft }, send: [] };
  }
  return { state: { ...state, transcript }, send: [] };
}

export function reduce(state: UiState, event: UiEvent | { t: string }): ReduceOutcome {
  switch (event.t) {
    case "ui.open-panel": {
      const { panel } = event as Extract<UiEvent, { t: "ui.open-panel" }>;
      const request = panelRequest(panel);
      return {
        state: {
          ...state,
          overlay: panel,
          panels: { ...state.panels, [panel]: openPanel(panel) },
          pendingPanels: request !== null ? [...state.pendingPanels, panel] : state.pendingPanels,
        },
        send: request !== null ? [request] : [],
      };
    }
    case "ui.close-panel":
      return { state: { ...state, overlay: null }, send: [] };
    case "ui.cycle-picker":
      return { state: { ...state, picker: pickerNext(state.picker) }, send: [] };
    case "ui.dock-tab":
      if (state.dock === null) return { state, send: [] };
      return { state: { ...state, dock: { ...state.dock, expanded: !state.dock.expanded } }, send: [] };
    case "ui.dock-decide": {
      if (state.dock === null) return { state, send: [] };
      const { approved } = event as Extract<UiEvent, { t: "ui.dock-decide" }>;
      return {
        state: { ...state, dock: null },
        send: [{ t: "approval", intent: approved ? "approve" : "deny", call_id: state.dock.callId }],
      };
    }
    default:
      if (WIRE_KINDS.has(event.t)) return reduceWire(state, event as WireEvent);
      return { state, send: [] }; // foreign event: the identical state
  }
}
