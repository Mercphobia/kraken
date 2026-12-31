// Editor: a pure key-driven state machine for the input line.
//
// Keys arrive as the raw sequences a terminal sends (docs/08-tui.md lists
// the accepted forms, including the three byte shapes Ctrl+Backspace
// takes). The machine answers with new state plus two signals: submitted
// text on Enter, and an exit request when Ctrl+C meets an empty line -- or
// when Ctrl+D is pressed. With a draft present, Ctrl+C only clears it.
// Cursor positions count code points, so an astral character is one step.

export type EditorState = {
  text: string;
  cursor: number;
  history: string[];
  // Index into history while navigating, null when editing fresh text.
  histIndex: number | null;
  // The in-progress text saved when history navigation began.
  draft: string;
  // Snapshot stacks for Ctrl+Z / Ctrl+Y. Every edit records the text it
  // replaced; undo moves the current text onto the redo stack.
  undo: string[];
  redo: string[];
};

export type KeyResult = {
  state: EditorState;
  submitted: string | null;
  exitRequested: boolean;
};

// why: 100 snapshots is deep enough for a forgot-something session and
// small enough that a long draft's copies do not pile up in memory.
export const UNDO_LIMIT = 100;

export function createEditor(): EditorState {
  return { text: "", cursor: 0, history: [], histIndex: null, draft: "", undo: [], redo: [] };
}

function result(state: EditorState, submitted: string | null = null, exitRequested = false): KeyResult {
  return { state, submitted, exitRequested };
}

function charsOf(text: string): string[] {
  return Array.from(text);
}

function withText(state: EditorState, chars: string[], cursor: number): EditorState {
  return { ...state, text: chars.join(""), cursor };
}

function insert(state: EditorState, text: string): EditorState {
  const chars = charsOf(state.text);
  const inserted = charsOf(text);
  chars.splice(state.cursor, 0, ...inserted);
  return withText(state, chars, state.cursor + inserted.length);
}

function backspace(state: EditorState): EditorState {
  if (state.cursor === 0) return state;
  const chars = charsOf(state.text);
  chars.splice(state.cursor - 1, 1);
  return withText(state, chars, state.cursor - 1);
}

function deleteForward(state: EditorState): EditorState {
  const chars = charsOf(state.text);
  if (state.cursor >= chars.length) return state;
  chars.splice(state.cursor, 1);
  return withText(state, chars, state.cursor);
}

// Word deletion eats trailing spaces first, then the word itself, so
// repeated presses walk word by word instead of stopping at every gap.
function deleteWordBack(state: EditorState): EditorState {
  const chars = charsOf(state.text);
  let start = state.cursor;
  while (start > 0 && chars[start - 1] === " ") start--;
  while (start > 0 && chars[start - 1] !== " ") start--;
  chars.splice(start, state.cursor - start);
  return withText(state, chars, start);
}

function deleteWordForward(state: EditorState): EditorState {
  const chars = charsOf(state.text);
  let end = state.cursor;
  while (end < chars.length && chars[end] === " ") end++;
  while (end < chars.length && chars[end] !== " ") end++;
  chars.splice(state.cursor, end - state.cursor);
  return withText(state, chars, state.cursor);
}

function wordLeft(state: EditorState): EditorState {
  const chars = charsOf(state.text);
  let at = state.cursor;
  while (at > 0 && chars[at - 1] === " ") at--;
  while (at > 0 && chars[at - 1] !== " ") at--;
  return { ...state, cursor: at };
}

function wordRight(state: EditorState): EditorState {
  const chars = charsOf(state.text);
  let at = state.cursor;
  while (at < chars.length && chars[at] === " ") at++;
  while (at < chars.length && chars[at] !== " ") at++;
  return { ...state, cursor: at };
}

function deleteToStart(state: EditorState): EditorState {
  const chars = charsOf(state.text);
  chars.splice(0, state.cursor);
  return withText(state, chars, 0);
}

function deleteToEnd(state: EditorState): EditorState {
  const chars = charsOf(state.text);
  chars.splice(state.cursor);
  return withText(state, chars, state.cursor);
}

function historyUp(state: EditorState): EditorState {
  if (state.history.length === 0) return state;
  const histIndex =
    state.histIndex === null ? state.history.length - 1 : Math.max(0, state.histIndex - 1);
  const draft = state.histIndex === null ? state.text : state.draft;
  const text = state.history[histIndex];
  return { ...state, text, cursor: charsOf(text).length, histIndex, draft };
}

function historyDown(state: EditorState): EditorState {
  if (state.histIndex === null) return state;
  if (state.histIndex < state.history.length - 1) {
    const histIndex = state.histIndex + 1;
    const text = state.history[histIndex];
    return { ...state, text, cursor: charsOf(text).length, histIndex };
  }
  return { ...state, text: state.draft, cursor: charsOf(state.draft).length, histIndex: null };
}

