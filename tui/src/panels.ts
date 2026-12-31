// Panels: data-on-open views over the wire (docs/08-tui.md).
//
// Opening a panel is a question, and until the answer arrives the panel
// is pending and renders "not asked yet" -- the plan's name for that
// state -- instead of a blank that would look like an empty answer. Each
// panel fetches exactly one slash command when opened; the keys panel is
// static and fetches nothing. Panel state is data only: which panel is
// visible, and routing replies to the panel that asked, live in the UI
// reducer.

import type { Line } from "./message.ts";
import type { WireRequest } from "./wire.ts";

export type PanelKind =
  | "sessions"
  | "memory"
  | "identity"
  | "replay"
  | "keys"
  | "files"
  | "commands"
  | "todo"
  | "agents"
  | "models"
  | "tools"
  | "skills"
  | "plugins";

export const PANEL_KINDS: PanelKind[] = [
  "sessions",
  "memory",
  "identity",
  "replay",
  "keys",
  "files",
  "commands",
  "todo",
  "agents",
  "models",
  "tools",
  "skills",
  "plugins",
];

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
  files: "Files",
  commands: "Commands",
  todo: "Tasks",
  agents: "Agents",
  models: "Models",
  tools: "Tools",
  skills: "Skills",
  plugins: "Plugins",
};

// The `/` palette: the slash commands the engine actually answers (server
// _slash), with the one-line description the palette shows next to each.
// `files` and `shell` are here too: shell is what `!` sends,.
export type CommandSpec = { name: string; description: string };

export const COMMANDS: CommandSpec[] = [
  { name: "sessions", description: "list sessions" },
  { name: "knowledge", description: "learned claims (--all, --retract <id>)" },
  { name: "identity", description: "show the pinned identity" },
  { name: "replay", description: "summary of this session's journal" },
  { name: "recall", description: "search past sessions' journals: recall <query>" },
  { name: "find", description: "search this session's journal: find <query>" },
  { name: "todo", description: "task list: todo [list|add <text>|done <id>|clear]" },
  { name: "compact", description: "window, threshold, compaction count" },
  { name: "verify", description: "check the journal chain and anchor" },
  { name: "usage", description: "tokens and tool calls (--json)" },
  { name: "doctor", description: "platform, config, provider, harness" },
  { name: "config", description: "resolved config, no secrets" },
  { name: "untaint", description: "clear the taint flag" },
  { name: "rename", description: "name this session: rename <name>" },
  { name: "delete", description: "tombstone a session: delete <session>" },
  { name: "anchor", description: "is the journal head signed?" },
  { name: "shell", description: "run a command: shell <cmd>" },
  { name: "files", description: "pick a workspace file into the draft" },
  { name: "providers", description: "provider chain: list|presets|add|remove" },
  { name: "provider", description: "switch active provider: provider <name>" },
  { name: "mcp", description: "list MCP servers and their tools" },
  { name: "allow", description: "allow an exact shell command: allow <cmd>" },
  { name: "mode", description: "approval mode: mode ask|auto|wild|plan" },
  { name: "image", description: "attach an image: image <path> [prompt]" },
  { name: "undo", description: "restore the newest checkpoint" },
  { name: "init", description: "write the workspace AGENTS.md skeleton" },
  { name: "theme", description: "switch theme: theme ungu|laut|api|toxic|pink" },
  { name: "model", description: "switch model: pick from the list or model <name>" },
  { name: "agents", description: "delegated child turns in this session" },
  { name: "tools", description: "tools the harness exposes in this session" },
  { name: "clear", description: "start a fresh session in place" },
  { name: "resume", description: "switch to a saved session: resume <session>" },
  { name: "skills", description: "installed skills (kraken skills install)" },
  { name: "plugins", description: "installed plugins" },
  { name: "rewind", description: "fork back to an earlier turn: rewind [turns]" },
  { name: "commands", description: "list custom commands in .kraken/commands/" },
  { name: "map", description: "workspace file map with symbols" },
  { name: "git", description: "git status or diff: git status|diff [--staged]" },
  { name: "worktree", description: "session worktrees: list|create <id>|remove <id>" },
];

// The `/` palette rides on the commands panel the way the `@` picker rides on
// the files panel: the filter typed so far and the highlighted row.
export type CommandsState = { query: string; index: number };

// The `@` picker: the filter typed so far and the highlighted row. It rides
// on the files panel (which owns the fetched list) and is null while closed.
export type FilesState = { query: string; index: number };

// The keys panel lists the bindings themselves; it is the one panel whose
// content is known before any fetch, so it never pends.
const KEY_ROWS: string[] = [
  "Ctrl+R sessions",
  "Ctrl+M memory",
  "Ctrl+I identity",
  "Ctrl+T tasks",
  "Ctrl+G agents",
  "Shift+Tab mode",
  "Ctrl+P keys (cycle)",
  "? shortcuts (empty draft)",
  "! command   run a shell command",
  "@           pick a file into the draft",
  "/           command palette",
  "Esc interrupt (turn running)",
  "Esc close panel",
];

export function closedPanel(kind: PanelKind): PanelState {
  return { kind, pending: false, rows: null, error: null };
}

