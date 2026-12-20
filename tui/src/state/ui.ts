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
import { applyKey, createEditor, type EditorState } from "../editor.ts";
import {
  closedPanel,
  failPanel,
  fillPanel,
  fuzzyPaths,
  fuzzyCommands,
  openPanel,
  panelRequest,
  PANEL_KINDS,
  type PanelKind,
  type PanelState,
  type CommandsState,
  type FilesState,
} from "../panels.ts";
import { dockFromRequest, type DockState } from "../dock.ts";
import { ASCII_GLYPHS, type Glyphs } from "../glyphs.ts";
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
  // The glyph table this client drew with; the startup block reads the logo
  // from it, so the transcript reducer needs the same table the renderer has.
  glyphs: Glyphs;
  // The `@` file picker while it is open: the filter typed into it and the
  // highlighted row. Null when the picker is closed.
  files: FilesState | null;
  // The `/` command palette while it is open.
  commands: CommandsState | null;
};

export type UiEvent =
  | WireEvent
  | { t: "ui.open-panel"; panel: PanelKind }
  | { t: "ui.files-key"; raw: string }
  | { t: "ui.commands-key"; raw: string }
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

export function createUiState(glyphs: Glyphs = ASCII_GLYPHS): UiState {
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
      files: closedPanel("files"),
      commands: closedPanel("commands"),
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
    glyphs,
    files: null,
    commands: null,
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
        transcript: applyTranscriptEvent(state.transcript, event, state.glyphs),
      },
      send: [],
    };
  }
  if (event.t === "approval.request") {
    return {
      state: {
        ...state,
        transcript: applyTranscriptEvent(state.transcript, event, state.glyphs),
        // The engine sends unified-diff lines with write/edit approvals; a
        // call with no preview sends none, and the dock stays header + hint.
        dock: dockFromRequest(event, event.diff ?? []),
      },
      send: [],
    };
  }
  const transcript = applyTranscriptEvent(state.transcript, event, state.glyphs);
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
          files: panel === "files" ? { query: "", index: 0 } : state.files,
          commands: panel === "commands" ? { query: "", index: 0 } : state.commands,
        },
        send: request !== null ? [request] : [],
      };
    }
    case "ui.close-panel":
      return { state: { ...state, overlay: null, files: null, commands: null }, send: [] };
    case "ui.commands-key": {
      const { raw } = event as Extract<UiEvent, { t: "ui.commands-key" }>;
      if (state.commands === null) return { state, send: [] };
      const filtered = fuzzyCommands(state.commands.query);
      if (raw === "\x1b[A") {
        const index = Math.max(0, state.commands.index - 1);
        return { state: { ...state, commands: { ...state.commands, index } }, send: [] };
      }
      if (raw === "\x1b[B") {
        const index = Math.min(Math.max(0, filtered.length - 1), state.commands.index + 1);
        return { state: { ...state, commands: { ...state.commands, index } }, send: [] };
      }
      if (raw === "\x7f") {
        const query = Array.from(state.commands.query).slice(0, -1).join("");
        return { state: { ...state, commands: { query, index: 0 } }, send: [] };
      }
      if (raw === "\r" || raw === "\n") {
        const chosen = filtered[Math.min(state.commands.index, Math.max(0, filtered.length - 1))];
        if (chosen === undefined) return { state, send: [] };
        // The draft holds the leading "/"; the palette inserts the name and a
        // trailing space so arguments can follow or Enter can run it as is.
        const edited = applyKey(state.editor, `${chosen.name} `);
        return {
          state: { ...withEditor(state, edited.state), overlay: null, commands: null },
          send: [],
        };
      }
      if (!raw.startsWith("\x1b") && !/[\x00-\x1f]/.test(raw)) {
        return {
          state: { ...state, commands: { query: state.commands.query + raw, index: 0 } },
          send: [],
        };
      }
      return { state, send: [] };
    }
    case "ui.files-key": {
      const { raw } = event as Extract<UiEvent, { t: "ui.files-key" }>;
      if (state.files === null) return { state, send: [] };
      const panel = state.panels.files;
      const filtered = fuzzyPaths(panel.rows ?? [], state.files.query);
      if (raw === "\x1b[A") {
        const index = Math.max(0, state.files.index - 1);
        return { state: { ...state, files: { ...state.files, index } }, send: [] };
      }
      if (raw === "\x1b[B") {
        const index = Math.min(Math.max(0, filtered.length - 1), state.files.index + 1);
        return { state: { ...state, files: { ...state.files, index } }, send: [] };
      }
      if (raw === "\x7f") {
        const query = Array.from(state.files.query).slice(0, -1).join("");
        return { state: { ...state, files: { query, index: 0 } }, send: [] };
      }
      if (raw === "\r" || raw === "\n") {
        const chosen = filtered[Math.min(state.files.index, Math.max(0, filtered.length - 1))];
        if (chosen === undefined) return { state, send: [] };
        // The draft already holds the "@"; the pick lands after it with a
        // trailing space so the next word does not glue onto the path.
        const edited = applyKey(state.editor, `${chosen} `);
        return {
          state: { ...withEditor(state, edited.state), overlay: null, files: null },
          send: [],
        };
      }
      if (!raw.startsWith("\x1b") && !/[\x00-\x1f]/.test(raw)) {
        return {
          state: { ...state, files: { query: state.files.query + raw, index: 0 } },
          send: [],
        };
      }
      return { state, send: [] };
    }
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
