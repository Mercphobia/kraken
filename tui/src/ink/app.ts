// React + Ink view of the TUI state: a pi coding-agent look, branded Kraken.
//
// Layout follows pi's interactive mode: a text header (name + version and
// key hints), user messages on a full-width tinted band, tool executions as
// tinted blocks (success / error) with a bold title and muted output, plain
// markdown replies, a loader row while a turn runs, an editor framed by rule
// lines, and a two-line dim footer (cwd line + stats with the model right
// aligned). Colours are pi's dark palette as hex, which Ink takes directly.
//
// Written with createElement instead of JSX so Node's type stripping runs
// it with no build step.

import { createElement as h, type ComponentProps, type ReactElement } from "react";
import { Box, Text } from "ink";

import { ASCII_GLYPHS } from "../glyphs.ts";
import { fitFramed, wrapped, type FrameInput } from "../frame.ts";
import type { Line } from "../message.ts";
import type { Caps } from "../platform.ts";
import { highlightLine } from "../syntax.ts";
import type { PreviewRows } from "../img.ts";
import type { Resources } from "../resources.ts";
import type { Role } from "../themes.ts";

export type InkInfo = {
  cwd: string;
  branch: string;
  version: string;
  session: string;
  model: string;
  thinking: string;
  approval: string;
  isolation: string;
  tokensLeft: number | null;
  tokensLimit: number | null;
  costIn: number;
  costOut: number;
  usage: { prompt: number; completion: number; cacheRead: number; cacheWrite: number; toolCalls: number };
  tainted: boolean;
};

export type InkView = FrameInput & {
  width: number;
  height: number;
  caps?: Caps;
  info?: InkInfo;
  // pi's app.tools.expand (Ctrl+O): false folds tool output and thinking.
  expanded?: boolean;
  // /image paths waiting to ride the next prompt.
  attachments?: string[];
  // Half-block thumbnail of the first attachment (null: none or undecodable).
  preview?: PreviewRows | null;
  // Which panel the overlay lines belong to: pi draws the quick pickers
  // (/ commands, @ files, /model) as a dropdown above the editor, and the
  // bigger panels (sessions, keys) as a box over the transcript.
  overlayPanel?: string | null;
  // Skills, plugins and prompt templates found on disk, listed when the
  // startup help is expanded.
  resources?: Resources;
};

const DROPDOWN_PANELS = new Set(["commands", "files", "models"]);

type TextProps = ComponentProps<typeof Text>;

// pi's collapsed tool blocks (read 10, grep 15, ls 20) and thinking trace.
const TOOL_COLLAPSED_LINES = 10;
const THINKING_COLLAPSED_LINES = 3;

// pi coding-agent's dark theme (theme/dark.json).
const PI = {
  accent: "#8abeb7",
  border: "#5f87ff",
  borderAccent: "#00d7ff",
  success: "#b5bd68",
  error: "#cc6666",
  warning: "#ffff00",
  muted: "#808080",
  dim: "#666666",
  userBg: "#343541",
  toolSuccessBg: "#283228",
  toolErrorBg: "#3c2828",
  toolOutput: "#808080",
  mdHeading: "#f0c674",
  selectedBg: "#3a3a4a",
  selectedFg: "#ffffff",
  syntaxComment: "#6a9955",
  syntaxKeyword: "#569cd6",
  syntaxFunction: "#dcdcaa",
  syntaxString: "#ce9178",
  syntaxNumber: "#b5cea8",
  syntaxType: "#4ec9b0",
  syntaxOperator: "#d4d4d4",
} as const;

function roleColor(role: Role): string | undefined {
  switch (role) {
    case "dim":
    case "working":
    case "toolError":
      return role === "toolError" ? PI.error : PI.muted;
    case "accent":
      return PI.accent;
    case "error":
      return PI.error;
    case "ok":
      return PI.success;
    case "warn":
      return PI.warning;
    case "title":
    case "prompt":
    case "tool":
      return PI.accent;
    case "section":
      return PI.mdHeading;
    case "code":
      return PI.success;
    case "border":
      return PI.border;
    case "selected":
      return PI.accent;
    case "syntaxKeyword":
      return PI.syntaxKeyword;
    case "syntaxString":
      return PI.syntaxString;
    case "syntaxNumber":
      return PI.syntaxNumber;
    case "syntaxComment":
      return PI.syntaxComment;
    case "syntaxFunction":
      return PI.syntaxFunction;
    case "syntaxType":
      return PI.syntaxType;
    case "syntaxOperator":
      return PI.syntaxOperator;
    default:
      return undefined;
  }
}