export function openPanel(kind: PanelKind): PanelState {
  if (kind === "keys") return { kind, pending: false, rows: [...KEY_ROWS], error: null };
  if (kind === "commands") {
    return { kind, pending: false, rows: COMMANDS.map((command) => command.name), error: null };
  }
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
    case "files":
      return { t: "slash", command: "files", args: "" };
    case "todo":
      return { t: "slash", command: "todo", args: "list" };
    case "agents":
      return { t: "slash", command: "agents", args: "--json" };
    case "models":
      return { t: "slash", command: "model", args: "--json" };
    case "tools":
      return { t: "slash", command: "tools", args: "--json" };
    case "skills":
      return { t: "slash", command: "skills", args: "--json" };
    case "plugins":
      return { t: "slash", command: "plugins", args: "--json" };
    case "keys":
    case "commands":
      return null;
  }
}

// Subsequence match, case-insensitive: the letters of the query appear in the
// path in order ("rdme" finds "README.md"). Empty query keeps every row.
export function fuzzyPaths(rows: string[], query: string): string[] {
  const needle = query.toLowerCase();
  if (needle === "") return rows;
  return rows.filter((row) => {
    const haystack = row.toLowerCase();
    let at = 0;
    for (const ch of needle) {
      const found = haystack.indexOf(ch, at);
      if (found < 0) return false;
      at = found + 1;
    }
    return true;
  });
}

function renderPick(
  panel: PanelState,
  pick: FilesState | null,
  title: string,
  footerText: string,
): Line[] {
  const filtered = panel.rows !== null ? fuzzyPaths(panel.rows, pick?.query ?? "") : [];
  const count = panel.rows !== null ? ` (${filtered.length})` : "";
  const header: Line = { text: `${title}${count}`, role: "section" };
  const footer: Line = { text: footerText, role: "dim" };
  if (panel.pending) return [header, { text: "  not asked yet", role: "dim" }, footer];
  if (panel.error !== null) return [header, { text: `  ${panel.error}`, role: "error" }, footer];
  if (filtered.length === 0) return [header, { text: "  (no matches)", role: "dim" }, footer];
  const index = Math.min(Math.max(pick?.index ?? 0, 0), filtered.length - 1);
  const depth = Math.max(2, Math.min(10, filtered.length));
  // A window around the selection so a 400-row list still shows the pick.
  const start = Math.max(0, Math.min(index - Math.floor(depth / 2), filtered.length - depth));
  const shown = filtered.slice(start, start + depth);
  const rows: Line[] = shown.map((path, i) => {
    const selected = start + i === index;
    return {
      text: `${selected ? "> " : "  "}${path}`,
      role: selected ? "selected" : "text",
      ...(selected ? { band: true } : {}),
    };
  });
  const query: Line[] =
    pick !== null && pick.query !== ""
      ? [{ text: `  filter: ${pick.query}`, role: "dim" }]
      : [];
  return [header, ...query, ...rows, footer];
}

export function renderFiles(panel: PanelState, files: FilesState | null): Line[] {
  return renderPick(panel, files, "Files", "Enter insert | type to filter | Esc close");
}

export function renderModels(panel: PanelState, models: FilesState | null): Line[] {
  return renderPick(panel, models, "Models", "Enter pick | type to filter | Esc close");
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

export function renderPanel(panel: PanelState): Line[] {
  // A bracketed section header, the same shape the startup block uses, with
  // the row count when there are rows; a footer names the one key that leaves.
  const count = panel.rows !== null ? ` (${panel.rows.length})` : "";
  const header: Line = { text: `${PANEL_TITLES[panel.kind]}${count}`, role: "section" };
  const footer: Line = { text: "Esc close", role: "dim" };
  if (panel.pending) return [header, { text: "  not asked yet", role: "dim" }, footer];
  if (panel.error !== null) return [header, { text: `  ${panel.error}`, role: "error" }, footer];
  const rows = (panel.rows ?? []).map((text) => ({ text: `  ${text}`, role: "text" as const }));
  if (rows.length === 0) return [header, { text: "  (no rows)", role: "dim" }, footer];
  return [header, ...rows, footer];
}

// The palette filters on the command name only: a description word ("list")
// matching is a surprise, not a feature.
export function fuzzyCommands(query: string): CommandSpec[] {
  const needle = query.toLowerCase();
  if (needle === "") return COMMANDS;
  return COMMANDS.filter((command) => {
    const name = command.name.toLowerCase();
    let at = 0;
    for (const ch of needle) {
      const found = name.indexOf(ch, at);
      if (found < 0) return false;
      at = found + 1;
    }
    return true;
  });
}

export function renderCommands(commands: CommandsState | null): Line[] {
  const filtered = fuzzyCommands(commands?.query ?? "");
  const header: Line = { text: `Commands (${filtered.length})`, role: "section" };
  const footer: Line = { text: "Enter insert | type to filter | Esc close", role: "dim" };
  if (filtered.length === 0) return [header, { text: "  (no matches)", role: "dim" }, footer];
  const index = Math.min(Math.max(commands?.index ?? 0, 0), filtered.length - 1);
  const depth = Math.max(2, Math.min(10, filtered.length));
  const start = Math.max(0, Math.min(index - Math.floor(depth / 2), filtered.length - depth));
  const rows: Line[] = filtered.slice(start, start + depth).map((command, i) => {
    const selected = start + i === index;
    const padded = `/${command.name}`.padEnd(13);
    return {
      text: `${selected ? "> " : "  "}${padded} ${command.description}`,
      role: selected ? "selected" : "text",
      ...(selected ? { band: true } : {}),
    };
  });
  const query: Line[] =
    commands !== null && commands.query !== ""
      ? [{ text: `  filter: ${commands.query}`, role: "dim" }]
      : [];
  return [header, ...query, ...rows, footer];
}
