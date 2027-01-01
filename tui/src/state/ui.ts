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
  pushLines,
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
import { DOCK_CHOICES, dockFromRequest, type DockState } from "../dock.ts";
import { ASCII_GLYPHS, type Glyphs } from "../glyphs.ts";
import { createPicker, pickerNext, type PickerState } from "../picker.ts";
import type { WireEvent, WireRequest } from "../wire.ts";

// why: docs/04 rule 6 fixes no number, only that an unanswered slash must end
// in a non-fatal error; ten seconds is far longer than a local slash reply
// (sub-second) and short enough that waiting ends before a person wonders
export const PANEL_TIMEOUT_MS = 10_000;

// how many transcript rows one PageUp/PageDown press moves
export const SCROLL_ROWS = 8;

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
  // Header facts: which session and which model this client is attached to,
  // and the engine version the ready event named.
  session: string;
  model: string;
  version: string;
  // pi's thinking level (/thinking): drawn in the footer beside the model.
  thinking: string;
  // USD per million tokens from the engine (0: unset, no money drawn).
  costIn: number;
  costOut: number;
  // Rows scrolled back from the transcript tail (PageUp/PageDown, Shift+
  // Up/Down). 0 follows the tail; reset by scrolling back to the bottom.
  scroll: number;
  // Token usage summed over the session from turn.end events: the pi footer's
  // up (prompt) / down (completion) / R (cache read) / W (cache write) and
  // tool call count.
  usage: { prompt: number; completion: number; cacheRead: number; cacheWrite: number; toolCalls: number };
  // The token budget ceiling from the last token budget event (0: unknown).
  tokensLimit: number | null;
  // pi's app.tools.expand: tool output and thinking show a short summary
  // until this is true (Ctrl+O).
  expanded: boolean;
  // Image files attached with /image: sent with the next prompt (up to 4,
  // the engine's per-prompt cap), then cleared.
  attachments: string[];
  // An open question from the clarify tool: the dock shows it and the
  // editor's next submit answers it instead of sending a prompt.
  question: { id: string; question: string; choices: string[]; secret: boolean } | null;
  // A turn is running: the frame draws a working line and Escape cancels.
  busy: boolean;
  // When the running turn started, on the reducer's clock -- the working
  // line counts elapsed seconds from it. Null when no turn is running, and
  // also until the first tick arms a turn that started before the clock did.
  busySince: number | null;
  // The glyph table this client drew with; the startup block reads the logo
  // from it, so the transcript reducer needs the same table the renderer has.
  glyphs: Glyphs;
  // The `@` file picker while it is open: the filter typed into it and the
  // highlighted row. Null when the picker is closed.
  files: FilesState | null;
  // The `/` command palette while it is open.
  commands: CommandsState | null;
  // The model picker while it is open: the filter typed into it and the
  // highlighted row (same shape as the file picker it mirrors).
  models: FilesState | null;
  // The client's clock, advanced by `ui.tick` events (tests inject the time).
  // Timeouts are decided in the reducer from this, never from Date.now().
  now: number;
  // When each waiting panel's reply is due; a missing entry means the panel
  // was opened before the clock had a value, so no deadline was armed.
  panelDeadlines: Partial<Record<PanelKind, number>>;
};