function undo(state: EditorState): EditorState {
  if (state.undo.length === 0) return state;
  const previous = state.undo[state.undo.length - 1];
  return {
    ...state,
    text: previous,
    cursor: charsOf(previous).length,
    histIndex: null,
    undo: state.undo.slice(0, -1),
    redo: [...state.redo, state.text],
  };
}

function redo(state: EditorState): EditorState {
  if (state.redo.length === 0) return state;
  const next = state.redo[state.redo.length - 1];
  return {
    ...state,
    text: next,
    cursor: charsOf(next).length,
    histIndex: null,
    undo: [...state.undo, state.text],
    redo: state.redo.slice(0, -1),
  };
}

function enter(state: EditorState): KeyResult {
  // A trailing backslash is the multiline escape (docs/08-tui.md): it
  // becomes a newline in the draft and nothing is submitted yet.
  if (state.text.endsWith("\\")) {
    const chars = charsOf(state.text);
    chars.splice(chars.length - 1, 1, "\n");
    return result(withText({ ...state, histIndex: null }, chars, chars.length));
  }
  const submitted = state.text;
  const history =
    submitted !== "" && state.history[state.history.length - 1] !== submitted
      ? [...state.history, submitted]
      : state.history;
  return result(
    { text: "", cursor: 0, history, histIndex: null, draft: "", undo: [], redo: [] },
    submitted,
  );
}

function ctrlC(state: EditorState): KeyResult {
  if (state.text !== "") {
    return result({ ...state, text: "", cursor: 0, histIndex: null, draft: "" });
  }
  return result(state, null, true);
}

function applyRaw(state: EditorState, key: string): KeyResult {
  switch (key) {
    case "\r":
    case "\n":
      return enter(state);
    case "\x03":
      return ctrlC(state);
    case "\x04": // Ctrl+D: exit
      return result(state, null, true);
    case "\x1a": // Ctrl+Z
      return result(undo(state));
    case "\x19": // Ctrl+Y
      return result(redo(state));
    // Shift+Enter (CSI u 13;2) and Alt+Enter (ESC CR / CSI u 13;3): a newline
    // in the draft, the same job the backslash escape does.
    case "\x1b[13;2u":
    case "\x1b[13;3u":
    case "\x1b\r":
      return result(insert(state, "\n"));
    case "\x7f":
      return result(backspace(state));
    case "\x08": // Ctrl+Backspace, byte form
    case "\x17": // Ctrl+W
    case "\x1b[3;5~": // Ctrl+Backspace, CSI form
      return result(deleteWordBack(state));
    case "\x1b[3;3~": // Alt+Delete: delete the next word
      return result(deleteWordForward(state));
    case "\x1b[3~":
      return result(deleteForward(state));
    case "\x01": // Ctrl+A
    case "\x1b[H":
      return result({ ...state, cursor: 0 });
    case "\x05": // Ctrl+E
    case "\x1b[F":
      return result({ ...state, cursor: charsOf(state.text).length });
    case "\x15": // Ctrl+U
      return result(deleteToStart(state));
    case "\x0b": // Ctrl+K
      return result(deleteToEnd(state));
    case "\x1b[D":
      return result({ ...state, cursor: Math.max(0, state.cursor - 1) });
    case "\x1b[C":
      return result({ ...state, cursor: Math.min(charsOf(state.text).length, state.cursor + 1) });
    case "\x1b[1;5D": // Ctrl+Left
    case "\x1b[1;3D": // Alt+Left
    case "\x1bb": // Meta+B
      return result(wordLeft(state));
    case "\x1b[1;5C": // Ctrl+Right
    case "\x1b[1;3C": // Alt+Right
    case "\x1bf": // Meta+F
      return result(wordRight(state));
    case "\x1b[A":
      return result(historyUp(state));
    case "\x1b[B":
      return result(historyDown(state));
    default:
      // Anything else that is printable text is an insertion (this is
      // also how a paste arrives); unknown escape sequences are ignored.
      if (!key.includes("\x1b") && !/[\x00-\x1f]/.test(key)) return result(insert(state, key));
      return result(state);
  }
}

export function applyKey(state: EditorState, key: string): KeyResult {
  const next = applyRaw(state, key);
  if (next.state.text === state.text) return next;
  // Undo/redo move between snapshots themselves; every other edit records
  // the text it replaced so Ctrl+Z can walk back through it.
  if (key === "\x1a" || key === "\x19") return next;
  const kept = state.undo.slice(-(UNDO_LIMIT - 1));
  return {
    ...next,
    state: { ...next.state, undo: [...kept, state.text], redo: [] },
  };
}