function colorProps(role: Role): TextProps {
  const color = roleColor(role);
  return color !== undefined ? { color } : {};
}

// pi's SelectList highlights the selected row with selectedBg (#3a3a4a) and
// bright text; the overlay panels reuse that look.
function selectionProps(role: Role): TextProps {
  if (role !== "selected") return {};
  return { color: PI.selectedFg, backgroundColor: PI.selectedBg, bold: true };
}

// Diff rows inside a tool block take pi's toolDiff colours: added lines
// green, removed red, hunk headers the markdown heading gold, context muted.
export function diffRowColor(line: string): string {
  if (line.startsWith("+")) return PI.success;
  if (line.startsWith("-")) return PI.error;
  if (line.startsWith("@@")) return PI.mdHeading;
  return PI.toolOutput;
}

const PREFIX_ROLE: Partial<Record<Role, Role>> = {
  userLine: "prompt",
  text: "accent",
  section: "accent",
  tool: "accent",
};

function displayText(line: Line, unicode: boolean): string {
  let text = line.text;
  if (line.role === "section") {
    text = text.replace(/^(\s*)#{1,6}\s+/, "$1");
  } else if (line.role === "text") {
    text = text
      .replace(/^(\s*)[-*]\s+/, `$1${unicode ? "\u2022" : "-"} `)
      .replace(/`([^`]+)`/g, "$1")
      .replace(/\*\*([^*]+)\*\*/g, "$1")
      .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, "$1 ($2)");
  }
  return text;
}

function renderLine(line: Line, key: string, unicode: boolean): ReactElement {
  if (line.code !== undefined) {
    const segments = highlightLine(line.text, line.code);
    return h(
      Text,
      { key, wrap: "truncate-end" },
      ...segments.map((segment, at) =>
        h(Text, { key: `s${at}`, ...colorProps(segment.role as Role) }, segment.text),
      ),
    );
  }
  const prefix = line.prefix ?? "";
  const dim = line.role === "dim" || line.role === "working";
  const selected = selectionProps(line.role);
  const rowBg = "backgroundColor" in selected ? { backgroundColor: PI.selectedBg } : {};
  return h(
    Text,
    { key, wrap: "truncate-end", ...rowBg },
    prefix !== ""
      ? h(
          Text,
          { key: "p", ...colorProps(PREFIX_ROLE[line.role] ?? line.role), ...selected },
          prefix,
        )
      : null,
    h(
      Text,
      {
        key: "t",
        ...colorProps(line.role),
        ...(dim ? { dimColor: true } : {}),
        ...selected,
      },
      displayText(line, unicode),
    ),
  );
}

function transcriptLines(view: InkView): Line[] {
  const rows: Line[] = [...view.lines];
  if (view.thinking !== undefined && view.thinking !== "") {
    const parts = view.thinking.split("\n");
    const shown = view.expanded === true ? parts : parts.slice(0, THINKING_COLLAPSED_LINES);
    shown.forEach((part, index) => {
      rows.push({ text: `${index === 0 ? "~ " : "  "}${part}`, role: "dim" });
    });
    if (shown.length < parts.length) {
      rows.push({
        text: `  \u2026 (${parts.length - shown.length} more thinking lines, ctrl+o to expand)`,
        role: "dim",
      });
    }
  }
  if (view.streaming !== undefined && view.streaming !== "") {
    const parts = view.streaming.split("\n");
    parts.forEach((part, index) => {
      const suffix = index === parts.length - 1 ? (view.streamingCursor ?? "") : "";
      rows.push({
        text: `${index === 0 ? (view.streamingPrefix ?? "") : "  "}${part}${suffix}`,
        role: "working",
      });
    });
  }
  return rows;
}

type Chunk = { rows: ReactElement[] };

// User message: a full-width band (paddingX 1, one blank band row above and
// below) -- pi's UserMessageComponent.
function userChunk(line: Line, width: number, unicode: boolean, keyBase: string): Chunk {
  const inner = Math.max(1, width - 2);
  const text: Line = { ...line, role: "text", prefix: undefined };
  const wrappedLines = wrapped([text], inner);
  const rows: ReactElement[] = [
    h(Box, { key: `${keyBase}-top`, height: 1, width, backgroundColor: PI.userBg }, h(Text, {}, " ")),
  ];
  wrappedLines.forEach((row, index) => {
    rows.push(
      h(
        Box,
        { key: `${keyBase}-${index}`, width, backgroundColor: PI.userBg, paddingX: 1 },
        h(Text, { wrap: "truncate-end" }, displayText(row, unicode)),
      ),
    );
  });
  rows.push(
    h(Box, { key: `${keyBase}-bot`, height: 1, width, backgroundColor: PI.userBg }, h(Text, {}, " ")),
  );
  return { rows };
}

// Tool execution: pi tints the block by outcome, bolds the call as the
// title and shows the result in toolOutput below it.
function toolChunk(
  call: Line,
  outputs: Line[],
  failed: boolean,
  width: number,
  unicode: boolean,
  keyBase: string,
  expanded: boolean,
): Chunk {
  const bg = failed ? PI.toolErrorBg : PI.toolSuccessBg;
  const inner = Math.max(1, width - 2);
  const title = `${call.prefix ?? ""}${call.text}`.trim();
  const bodyLines: Line[] = outputs.map((line) => ({
    ...line,
    role: line.role === "toolError" ? "error" : "text",
    prefix: undefined,
  }));
  const full = wrapped(bodyLines, inner).map((row) => displayText(row, unicode));
  const body = expanded || full.length <= TOOL_COLLAPSED_LINES ? full : full.slice(0, TOOL_COLLAPSED_LINES);
  const rows: ReactElement[] = [
    h(Box, { key: `${keyBase}-top`, height: 1, width, backgroundColor: bg }, h(Text, {}, " ")),
    h(
      Box,
      { key: `${keyBase}-title`, width, backgroundColor: bg, paddingX: 1 },
      h(Text, { bold: true, color: PI.accent, wrap: "truncate-end" }, title),
    ),
  ];
  body.forEach((row, index) => {
    rows.push(
      h(
        Box,
        { key: `${keyBase}-o${index}`, width, backgroundColor: bg, paddingX: 1 },
        h(Text, { wrap: "truncate-end", color: failed ? PI.error : diffRowColor(row) }, row),
      ),
    );
  });
  if (body.length < full.length) {
    rows.push(
      h(
        Box,
        { key: `${keyBase}-more`, width, backgroundColor: bg, paddingX: 1 },
        h(
          Text,
          { wrap: "truncate-end", color: PI.dim },
          `\u2026 (${full.length - body.length} more lines, ctrl+o to expand)`,
        ),
      ),
    );
  }
  rows.push(h(Box, { key: `${keyBase}-bot`, height: 1, width, backgroundColor: bg }, h(Text, {}, " ")));
  return { rows };
}

function isResultHang(prefix: string | undefined, mark: string): boolean {
  if (prefix === undefined) return false;
  return prefix === mark || prefix === " ".repeat(mark.length);
}

function transcriptChunks(view: InkView, width: number, unicode: boolean): Chunk[] {
  const glyphs = view.glyphs ?? ASCII_GLYPHS;
  const rows = transcriptLines(view);
  const chunks: Chunk[] = [];
  let plain: Line[] = [];
  let index = 0;
  const flushPlain = (): void => {
    if (plain.length === 0) return;
    const wrappedRows = wrapped(plain, width);
    chunks.push({
      rows: wrappedRows.map((line, at) => renderLine(line, `p${chunks.length}-${at}`, unicode)),
    });
    plain = [];
  };
  while (index < rows.length) {
    const line = rows[index];
    if (line.role === "userLine") {
      flushPlain();
      chunks.push(userChunk(line, width, unicode, `u${chunks.length}`));
      index += 1;
      continue;
    }
    if (line.role === "tool") {
      flushPlain();
      const call = line;
      const outputs: Line[] = [];
      let failed = false;
      index += 1;
      while (index < rows.length) {
        const next = rows[index];
        const isResult =
          (next.role === "dim" || next.role === "toolError") &&
          isResultHang(next.prefix, glyphs.resultMark);
        if (!isResult) break;
        if (next.role === "toolError") failed = true;
        outputs.push(next);
        index += 1;
      }
      chunks.push(
        toolChunk(call, outputs, failed, width, unicode, `t${chunks.length}`, view.expanded === true),
      );
      continue;
    }
    plain.push(line);
    index += 1;
  }
  flushPlain();
  return chunks;
}

// pi's built-in header, branded kraken: name + version, a compact hint
// line with middots, the "press ctrl+o for help" line and the onboarding
// line. Ctrl+O (pi's ExpandableText) swaps the compact hints for the full
// instruction list.
const FULL_HINTS = [
  "ctrl+c interrupt",
  "ctrl+d exit (empty draft)",
  "ctrl+o fold/unfold tools",
  "ctrl+p keys",
  "ctrl+r sessions",
  "ctrl+m memory",
  "ctrl+i identity",
  "ctrl+t tasks",
  "ctrl+g agents",
  "shift+tab approval mode",
  "/ commands",
  "@ files",
  "! bash",
  "esc cancel",
];

function headerRows(view: InkView, unicode: boolean, width: number): ReactElement[] {
  const info = view.info;
  const version = info !== undefined && info.version !== "" ? ` v${info.version}` : "";
  const sep = unicode ? " \u00b7 " : " | ";
  const expanded = view.expanded === true;
  const hints = (
    expanded
      ? FULL_HINTS
      : ["/ commands", "@ files", "! bash", "ctrl+o expand", "ctrl+p keys", "esc cancels"]
  ).join(sep);
  const rows: ReactElement[] = [
    h(
      Text,
      { key: "h0", wrap: "truncate-end" },
      h(Text, { bold: true, color: PI.accent }, "kraken"),
      h(Text, { color: PI.dim }, version),
    ),
  ];
  if (expanded) {
    // One hint per line when the terminal is narrow enough to read them all.
    for (const [index, hint] of FULL_HINTS.entries()) {
      rows.push(
        h(
          Text,
          { key: `hint-${index}`, wrap: "truncate-end", color: PI.muted },
          ` ${hint}`,
        ),
      );
    }
    const res = view.resources;
    if (res !== undefined) {
      const groups: Array<[string, string[]]> = [
        ["skills", res.skills],
        ["plugins", res.plugins],
        ["prompts", res.prompts],
      ];
      rows.push(h(Text, { key: "res-blank" }, " "));
      for (const [label, names] of groups) {
        rows.push(
          h(
            Text,
            { key: `res-${label}`, wrap: "truncate-end", color: PI.dim },
            ` ${label} (${names.length})${names.length > 0 ? `: ${names.join(", ")}` : ""}`,
          ),
        );
      }
    }
  } else {
    rows.push(h(Text, { key: "h1", wrap: "truncate-end", color: PI.muted }, hints));
    rows.push(
      h(
        Text,
        { key: "h2", wrap: "truncate-end", color: PI.dim },
        "Press ctrl+o to show full startup help and loaded resources.",
      ),
    );
  }
  rows.push(h(Text, { key: "h3" }, " "));
  rows.push(
    h(
      Text,
      { key: "h4", wrap: "truncate-end", color: PI.dim },
      "Kraken can explain its own features and look up its docs. Ask it how to use or extend Kraken.",
    ),
  );
  void width;
  return rows;
}

// pi's editor: a rule above and below, no side borders, one column of
// padding, draft wrapped to the inner width with the cursor block.
function editorRows(view: InkView, width: number): ReactElement[] {
  const rows: ReactElement[] = [
    h(Text, { key: "rule-top", color: PI.border }, "\u2500".repeat(width)),
  ];
  const inner = Math.max(1, width - 2);
  const chars = Array.from(view.input);
  const cursor = Math.min(Math.max(view.cursor, 0), chars.length);
  if (chars.length === 0 && view.placeholder !== undefined) {
    rows.push(
      h(
        Box,
        { key: "ed-ph", width, paddingX: 1 },
        h(
          Text,
          { wrap: "truncate-end" },
          h(Text, { color: PI.dim }, view.placeholder),
          h(Text, { inverse: true }, " "),
        ),
      ),
    );
  } else {
    const lines: Array<{ text: string; cursorAt: number | null }> = [];
    let lineChars: string[] = [];
    let cursorAt: number | null = null;
    for (let at = 0; at <= chars.length; at++) {
      if (at === cursor) cursorAt = lineChars.length;
      if (at === chars.length) break;
      if (lineChars.length >= inner || chars[at] === "\n") {
        lines.push({ text: lineChars.join(""), cursorAt });
        lineChars = [];
        cursorAt = null;
        if (chars[at] === "\n") continue;
      }
      lineChars.push(chars[at]);
    }
    lines.push({ text: lineChars.join(""), cursorAt });
    lines.forEach((row, index) => {
      const rowChars = Array.from(row.text);
      let content: ReactElement[];
      if (row.cursorAt !== null) {
        content = [
          h(Text, { key: "b" }, rowChars.slice(0, row.cursorAt).join("")),
          h(Text, { key: "c", inverse: true }, rowChars[row.cursorAt] ?? " "),
          h(Text, { key: "a" }, rowChars.slice(row.cursorAt + 1).join("")),
        ];
      } else {
        content = [h(Text, { key: "t" }, row.text)];
      }
      rows.push(
        h(Box, { key: `ed${index}`, width, paddingX: 1 }, h(Text, { wrap: "truncate-end" }, content)),
      );
    });
  }
  rows.push(h(Text, { key: "rule-bot", color: PI.border }, "\u2500".repeat(width)));
  return rows;
}

// pi's formatTokens: 1200 -> 1.2k, 1500000 -> 1.5M.
export function formatTokens(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  if (value >= 1_000) return `${(value / 1_000).toFixed(1)}k`;
  return String(value);
}

// pi's footer: a dim cwd line (with branch when it is in the cwd string) and
// a dim stats line with the model right-aligned. Falls back to the frame
// renderer's status string when the client did not pass info.
function footerRows(view: InkView, width: number): ReactElement[] {
  const info = view.info;
  if (info === undefined) {
    if (view.status === undefined || view.status === "") return [];
    return [h(Text, { key: "status", wrap: "truncate-end", color: PI.muted }, view.status)];
  }
  const shorten = (path: string): string => {
    const home = process.env.HOME ?? "";
    if (home !== "" && path.startsWith(home)) return `~${path.slice(home.length)}`;
    return path;
  };
  const where = info.branch !== "" ? `${shorten(info.cwd)} (${info.branch})` : shorten(info.cwd);
  const cwdLine = info.session !== "" ? `${where} \u2022 session ${info.session}` : where;
  const parts: string[] = [];
  if (info.usage.prompt > 0) parts.push(`\u2191${formatTokens(info.usage.prompt)}`);
  if (info.usage.completion > 0) parts.push(`\u2193${formatTokens(info.usage.completion)}`);
  if (info.usage.cacheRead > 0) parts.push(`R${formatTokens(info.usage.cacheRead)}`);
  if (info.usage.cacheWrite > 0) parts.push(`W${formatTokens(info.usage.cacheWrite)}`);
  if (info.tokensLimit !== null && info.tokensLeft !== null && info.tokensLimit > 0) {
    const used = Math.max(0, info.tokensLimit - info.tokensLeft);
    const percent = ((used / info.tokensLimit) * 100).toFixed(1);
    parts.push(`${percent}%/${formatTokens(info.tokensLimit)}`);
  } else if (info.tokensLeft !== null) {
    parts.push(`\u2193 ${info.tokensLeft} left`);
  }
  if (info.costIn > 0 || info.costOut > 0) {
    const cost =
      (info.usage.prompt / 1_000_000) * info.costIn +
      (info.usage.completion / 1_000_000) * info.costOut;
    parts.push(`$${cost.toFixed(3)}`);
  }
  if (info.approval !== "") parts.push(`approval ${info.approval}`);
  if (info.isolation !== "") parts.push(`isolation ${info.isolation}`);
  if (info.tainted) parts.push("TAINTED");
  const left = parts.join(" \u00b7 ");
  const model = info.model !== "" ? info.model : "no model";
  // pi's right side: the model id plus "thinking off" or the level name.
  const level = info.thinking !== "" ? info.thinking : "off";
  const right = level === "off" ? `${model} \u2022 thinking off` : `${model} \u2022 ${level}`;
  let stats: ReactElement;
  if (left.length + right.length + 2 <= width) {
    stats = h(
      Text,
      { key: "f1", wrap: "truncate-end", color: PI.dim },
      left,
      " ".repeat(Math.max(1, width - left.length - right.length)),
      right,
    );
  } else {
    stats = h(Text, { key: "f1", wrap: "truncate-end", color: PI.dim }, left !== "" ? left : right);
  }
  return [h(Text, { key: "f0", wrap: "truncate-end", color: PI.dim }, cwdLine), stats];
}

export function App({ view }: { view: InkView }): ReactElement {
  const glyphs = view.glyphs ?? ASCII_GLYPHS;
  const unicode = view.caps?.unicode ?? glyphs !== ASCII_GLYPHS;
  const width = Math.max(10, view.width);
  const height = Math.max(4, view.height);
  const dockLines = view.dockLines ?? [];
  const footer = footerRows(view, width);
  const editor = editorRows(view, width);
  const workingWanted = view.working !== undefined && view.working !== "";
  // pi's BorderedLoader: a rule above and below the loader, the spinner and
  // message inside, and a cancel hint.
  const loaderRows: ReactElement[] = workingWanted
    ? [
        h(Text, { key: "ld-top", color: PI.border }, "\u2500".repeat(width)),
        h(
          Box,
          { key: "working", width, paddingX: 1 },
          h(
            Text,
            { wrap: "truncate-end" },
            h(Text, { color: PI.borderAccent }, `${view.spinner ?? glyphs.spinner} `),
            h(Text, { color: PI.muted }, view.working ?? ""),
            h(Text, { color: PI.dim }, " \u00b7 esc to cancel"),
          ),
        ),
        h(Text, { key: "ld-bot", color: PI.border }, "\u2500".repeat(width)),
      ]
    : [];
  const attachments = view.attachments ?? [];
  const attachRow: ReactElement | null =
    attachments.length > 0
      ? h(
          Text,
          { key: "attach", wrap: "truncate-end" },
          h(Text, { color: PI.accent }, ` [img] ${attachments.length} attached: `),
          h(Text, { color: PI.dim }, `${attachments.join(", ")} \u00b7 /image clears`),
        )
      : null;
  // Thumbnail: each half-block cell carries a top pixel colour and a bottom
  // background colour, drawn one Text per cell inside a row Text.
  const preview = view.preview ?? null;
  const previewRows: ReactElement[] =
    preview === null
      ? []
      : preview.map((row, index) =>
          h(
            Text,
            { key: `pv${index}`, wrap: "truncate-end" },
            " ",
            ...row.map((cell, at) =>
              h(
                Text,
                { key: `pv${index}-${at}`, color: cell.fg, backgroundColor: cell.bg },
                cell.ch,
              ),
            ),
          ),
        );
  const fixedRows =
    editor.length +
    footer.length +
    loaderRows.length +
    previewRows.length +
    (attachRow !== null ? 1 : 0);
  const available = Math.max(1, height - fixedRows);
  const dockWanted = dockLines.length > 0;
  // A bordered dock needs 3 rows (border, content, border) and the transcript
  // keeps at least one row; with less room the dock falls back to plain rows
  // and the overlay drops its box instead of painting an empty frame.
  const overlayLines = view.overlayLines;
  const dropdownWanted = overlayLines !== undefined && DROPDOWN_PANELS.has(view.overlayPanel ?? "");
  const dropdownRows =
    overlayLines !== undefined && dropdownWanted
      ? Math.min(overlayLines.length + 2, 12, Math.max(3, available - 1))
      : 0;
  const dockRows = dockWanted ? Math.min(dockLines.length + 2, Math.max(0, available - 1)) : 0;
  const transcriptRows = Math.max(1, available - dockRows - dropdownRows);
  const body: ReactElement[] = [];

  if (overlayLines !== undefined && !dropdownWanted) {
    if (transcriptRows >= 3) {
      const fitted = fitFramed(
        overlayLines,
        Math.max(8, width - 4),
        Math.max(1, transcriptRows - 2),
      );
      body.push(
        h(
          Box,
          {
            key: "overlay",
            flexDirection: "column",
            height: transcriptRows,
            borderStyle: "round",
            borderColor: PI.borderAccent,
            paddingX: 1,
            overflow: "hidden",
          },
          ...fitted.map((line, at) => renderLine(line, `ov${at}`, unicode)),
        ),
      );
    } else {
      const plain = fitFramed(overlayLines, width, transcriptRows);
      body.push(
        h(
          Box,
          { key: "overlay", flexDirection: "column", height: transcriptRows, overflow: "hidden" },
          ...plain.map((line, at) => renderLine(line, `ov${at}`, unicode)),
        ),
      );
    }
  } else {
    const streaming = view.streaming !== undefined && view.streaming !== "";
    const heroOnly =
      view.lines.length > 0 && view.lines.every((line) => line.hero === true) && !streaming;
    if (heroOnly && !dockWanted) {
      body.push(
        h(
          Box,
          {
            key: "header",
            flexDirection: "column",
            height: transcriptRows,
            paddingX: 1,
            overflow: "hidden",
          },
          ...headerRows(view, unicode, width),
        ),
      );
    } else {
      const chunks = transcriptChunks(view, width, unicode);
      const kept: Chunk[] = [];
      let used = 0;
      for (let at = chunks.length - 1; at >= 0; at--) {
        const chunk = chunks[at];
        if (used + chunk.rows.length <= transcriptRows) {
          kept.unshift(chunk);
          used += chunk.rows.length;
        } else {
          const room = transcriptRows - used;
          if (room > 0) {
            kept.unshift({ rows: chunk.rows.slice(-room) });
            used += room;
          }
          break;
        }
      }
      body.push(
        h(
          Box,
          {
            key: "transcript",
            flexDirection: "column",
            height: transcriptRows,
            justifyContent: "flex-end",
            overflow: "hidden",
          },
          ...kept.flatMap((chunk) => chunk.rows),
        ),
      );
    }
  }

  if (dockWanted) {
    if (dockRows >= 3) {
      const fitted = fitFramed(dockLines, Math.max(8, width - 4), Math.max(1, dockRows - 2));
      body.push(
        h(
          Box,
          {
            key: "dock",
            flexDirection: "column",
            height: dockRows,
            borderStyle: "round",
            borderColor: PI.borderAccent,
            paddingX: 1,
            overflow: "hidden",
          },
          ...fitted.map((line, at) => renderLine(line, `dk${at}`, unicode)),
        ),
      );
    } else {
      const plain = fitFramed(dockLines, width, Math.max(1, dockRows));
      body.push(
        h(
          Box,
          { key: "dock", flexDirection: "column", height: Math.max(1, dockRows), overflow: "hidden" },
          ...plain.map((line, at) => renderLine(line, `dk${at}`, unicode)),
        ),
      );
    }
  }

  if (overlayLines !== undefined && dropdownWanted) {
    const fitted = fitFramed(overlayLines, Math.max(8, width - 4), Math.max(1, dropdownRows - 2));
    body.push(
      h(
        Box,
        {
          key: "dropdown",
          flexDirection: "column",
          height: dropdownRows,
          borderStyle: "round",
          borderColor: PI.borderAccent,
          paddingX: 1,
          overflow: "hidden",
        },
        ...fitted.map((line, at) => renderLine(line, `dd${at}`, unicode)),
      ),
    );
  }

  const children: ReactElement[] = [
    ...body,
    ...loaderRows,
    ...previewRows,
    ...(attachRow !== null ? [attachRow] : []),
    h(Box, { key: "editor", flexDirection: "column" }, ...editor),
    ...footer,
  ];
  return h(Box, { flexDirection: "column", width, height }, ...children);
}