export type UiEvent =
  | WireEvent
  | { t: "ui.open-panel"; panel: PanelKind }
  | { t: "ui.files-key"; raw: string }
  | { t: "ui.commands-key"; raw: string }
  | { t: "ui.models-key"; raw: string }
  | { t: "ui.close-panel" }
  | { t: "ui.cycle-picker" }
  | { t: "ui.cycle-approval" }
  | { t: "ui.dock-tab" }
  | { t: "ui.dock-decide"; approved: boolean }
  | { t: "ui.dock-move"; delta: number }
  | { t: "ui.dock-pick"; intent: "approve" | "deny" | "session" | "always" }
  | { t: "ui.queued"; text: string }
  | { t: "ui.question-answer"; text: string }
  | { t: "ui.toggle-expand" }
  | { t: "ui.attach"; path: string }
  | { t: "ui.attachments-cleared" }
  | { t: "ui.note"; text: string }
  | { t: "ui.scroll"; delta: number }
  | { t: "ui.tick"; now: number };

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
      todo: closedPanel("todo"),
      agents: closedPanel("agents"),
      models: closedPanel("models"),
      tools: closedPanel("tools"),
      skills: closedPanel("skills"),
      plugins: closedPanel("plugins"),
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
    version: "",
    thinking: "off",
    costIn: 0,
    costOut: 0,
    scroll: 0,
    expanded: false,
    usage: { prompt: 0, completion: 0, cacheRead: 0, cacheWrite: 0, toolCalls: 0 },
    tokensLimit: null,
    attachments: [],
    question: null,
    busy: false,
    busySince: null,
    glyphs,
    files: null,
    commands: null,
    models: null,
    now: 0,
    panelDeadlines: {},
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
  "session.switched",
  "question.request",
  "settings",
]);

function reduceWire(state: UiState, event: WireEvent): ReduceOutcome {
  if (event.t === "slash.result" && state.pendingPanels.length > 0) {
    const [kind, ...rest] = state.pendingPanels;
    const panel = state.panels[kind];
    const filled = event.ok
      ? fillPanel(panel, event.stdout)
      : failPanel(panel, event.stderr !== "" ? event.stderr : event.stdout);
    const deadlines = { ...state.panelDeadlines };
    delete deadlines[kind];
    return {
      state: {
        ...state,
        panels: { ...state.panels, [kind]: filled },
        pendingPanels: rest,
        panelDeadlines: deadlines,
      },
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
    // The engine sends unified-diff lines with write/edit approvals; a call
    // with no preview sends none, and the dock stays header + hint. The
    // timeout the engine will enforce is drawn as a countdown (docs/04 rule 7).
    const dock = dockFromRequest(event, event.diff ?? []);
    const timeoutS = typeof event.timeout_s === "number" ? event.timeout_s : null;
    dock.remainingS = timeoutS;
    dock.deadlineMs = timeoutS !== null && state.now > 0 ? state.now + timeoutS * 1000 : null;
    return {
      state: {
        ...state,
        transcript: applyTranscriptEvent(state.transcript, event, state.glyphs),
        dock,
      },
      send: [],
    };
  }
  const transcript = applyTranscriptEvent(state.transcript, event, state.glyphs);
  if (event.t === "turn.start") {
    return {
      state: { ...state, transcript, busy: true, busySince: state.now > 0 ? state.now : null },
      send: [],
    };
  }
  if (event.t === "turn.end") {
    const add = (value: number | undefined): number => (typeof value === "number" ? value : 0);
    const usage = {
      prompt: state.usage.prompt + add(event.prompt_tokens),
      completion: state.usage.completion + add(event.completion_tokens),
      cacheRead: state.usage.cacheRead + add(event.cache_read_tokens),
      cacheWrite: state.usage.cacheWrite + add(event.cache_write_tokens),
      toolCalls: state.usage.toolCalls + add(event.tool_calls),
    };
    return { state: { ...state, transcript, busy: false, busySince: null, usage }, send: [] };
  }
  if (event.t === "question.request") {
    const choices = event.choices !== undefined ? event.choices : [];
    return {
      state: {
        ...state,
        transcript,
        question: {
          id: event.id,
          question: event.question,
          choices,
          secret: event.secret === true,
        },
      },
      send: [],
    };
  }
  if (event.t === "settings") {
    return { state: { ...state, transcript, thinking: event.thinking }, send: [] };
  }
  if (event.t === "session.switched") {
    return {
      state: {
        ...state,
        transcript,
        session: event.session,
        ...(event.model !== undefined ? { model: event.model } : {}),
        ...(event.cleared === true ? { scroll: 0 } : {}),
      },
      send: [],
    };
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
        version: event.version,
        ...(typeof event.thinking === "string" && event.thinking !== ""
          ? { thinking: event.thinking }
          : {}),
        costIn: typeof event.cost_input_per_m === "number" ? event.cost_input_per_m : state.costIn,
        costOut:
          typeof event.cost_output_per_m === "number" ? event.cost_output_per_m : state.costOut,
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
    const tokensLimit =
      event.kind === "tokens" && typeof event.limit === "number" && event.limit > 0
        ? event.limit
        : state.tokensLimit;
    return { state: { ...state, transcript, tokensLeft, tokensLimit }, send: [] };
  }
  return { state: { ...state, transcript }, send: [] };
}

export function reduce(
  state: UiState,
  event: UiEvent | { t: string; [key: string]: unknown },
): ReduceOutcome {
  switch (event.t) {
    case "ui.open-panel": {
      const { panel } = event as Extract<UiEvent, { t: "ui.open-panel" }>;
      const request = panelRequest(panel);
      const deadline = request !== null && state.now > 0 ? state.now + PANEL_TIMEOUT_MS : null;
      return {
        state: {
          ...state,
          overlay: panel,
          panels: { ...state.panels, [panel]: openPanel(panel) },
          pendingPanels: request !== null ? [...state.pendingPanels, panel] : state.pendingPanels,
          panelDeadlines:
            deadline !== null
              ? { ...state.panelDeadlines, [panel]: deadline }
              : state.panelDeadlines,
          files: panel === "files" ? { query: "", index: 0 } : state.files,
          commands: panel === "commands" ? { query: "", index: 0 } : state.commands,
          models: panel === "models" ? { query: "", index: 0 } : state.models,
        },
        send: request !== null ? [request] : [],
      };
    }
    case "ui.close-panel":
      return {
        state: { ...state, overlay: null, files: null, commands: null, models: null },
        send: [],
      };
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
        const edited = applyKey(state.editor, "\x7f").state;
        if (state.commands.query === "") {
          return {
            state: { ...withEditor(state, edited), overlay: null, commands: null },
            send: [],
          };
        }
        const text = edited.text.startsWith("/") ? edited.text.slice(1) : edited.text;
        return {
          state: { ...withEditor(state, edited), commands: { query: text, index: 0 } },
          send: [],
        };
      }
      if (raw === "\r" || raw === "\n") {
        const chosen = filtered[Math.min(state.commands.index, Math.max(0, filtered.length - 1))];
        if (chosen === undefined) return { state, send: [] };
        if (chosen.name === "model") {
          // `/model` with no arguments is the picker: clear the typed draft
          // and open the fetched model list instead of asking for a name.
          const cleared: EditorState = { ...state.editor, text: "", cursor: 0, histIndex: null };
          const base: UiState = { ...withEditor(state, cleared), overlay: null, commands: null };
          return reduce(base, { t: "ui.open-panel", panel: "models" });
        }
        const typed = state.editor.text.trim();
        if (state.commands.query !== "" && typed === `/${chosen.name}`) {
          const cleared = applyKey(state.editor, "\r").state;
          const request: WireRequest = { t: "slash", command: chosen.name, args: "" };
          return {
            state: { ...withEditor(state, cleared), overlay: null, commands: null },
            send: [request],
          };
        }
        // Replace the typed "/prefix" with the picked "/name " so arguments
        // can follow and Enter can run it as is.
        const text = `/${chosen.name} `;
        const editor = { ...state.editor, text, cursor: Array.from(text).length };
        return {
          state: { ...withEditor(state, editor), overlay: null, commands: null },
          send: [],
        };
      }
      if (raw === " ") {
        // A space ends the command name; hide suggestions and let the editor
        // take the arguments normally.
        const edited = applyKey(state.editor, raw).state;
        return {
          state: { ...withEditor(state, edited), overlay: null, commands: null },
          send: [],
        };
      }
      if (!raw.startsWith("\x1b") && !/[^\x20-\x7e]/.test(raw)) {
        const edited = applyKey(state.editor, raw).state;
        const text = edited.text.startsWith("/") ? edited.text.slice(1) : state.commands.query + raw;
        return {
          state: { ...withEditor(state, edited), commands: { query: text, index: 0 } },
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
    case "ui.models-key": {
      const { raw } = event as Extract<UiEvent, { t: "ui.models-key" }>;
      if (state.models === null) return { state, send: [] };
      const panel = state.panels.models;
      const filtered = fuzzyPaths(panel.rows ?? [], state.models.query);
      if (raw === "\x1b[A") {
        const index = Math.max(0, state.models.index - 1);
        return { state: { ...state, models: { ...state.models, index } }, send: [] };
      }
      if (raw === "\x1b[B") {
        const index = Math.min(Math.max(0, filtered.length - 1), state.models.index + 1);
        return { state: { ...state, models: { ...state.models, index } }, send: [] };
      }
      if (raw === "\x7f") {
        const query = Array.from(state.models.query).slice(0, -1).join("");
        return { state: { ...state, models: { query, index: 0 } }, send: [] };
      }
      if (raw === "\r" || raw === "\n") {
        const chosen = filtered[Math.min(state.models.index, Math.max(0, filtered.length - 1))];
        if (chosen === undefined) return { state, send: [] };
        // The pick runs the same `/model <name>` slash a typed switch takes,
        // right away: pi's selectors act on Enter instead of filling the
        // editor for a second Enter.
        const editor = { ...state.editor, text: "", cursor: 0 };
        return {
          state: { ...withEditor(state, editor), overlay: null, models: null },
          send: [{ t: "slash", command: "model", args: chosen }],
        };
      }
      if (!raw.startsWith("\x1b") && !/[\x00-\x1f]/.test(raw)) {
        return {
          state: { ...state, models: { query: state.models.query + raw, index: 0 } },
          send: [],
        };
      }
      return { state, send: [] };
    }
    case "ui.attach": {
      const path = (event as Extract<UiEvent, { t: "ui.attach" }>).path;
      if (state.attachments.length >= 4 || state.attachments.includes(path)) {
        return { state, send: [] };
      }
      return { state: { ...state, attachments: [...state.attachments, path] }, send: [] };
    }
    case "ui.attachments-cleared":
      return { state: { ...state, attachments: [] }, send: [] };
    case "ui.note": {
      const { text } = event as Extract<UiEvent, { t: "ui.note" }>;
      return {
        state: { ...state, transcript: { ...state.transcript, lines: pushLines(state.transcript, text, "dim") } },
        send: [],
      };
    }
    case "ui.toggle-expand":
      return { state: { ...state, expanded: !state.expanded }, send: [] };
    case "ui.question-answer": {
      if (state.question === null) return { state, send: [] };
      const { text } = event as Extract<UiEvent, { t: "ui.question-answer" }>;
      const question = state.question;
      return {
        state: { ...state, question: null },
        send: [{ t: "question", id: question.id, answer: text }],
      };
    }
    case "ui.scroll": {
      const { delta } = event as Extract<UiEvent, { t: "ui.scroll" }>;
      // delta -1 is "back in time" (PageUp), +1 returns to the tail.
      const scroll = Math.max(0, state.scroll - delta * SCROLL_ROWS);
      if (scroll === state.scroll) return { state, send: [] };
      return { state: { ...state, scroll }, send: [] };
    }
    case "ui.tick": {
      const { now } = event as Extract<UiEvent, { t: "ui.tick" }>;
      let next: UiState = { ...state, now };
      // A turn that started before the clock had a value could not arm its
      // start time; the first tick is the earliest honest moment to do it.
      if (next.busy && next.busySince === null) {
        next = { ...next, busySince: now };
      }
      if (next.dock !== null) {
        const dock = { ...next.dock };
        if (dock.deadlineMs == null && typeof dock.remainingS === "number") {
          dock.deadlineMs = now + dock.remainingS * 1000;
        }
        if (typeof dock.deadlineMs === "number") {
          const remainingS = Math.max(0, Math.ceil((dock.deadlineMs - now) / 1000));
          if (remainingS <= 0) {
            // The engine denies the call at the same moment; the dock cannot
            // stay open on a question nobody can answer any more.
            next = {
              ...next,
              dock: null,
              transcript: {
                ...next.transcript,
                lines: pushLines(
                  next.transcript,
                  "approval timed out; the call was denied",
                  "warn",
                ),
              },
            };
          } else {
            dock.remainingS = remainingS;
            next = { ...next, dock };
          }
        }
      }
      if (next.pendingPanels.length > 0) {
        let panels = next.panels;
        let pending = next.pendingPanels;
        const deadlines = { ...next.panelDeadlines };
        let changed = false;
        for (const kind of next.pendingPanels) {
          const deadline = deadlines[kind];
          if (deadline === undefined || now < deadline) continue;
          panels = {
            ...panels,
            [kind]: failPanel(panels[kind], `no answer in ${Math.round(PANEL_TIMEOUT_MS / 1000)}s`),
          };
          pending = pending.filter((item) => item !== kind);
          delete deadlines[kind];
          changed = true;
        }
        if (changed) next = { ...next, panels, pendingPanels: pending, panelDeadlines: deadlines };
      }
      return { state: next, send: [] };
    }
    case "ui.cycle-picker":
      return { state: { ...state, picker: pickerNext(state.picker) }, send: [] };
    case "ui.cycle-approval": {
      const order = ["ask", "auto", "wild", "plan"] as const;
      const current = (order as readonly string[]).includes(state.approval)
        ? state.approval
        : "ask";
      const index = order.indexOf(current as (typeof order)[number]);
      const next = order[(index + 1) % order.length];
      return {
        state: { ...state, approval: next },
        send: [{ t: "slash", command: "mode", args: next }],
      };
    }
    case "ui.dock-tab":
      if (state.dock === null) return { state, send: [] };
      return { state: { ...state, dock: { ...state.dock, expanded: !state.dock.expanded } }, send: [] };
    case "ui.dock-move": {
      if (state.dock === null) return { state, send: [] };
      const { delta } = event as Extract<UiEvent, { t: "ui.dock-move" }>;
      const count = DOCK_CHOICES.length;
      const choice = (state.dock.choice + delta + count) % count;
      return { state: { ...state, dock: { ...state.dock, choice } }, send: [] };
    }
    case "ui.dock-pick": {
      if (state.dock === null) return { state, send: [] };
      const { intent } = event as Extract<UiEvent, { t: "ui.dock-pick" }>;
      return {
        state: { ...state, dock: null },
        send: [{ t: "approval", intent, call_id: state.dock.callId }],
      };
    }
    case "ui.dock-decide": {
      if (state.dock === null) return { state, send: [] };
      const { approved } = event as Extract<UiEvent, { t: "ui.dock-decide" }>;
      return {
        state: { ...state, dock: null },
        send: [{ t: "approval", intent: approved ? "approve" : "deny", call_id: state.dock.callId }],
      };
    }
    case "ui.queued": {
      // A prompt sent while a turn is running waits in the engine's inbox;
      // the transcript says so instead of the message looking ignored. One
      // line: the first line of the prompt, cut at 60 columns.
      const { text } = event as Extract<UiEvent, { t: "ui.queued" }>;
      const first = text.split("\n")[0].slice(0, 60);
      return {
        state: {
          ...state,
          transcript: {
            ...state.transcript,
            lines: pushLines(state.transcript, `queued: ${first}`, "dim"),
          },
        },
        send: [],
      };
    }
    default:
      if (WIRE_KINDS.has(event.t)) return reduceWire(state, event as WireEvent);
      return { state, send: [] }; // foreign event: the identical state
  }
}
